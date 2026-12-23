"""Editör agent'ı: günün ön sayfasını hazırlar.

Her sabah bir kez, tüm kaynaklarla çalışır. Haber toplama ve ilk gruplama sabit adımlardır
(fetch_news.py, clustering.py). Editörlük işi araç kullanan bir Gemini agent'ına bırakılır: gruplama
hatalarını düzeltir, günün 30-40 olayını seçer, her biri için başlık, özet, kategori ve önem puanı yazar.
Sonucu submit_front_page ile gönderir; kod kuralları kontrol eder, ihlal varsa agent hata listesi alıp düzeltir.

Kartta gösterilen kaynaklar ve linkler modele bırakılmaz, gruplamadan kodla hesaplanır.

    python agent.py              # bugünün ön sayfası
    python agent.py --refresh    # bugünün haberlerini önbellekten değil yeniden çeker

Haberler günde bir kez çekilip data/news_TARİH.json'a, gruplama data/clusters_TARİH.json'a kaydedilir.
"""

import argparse
import json
import os
import random
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Literal

import requests
import trafilatura
from google.genai import types
from pydantic import BaseModel

from clustering import Cluster, cluster_articles
from fetch_news import USER_AGENT, fetch_all
from llm import Gemini

DATA_DIR, OUTPUT_DIR = Path("data"), Path("output")
FRONT_PAGE_FILE = OUTPUT_DIR / "front_page.json"  # arayüz (frontend.py) bu dosyayı okur
CATEGORIES = ["World", "Business", "Technology", "Science", "Health"]
STORIES_MIN, STORIES_MAX = 30, 40  # ön sayfadaki haber sayısı (o gün bu kadar olay yoksa, olan kadar)
HIGH_IMPORTANCE = 4                # bu puan ve üstü için olayı farklı ülkelerden kaynaklar yazmış olmalı
MIN_COUNTRIES_FOR_HIGH = 2
SENTENCES_MIN, SENTENCES_MAX = 2, 4  # agent'a 2-3 denir; "U.S." gibi kısaltmalar yanlış sayılmasın diye 4'e izin
MAX_STEPS = 80
TODAY = date.today().isoformat()


class Log:
    """Agent'ın her adımını ekrana, dosyaya ve (verilirse) arayüze yazar."""

    def __init__(self, path: Path, on_log: Callable[[str], None] | None = None):
        self.path = path
        self.on_log = on_log
        self.file = None  # dosya ilk yazışta açılır: agent.py'yi import etmek eski logu silmesin

    def __call__(self, msg: str = ""):
        print(msg, flush=True)
        if self.on_log:
            self.on_log(msg)
        if self.file is None:
            self.path.parent.mkdir(exist_ok=True)
            self.file = self.path.open("w")
        self.file.write(msg + "\n")
        self.file.flush()


def fetch_full_text(url: str) -> tuple[str, str | None]:
    """Haberin tam metni (en fazla 4000 karakter). (metin, hata) döndürür; metin alınamazsa metin ""."""
    try:
        page = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=20)
        page.raise_for_status()
        text = trafilatura.extract(page.text) or ""
    except Exception as e:
        return "", f"could not fetch: {type(e).__name__}"
    if len(text) < 200:
        return "", "no full text available (possibly a paywall or video page)"
    return text[:4000], None


# ======================= Agent'ın doldurduğu şema =======================

class FrontPageStory(BaseModel):
    event_id: int
    category: Literal["World", "Business", "Technology", "Science", "Health"]
    importance: int                      # 1-5
    headline: str
    summary: str                         # 2-3 cümle
    image_article_id: int | None = None  # kart görseli bu haberden alınır; boşsa kod seçer


class FrontPage(BaseModel):
    stories: list[FrontPageStory]


# ======================= Agent'ın çalışma alanı =======================

class Newsroom:
    def __init__(self, articles: list[dict], clusters: list[Cluster]):
        self.articles = articles
        self.events: dict[int, Cluster] = dict(enumerate(clusters))
        self.next_id = len(clusters)
        self.result: dict | None = None
        self.category_warned = False  # eksik kategori uyarısı sadece bir kez verilir
        self.seen: set[int] = set()   # RSS özeti (get_event_articles) ya da tam metni agent'a gösterilen haberler

    # ---- yardımcılar ----
    def _sources(self, ev: Cluster) -> list[str]:
        return list(dict.fromkeys(self.articles[i]["source"] for i in ev.article_ids))

    def _countries(self, ev: Cluster) -> set[str]:
        """Önem için kaynak değil farklı ülke sayılır: aynı ülkeden iki kaynak ağırlığı ikiye katlamaz."""
        return {self.articles[i]["country"] for i in ev.article_ids}

    @staticmethod
    def _shuffled(items, salt) -> list:
        """Listeyi o günün tarihine bağlı sabit bir rastgelelikle karıştırır. Böylece hiçbir kaynak
        (ör. sources.py'de ilk sırada olduğu için) sistematik olarak önce gösterilmez;
        aynı gün tekrar çalıştırınca aynı sıra çıkar."""
        items = list(items)
        random.Random(f"{TODAY}:{salt}").shuffle(items)
        return items

    def _event_of(self, article_id: int) -> int | None:
        return next((eid for eid, ev in self.events.items() if article_id in ev.article_ids), None)

    # ---- araçlar (agent bunları çağırır) ----
    def list_events(self) -> list[dict]:
        rows = [{"event_id": eid, "event": ev.event, "importance_hint": ev.importance,
                 "sources": self._shuffled(self._sources(ev), f"s{eid}"),
                 "countries": len(self._countries(ev)),
                 "titles": [self.articles[i]["title"] for i in self._shuffled(ev.article_ids, f"t{eid}")]}
                for eid, ev in self.events.items() if ev.article_ids]
        rows = self._shuffled(rows, "events")  # eşit sıralamada da kaynak sırası belirleyici olmasın
        return sorted(rows, key=lambda r: (r["countries"], r["importance_hint"]), reverse=True)

    def get_event_articles(self, event_id: int) -> dict:
        ev = self.events.get(event_id)
        if ev is None:
            return {"error": f"event_id {event_id} does not exist"}
        self.seen.update(ev.article_ids)
        return {"event": ev.event, "articles": [
            {"article_id": i, "source": self.articles[i]["source"], "country": self.articles[i]["country"],
             "title": self.articles[i]["title"], "summary": self.articles[i]["summary"],
             "has_image": bool(self.articles[i].get("image"))}
            for i in self._shuffled(ev.article_ids, f"a{event_id}")]}

    def read_full_article(self, article_id: int) -> dict:
        if not 0 <= article_id < len(self.articles):
            return {"error": f"article_id {article_id} does not exist"}
        a = self.articles[article_id]
        text, error = fetch_full_text(a["link"])
        if error:
            return {"error": error}
        self.seen.add(article_id)
        return {"source": a["source"], "title": a["title"], "text": text}

    def search_articles(self, query: str) -> list[dict]:
        words = [w.lower() for w in query.split() if len(w) > 2]
        hits = []
        for i in self._shuffled(range(len(self.articles)), query):
            a = self.articles[i]
            hay = (a["title"] + " " + a["summary"]).lower()
            score = sum(w in hay for w in words)
            if words and score >= max(1, len(words) // 2):
                hits.append((score, {"article_id": i, "source": a["source"], "country": a["country"],
                                     "title": a["title"], "event_id": self._event_of(i)}))
        return [h for _, h in sorted(hits, key=lambda x: -x[0])[:15]]

    def merge_events(self, event_ids: list[int], description: str) -> dict:
        evs = [self.events.get(e) for e in event_ids]
        if len(event_ids) < 2 or None in evs:
            return {"error": "at least two valid event_ids are required"}
        ids = [i for ev in evs for i in ev.article_ids]
        for e in event_ids:
            del self.events[e]
        new_id, self.next_id = self.next_id, self.next_id + 1
        self.events[new_id] = Cluster(event=description, article_ids=ids,
                                      importance=max(ev.importance for ev in evs))
        return {"new_event_id": new_id, "sources": self._sources(self.events[new_id])}

    def create_event(self, article_ids: list[int], description: str) -> dict:
        """Gruplamanın atladığı haberlerden yeni olay oluşturur (haber başka bir olaydaysa oradan taşınır)."""
        if not article_ids:
            return {"error": "at least one article_id is required"}
        for i in article_ids:
            if not 0 <= i < len(self.articles):
                return {"error": f"article_id {i} does not exist"}
        new_id, self.next_id = self.next_id, self.next_id + 1
        self.events[new_id] = Cluster(event=description, article_ids=[], importance=1)
        self.add_articles_to_event(new_id, list(dict.fromkeys(article_ids)))
        return {"new_event_id": new_id, "sources": self._sources(self.events[new_id])}

    def add_articles_to_event(self, event_id: int, article_ids: list[int]) -> dict:
        ev = self.events.get(event_id)
        if ev is None:
            return {"error": f"event_id {event_id} does not exist"}
        for i in article_ids:
            if not 0 <= i < len(self.articles):
                return {"error": f"article_id {i} does not exist"}
        for i in article_ids:  # başka bir olaydan taşı
            old = self._event_of(i)
            if old is not None and old != event_id:
                self.events[old].article_ids.remove(i)
            if i not in ev.article_ids:
                ev.article_ids.append(i)
        return {"event_id": event_id, "sources": self._sources(ev)}

    def submit_front_page(self, stories: list[dict]) -> dict:
        """Ön sayfayı kurallara göre denetler. Hata varsa listeyi döndürür; yoksa sonucu oluşturur."""
        try:
            page = FrontPage(stories=stories)
        except Exception as e:
            return {"accepted": False, "errors": [f"schema error: {e}"]}

        errors, seen = [], set()
        n_events = sum(1 for ev in self.events.values() if ev.article_ids)
        stories_min = min(STORIES_MIN, n_events)
        if not stories_min <= len(page.stories) <= STORIES_MAX:
            errors.append(f"{len(page.stories)} stories; must be between {stories_min} and {STORIES_MAX}.")
        for s in page.stories:
            ev = self.events.get(s.event_id)
            if ev is None or not ev.article_ids:
                errors.append(f"event_id {s.event_id} does not exist.")
                continue
            if s.event_id in seen:
                errors.append(f"event_id {s.event_id} is used twice.")
            seen.add(s.event_id)
            if not 1 <= s.importance <= 5:
                errors.append(f"'{s.headline}': importance {s.importance}; must be 1-5.")
            # Özet başlıklardan uydurulmasın: olaydaki her haberin RSS özeti (ya da tam metni) görülmüş olmalı
            unseen = [i for i in ev.article_ids if i not in self.seen]
            if unseen:
                errors.append(f"'{s.headline}': call get_event_articles({s.event_id}) and base the headline and summary "
                              f"on the RSS summaries; summaries not seen yet for article_ids {unseen}.")
            countries = len(self._countries(ev))
            if s.importance >= HIGH_IMPORTANCE and countries < MIN_COUNTRIES_FOR_HIGH:
                errors.append(f"'{s.headline}': importance {s.importance} but covered by sources from only "
                              f"{countries} country; importance {HIGH_IMPORTANCE}+ needs at least "
                              f"{MIN_COUNTRIES_FOR_HIGH} countries. Lower it, or use search_articles to find "
                              f"other coverage and add_articles_to_event.")
            if not s.headline.strip():
                errors.append(f"event_id {s.event_id}: headline is empty.")
            sentences = len(re.findall(r"[.!?]+(?=\s|$)", s.summary.strip()))
            if not SENTENCES_MIN <= sentences <= SENTENCES_MAX:
                errors.append(f"'{s.headline}': summary has {sentences} sentences; must be 2-3.")
            if s.image_article_id is not None:
                if s.image_article_id not in ev.article_ids:
                    errors.append(f"'{s.headline}': image_article_id {s.image_article_id} is not in this event.")
                elif not self.articles[s.image_article_id].get("image"):
                    errors.append(f"'{s.headline}': article {s.image_article_id} has no image (has_image=false).")

        # Her kategoride en az bir haber olsun. O gün gerçekten uygun olay yoksa agent ikinci gönderimde
        # aynı eksikle gelebilir: bu kural bir kez hatırlatılır, zorlanmaz.
        missing = [c for c in CATEGORIES if c not in {s.category for s in page.stories}]
        if missing and not self.category_warned:
            self.category_warned = True
            errors.append(f"No stories in {missing}. Check list_events (and search_articles) for events in these "
                          f"categories. If there really are none today, submit again unchanged.")
        if errors:
            return {"accepted": False, "errors": errors}

        self.result = self._build(page)
        return {"accepted": True, "stories": len(page.stories)}

    def _build(self, page: FrontPage) -> dict:
        """Kabul edilen taslaktan ön sayfa JSON'u (sözleşmedeki format). Kaynaklar ve linkler koddan."""
        stories = []
        for s in sorted(page.stories, key=lambda s: -s.importance):
            ev = self.events[s.event_id]
            first = {}  # her kaynağın bu olaydaki ilk haberi
            for i in ev.article_ids:
                first.setdefault(self.articles[i]["source"], i)
            # Kartta kaynaklar eşit gösterilir: sıralamayı sources.py değil günlük sabit rastgelelik belirler
            sources = [{"name": src, "country": self.articles[i]["country"], "url": self.articles[i]["link"]}
                       for src, i in self._shuffled(first.items(), f"card{s.event_id}")]
            story = {"id": len(stories) + 1, "category": s.category, "importance": s.importance,
                     "headline": s.headline.strip(), "summary": s.summary.strip(), "sources": sources}
            img = s.image_article_id
            if img is None:  # agent seçmediyse görseli olan haberlerden biri
                img = next((i for i in self._shuffled(ev.article_ids, f"img{s.event_id}")
                            if self.articles[i].get("image")), None)
            if img is not None:
                a = self.articles[img]
                story |= {"image_url": a["image"], "image_source": a["source"], "image_source_url": a["link"]}
            stories.append(story)
        return {"date": TODAY, "stories": stories}


# ======================= Araç tanımları (Gemini'ye gösterilen) =======================

INT_LIST = {"type": "array", "items": {"type": "integer"}}

TOOLS = [
    ("list_events", "Lists today's events: a short description, which sources covered each one, how many "
     "different countries those sources are from, the article titles, and an importance hint (1-5) from the "
     "automatic grouping.",
     {"type": "object", "properties": {}}),
    ("get_event_articles", "Returns the titles and RSS summaries of the articles in an event, and whether each "
     "article has an image. Required for every story before submitting (submit_front_page checks this).",
     {"type": "object", "properties": {"event_id": {"type": "integer"}}, "required": ["event_id"]}),
    ("read_full_article", "Reads the full text of an article (up to 4000 characters). Optional: use it only when "
     "the RSS summaries are not enough to write a correct summary.",
     {"type": "object", "properties": {"article_id": {"type": "integer"}}, "required": ["article_id"]}),
    ("search_articles", "Keyword search over all of today's articles. Use it to find sources that covered an "
     "event but were missed by the grouping. event_id null in a result means the article belongs to no event.",
     {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}),
    ("merge_events", "Merges events that are actually the same event but were split by mistake.",
     {"type": "object", "properties": {"event_ids": INT_LIST, "description": {"type": "string"}},
      "required": ["event_ids", "description"]}),
    ("add_articles_to_event", "Adds articles found with search_articles to an event.",
     {"type": "object", "properties": {"event_id": {"type": "integer"}, "article_ids": INT_LIST},
      "required": ["event_id", "article_ids"]}),
    ("create_event", "Creates a new event from articles that the grouping missed (event_id null in "
     "search_articles), e.g. to cover a category with too few events. Returns the new event_id.",
     {"type": "object", "properties": {"article_ids": INT_LIST, "description": {"type": "string"}},
      "required": ["article_ids", "description"]}),
    ("submit_front_page", "Submits the front page. If it breaks the rules, a list of errors is returned; fix them "
     "and submit again. The job is done when it returns accepted=true.", FrontPage.model_json_schema()),
]


def make_system() -> str:
    return f"""You are the editor of a daily international news front page. Today is {TODAY}.
Readers see today's stories by category ({", ".join(CATEGORIES)}), ranked by your importance score.
Each card shows your headline and summary, plus every source that covered the event (added automatically
from the grouping, so the grouping must be correct).

You have tools. Decide yourself how to use them, but these steps are REQUIRED:
1. Call list_events and fix grouping mistakes: if the same event was split into several events, merge them
   with merge_events.
2. For important events, call search_articles with key terms to find sources that covered the event but were
   not grouped with it, and add them with add_articles_to_event. If you find a notable story that belongs to
   no event (event_id null), you may make it an event with create_event.
3. Pick {STORIES_MIN}-{STORIES_MAX} events for the front page. Skip trivial, lifestyle, sports and opinion items.
   Every category should have several stories (aim for at least 2 each outside World) if today's news allows
   it. If a category has too few events, use search_articles with topic words and create_event.
4. For EACH story, call get_event_articles first (submit_front_page rejects stories whose RSS summaries you
   have not seen; you can call it for several events in one step). Then write: category, importance (1-5),
   headline and summary, based on those summaries; read_full_article is optional. Optionally set image_article_id to an article of the
   event with has_image=true (otherwise one is chosen automatically).
5. Submit with submit_front_page, then fix whatever the validator rejects.

CATEGORIES: choose by TOPIC, not by geography. Most stories involve some country; that alone does not make
them World.
- World: politics, elections, conflict, diplomacy, crime and justice, disasters, society.
- Business: economy, markets, companies, trade, tariffs, jobs, energy prices.
- Technology: AI, tech companies, software, chips, cybersecurity, telecoms, tech regulation.
- Science: research, space, climate and environment science, nature.
- Health: medicine, diseases, public health, health systems, drugs.
Example: a government restricting AI chips is Technology; a central bank decision is Business.

IMPORTANCE (1-5): significance for a general global audience. Coverage by sources from different countries
is a signal; several sources from the same country are not. Importance {HIGH_IMPORTANCE}-5 requires sources
from at least {MIN_COUNTRIES_FOR_HIGH} countries. Use the full scale; not everything is 5.

WRITING RULES (in English):
- Use ONLY information from the tools. No facts, numbers or context from memory.
- headline: short, factual, neutral; no clickbait and no question headlines. Sentence case (capitalise only the
  first word and proper nouns), e.g. "EU and UK agree to suspend tariffs".
- Check spelling carefully, especially in headlines.
- summary: 2-3 neutral sentences with the facts the sources agree on. Do not attribute claims to one source
  as fact; if sources disagree, say so neutrally.
Briefly explain your reasoning in text before tool calls; it is logged.
"""


# ======================= Agent döngüsü =======================

def short(obj, n: int = 160) -> str:
    s = json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


def run_agent(llm: Gemini, room: Newsroom, log: Log) -> dict:
    config = types.GenerateContentConfig(
        system_instruction=make_system(),
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=n, description=d, parameters_json_schema=p) for n, d, p in TOOLS])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.3,
    )
    contents = [types.Content(role="user", parts=[types.Part(text="Prepare today's front page.")])]

    for step in range(1, MAX_STEPS + 1):
        response = llm.generate(contents, config)
        content = response.candidates[0].content
        contents.append(content)  # düşünce imzaları dahil; çok adımlı araç kullanımı için gerekli

        text = (response.text or "").strip() if not response.function_calls else \
            " ".join(p.text for p in content.parts if p.text and not p.thought).strip()
        if text:
            log(f"\n[{step}] 💭 {text}")
        if not response.function_calls:
            contents.append(types.Content(role="user", parts=[types.Part(
                text="You must submit the front page with the submit_front_page tool.")]))
            continue

        parts = []
        for call in response.function_calls:
            args = dict(call.args or {})
            log(f"[{step}] 🔧 {call.name}({short(args, 120) if call.name != 'submit_front_page' else '…'})")
            try:
                result = getattr(room, call.name)(**args)
            except Exception as e:
                result = {"error": f"{type(e).__name__}: {e}"}
            log(f"      → {short(result, 600 if call.name == 'submit_front_page' else 160)}")
            parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
        contents.append(types.Content(role="user", parts=parts))

        if room.result:
            log(f"\n✅ Ön sayfa {step}. adımda kabul edildi.")
            return room.result

    raise RuntimeError(f"Agent {MAX_STEPS} adımda kabul edilen bir ön sayfa üretemedi.")


# ======================= Veri hazırlama ve çalıştırma =======================

def load_news(refresh: bool, log: Log) -> list[dict]:
    """Bugünün tüm haberleri: günde bir kez çekilir, sonra dosyadan okunur."""
    news_file = DATA_DIR / f"news_{TODAY}.json"
    if news_file.exists() and not refresh:
        articles = json.loads(news_file.read_text())
        log(f"Bugünün haberleri önbellekten okundu ({len(articles)} haber).")
        return articles
    log("Kaynaklar çekiliyor...")
    articles = fetch_all()
    DATA_DIR.mkdir(exist_ok=True)
    news_file.write_text(json.dumps(articles, ensure_ascii=False, indent=2))
    (DATA_DIR / f"clusters_{TODAY}.json").unlink(missing_ok=True)  # yeni haberlerle eski gruplama geçersiz
    return articles


def build_newsroom(llm: Gemini, refresh: bool, log: Log) -> Newsroom:
    articles = load_news(refresh, log)
    if not articles:
        raise RuntimeError("Bugün hiçbir kaynaktan haber gelmedi.")

    # Gruplama önbelleğe alınır (aynı gün tekrar çalıştırmada Gemini'ye gitmez)
    cluster_file = DATA_DIR / f"clusters_{TODAY}.json"
    if cluster_file.exists():
        clusters = [Cluster(**{k: c[k] for k in ("event", "article_ids", "importance")})
                    for c in json.loads(cluster_file.read_text())]
        log(f"Gruplama önbellekten okundu ({len(clusters)} olay).")
    else:
        log("Haberler Gemini ile gruplanıyor...")
        clusters = cluster_articles(llm, articles)
        cluster_file.write_text(json.dumps(
            [c.model_dump() | {"articles": [articles[i] for i in c.article_ids]} for c in clusters],
            ensure_ascii=False, indent=2))
        log(f"{len(clusters)} olay bulundu.")
    return Newsroom(articles, clusters)


def contract_errors(front_page: dict) -> list[str]:
    """Ön sayfa CLAUDE.md'deki JSON sözleşmesine uyuyor mu? Uyumsuzlukların listesi (boşsa sorun yok).
    image_url, image_source, image_source_url opsiyonel ek alanlardır."""
    errors = []
    if not isinstance(front_page.get("date"), str):
        errors.append("date eksik")
    stories = front_page.get("stories")
    if not isinstance(stories, list) or not stories:
        return errors + ["stories boş ya da liste değil"]
    ids = [s.get("id") for s in stories]
    if len(ids) != len(set(ids)):
        errors.append("aynı id birden fazla haberde")
    for s in stories:
        sid = s.get("id")
        if not isinstance(sid, int):
            errors.append(f"id tam sayı değil: {sid!r}")
        if s.get("category") not in CATEGORIES:
            errors.append(f"haber {sid}: geçersiz kategori {s.get('category')!r}")
        if not isinstance(s.get("importance"), int) or not 1 <= s["importance"] <= 5:
            errors.append(f"haber {sid}: importance 1-5 değil ({s.get('importance')!r})")
        for key in ("headline", "summary"):
            if not isinstance(s.get(key), str) or not s[key].strip():
                errors.append(f"haber {sid}: {key} boş")
        sources = s.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"haber {sid}: sources boş")
            continue
        for src in sources:
            if not all(isinstance(src.get(k), str) and src[k] for k in ("name", "country", "url")):
                errors.append(f"haber {sid}: kaynakta name/country/url eksik: {src}")
    return errors


def save_front_page(front_page: dict) -> Path:
    """Sözleşmeye uyuyorsa output/front_page.json'a yazar. Uymuyorsa hata verir ve eski dosya yerinde kalır.
    Önce geçici dosyaya yazılıp sonra yer değiştirilir: arayüz yarım yazılmış bir dosya okumasın."""
    errors = contract_errors(front_page)
    if errors:
        raise ValueError("Ön sayfa sözleşmeye uymuyor, kaydedilmedi:\n  " + "\n  ".join(errors))
    FRONT_PAGE_FILE.parent.mkdir(exist_ok=True)
    tmp = FRONT_PAGE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(front_page, ensure_ascii=False, indent=2))
    tmp.replace(FRONT_PAGE_FILE)
    return FRONT_PAGE_FILE


def run(refresh: bool = False, on_log: Callable[[str], None] | None = None) -> dict:
    """Günün ön sayfasını üretir, output/front_page.json'a kaydeder ve döndürür."""
    log = Log(OUTPUT_DIR / f"agent_log_{TODAY}.txt", on_log)
    started = time.time()

    llm = Gemini()
    room = build_newsroom(llm, refresh, log)
    log(f"\n=== Agent başlıyor ({llm.model}) ===")
    front_page = run_agent(llm, room, log)
    path = save_front_page(front_page)
    log(f"{len(front_page['stories'])} haber kaydedildi: {path} — süre {time.time() - started:.0f} sn")
    return front_page


# ======================= Compare coverage =======================
# Arayüzde "Compare perspectives" butonuna basılınca o anda çalışır: sadece o olay ve seçili kaynaklar için.
# Sonucu arayüz önbelleğe alır (frontend.py, run_comparison).

class SourceView(BaseModel):
    source: str
    view: str


class Comparison(BaseModel):
    views: list[SourceView]


COMPARE_PROMPT = """You compare how international news outlets report the same event.
Event: {headline}
{summary}

Below is each outlet's article (full text, or only its short RSS summary when the full text was unavailable).
For EACH outlet write `view`: 2-3 sentences in English on how THIS outlet reports the event: what it
emphasises, which facts, voices or context it includes or leaves out compared with the others, and any notable
wording. Attribute to an outlet only what its own text says; use no outside knowledge. If outlets really report
the event the same way, say so plainly; never invent a difference. If only a short summary was available,
keep the view cautious and say it is based on a short summary.
{single}
Return exactly one item per outlet, with `source` spelled exactly as given.

{articles}
"""


def _rss_summaries(day: str) -> dict[str, str]:
    """O günün haberlerinden link -> RSS özeti (tam metin okunamazsa yedek olarak)."""
    news_file = DATA_DIR / f"news_{day}.json"
    if not news_file.exists():
        return {}
    return {a["link"]: a["title"] + ". " + a["summary"] for a in json.loads(news_file.read_text())}


def compare(story_id: int, source_names: list[str]) -> dict:
    """Seçili kaynakların bu olayı nasıl anlattığını karşılaştırır. Olayı yazmamış kaynaklar views'da yer almaz.
    Çıktı: {"story_id": 3, "views": [{"source": "BBC", "view": "..."}, ...]}"""
    front_page = json.loads(FRONT_PAGE_FILE.read_text())
    story = next((s for s in front_page["stories"] if s["id"] == story_id), None)
    if story is None:
        raise ValueError(f"story_id {story_id} bugünün ön sayfasında yok")
    chosen = [src for src in story["sources"] if src["name"] in source_names]
    if not chosen:
        return {"story_id": story_id, "views": []}
    if not os.getenv("GEMINI_API_KEY"):  # Gemini() sys.exit yapar; arayüz bunu yakalayamaz
        raise RuntimeError("GEMINI_API_KEY bulunamadı (.env).")

    # Tam metinler paralel okunur (arayüz en fazla ~30 sn bekletmek istiyor)
    with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
        texts = list(pool.map(lambda src: fetch_full_text(src["url"])[0], chosen))
    rss = _rss_summaries(front_page["date"])
    blocks = []
    for src, text in zip(chosen, texts):
        kind, body = ("FULL TEXT", text) if text else ("SHORT RSS SUMMARY ONLY", rss.get(src["url"], "(nothing available)"))
        blocks.append(f"=== source: {src['name']} | country: {src['country']} | {kind} ===\n{body}")

    names = [src["name"] for src in chosen]
    prompt = COMPARE_PROMPT.format(
        headline=story["headline"], summary=story["summary"], articles="\n\n".join(blocks),
        single="Only one outlet is given: describe how it frames the event, without comparing." if len(chosen) == 1 else "")
    config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=Comparison,
                                         temperature=0.2)
    views: dict[str, str] = {}
    llm = Gemini()
    for _ in range(2):  # eksik kaynak kalırsa bir kez daha dene
        parsed = llm.generate(prompt, config).parsed
        for v in (parsed.views if parsed else []):
            # Model bazen adı ülkesiyle yazıyor ("BBC (UK)"): parantezli kısmı at
            name = re.sub(r"\s*\(.*\)$", "", v.source.strip())
            if name in names and v.view.strip():
                views.setdefault(name, v.view.strip())
        if len(views) == len(names):
            break
    if not views:
        raise RuntimeError("Gemini karşılaştırma döndürmedi")
    return {"story_id": story_id, "views": [{"source": n, "view": views[n]} for n in names if n in views]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Günün haber ön sayfasını üretir.")
    parser.add_argument("--refresh", action="store_true", help="bugünün haberlerini yeniden çek")
    args = parser.parse_args()
    run(refresh=args.refresh)
