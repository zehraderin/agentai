"""Haber editörü agent'ı.

Kullanıcı birkaç kaynak seçer (arayüzde 4). Haber toplama ve ilk gruplama sabit adımlardır
(fetch_news.py, clustering.py). Editörlük işi ise araç kullanan bir Gemini agent'ına bırakılır:
hangi olayları seçeceğine ve gruplamadaki hataları nasıl düzelteceğine kendisi karar verir, seçilen
kaynakların tam metinlerini okuyup karşılaştırır. Taslağını submit_digest ile gönderir; kurallara
uymuyorsa hata listesi alır ve düzeltir.

    python agent.py --sources "BBC,Al Jazeera,TRT World,CGTN"
    python agent.py                 # kaynak verilmezse sources.py'deki tüm kaynaklar
    python agent.py --refresh       # bugünün haberlerini önbellekten değil yeniden çeker

Haberler günde bir kez tüm kaynaklardan çekilip data/news_TARİH.json'a kaydedilir; her çalıştırma bu
dosyadan sadece seçilen kaynakların haberlerini alır.
"""

import argparse
import hashlib
import json
import os
import random
import time
from collections.abc import Callable
from datetime import date
from pathlib import Path

import requests
import trafilatura
from google.genai import types

from clustering import Cluster, cluster_articles
from email_format import Digest, render
from fetch_news import USER_AGENT, fetch_all
from llm import Gemini
from sources import SOURCES

DATA_DIR, OUTPUT_DIR = Path("data"), Path("output")
TOP_STORIES = int(os.getenv("DIGEST_TOP_STORIES", "5"))  # en fazla kaç ana olay
STORIES_MIN = 3        # en az kaç ana olay (o gün bu kadar uygun olay yoksa, olan kadar)
MIN_EVENT_SOURCES = 2  # bir olayın ana olay olabilmesi için seçilen kaynaklardan kaçının yazmış olması gerekir
MAX_STEPS = 40
WORDS_MAX = 1800  # ~10 dakikalık okuma; alt sınır yok (metni şişirmeye itiyordu)
BRIEFS_MIN, BRIEFS_MAX = 3, 5  # kısa haber sayısı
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


# ======================= Agent'ın çalışma alanı =======================

class Newsroom:
    def __init__(self, articles: list[dict], clusters: list[Cluster], sources: list[dict]):
        self.articles = articles
        self.sources = sources
        self.events: dict[int, Cluster] = dict(enumerate(clusters))
        self.next_id = len(clusters)
        self.result: tuple[str, str, str] | None = None
        self.read_attempted: set[int] = set()  # read_full_article çağrılan haberler
        self.read_ok: set[int] = set()         # tam metni gerçekten alınabilen haberler

    # ---- yardımcılar ----
    def _sources(self, ev: Cluster) -> list[str]:
        present = {self.articles[i]["source"] for i in ev.article_ids}
        return [s["name"] for s in self.sources if s["name"] in present]

    @staticmethod
    def _shuffled(items: list, salt) -> list:
        """Listeyi o günün tarihine bağlı sabit bir rastgelelikle karıştırır. Böylece hiçbir kaynak
        (ör. listede ilk sırada olduğu için) agent'a sistematik olarak önce gösterilmez;
        aynı gün tekrar çalıştırınca aynı sıra çıkar."""
        items = list(items)
        random.Random(f"{TODAY}:{salt}").shuffle(items)
        return items

    def _event_of(self, article_id: int) -> int | None:
        return next((eid for eid, ev in self.events.items() if article_id in ev.article_ids), None)

    def _eligible_events(self) -> int:
        return sum(len(self._sources(ev)) >= MIN_EVENT_SOURCES for ev in self.events.values())

    # ---- araçlar (agent bunları çağırır) ----
    def list_events(self) -> list[dict]:
        rows = [{"event_id": eid, "event": ev.event, "importance": ev.importance,
                 "sources": self._shuffled(self._sources(ev), f"s{eid}")}
                for eid, ev in self.events.items()]
        rows = self._shuffled(rows, "events")  # eşit sıralamada da kaynak sırası belirleyici olmasın
        return sorted(rows, key=lambda r: (len(r["sources"]), r["importance"]), reverse=True)

    def get_event_articles(self, event_id: int) -> dict:
        ev = self.events.get(event_id)
        if ev is None:
            return {"error": f"event_id {event_id} does not exist"}
        return {"event": ev.event, "articles": [
            {"article_id": i, "source": self.articles[i]["source"], "country": self.articles[i]["country"],
             "title": self.articles[i]["title"], "summary": self.articles[i]["summary"]}
            for i in self._shuffled(ev.article_ids, f"a{event_id}")]}

    def read_full_article(self, article_id: int) -> dict:
        if not 0 <= article_id < len(self.articles):
            return {"error": f"article_id {article_id} does not exist"}
        a = self.articles[article_id]
        self.read_attempted.add(article_id)
        try:
            page = requests.get(a["link"], headers={"User-Agent": USER_AGENT}, timeout=20)
            page.raise_for_status()
            text = trafilatura.extract(page.text) or ""
        except Exception as e:
            return {"error": f"could not fetch: {type(e).__name__}"}
        if len(text) < 200:
            return {"error": "no full text available (possibly a paywall or video page)"}
        self.read_ok.add(article_id)
        return {"source": a["source"], "title": a["title"], "text": text[:4000]}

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

    def submit_digest(self, stories: list[dict], briefs: list[dict]) -> dict:
        """Taslağı kurallara göre denetler. Hata varsa listeyi döndürür; yoksa e-postayı oluşturur."""
        try:
            digest = Digest(stories=stories, briefs=briefs)
        except Exception as e:
            return {"accepted": False, "errors": [f"schema error: {e}"]}

        errors, seen = [], set()
        stories_min = min(STORIES_MIN, self._eligible_events())
        if not stories_min <= len(digest.stories) <= TOP_STORIES:
            errors.append(f"{len(digest.stories)} main stories; must be between {stories_min} and {TOP_STORIES}.")
        for s in digest.stories:
            ev = self.events.get(s.event_id)
            if ev is None:
                errors.append(f"event_id {s.event_id} does not exist.")
                continue
            if s.event_id in seen:
                errors.append(f"event_id {s.event_id} is used twice.")
            seen.add(s.event_id)
            covered = self._sources(ev)
            if len(covered) < MIN_EVENT_SOURCES:
                errors.append(f"'{s.headline}': covered by only {len(covered)} of the selected sources; "
                              f"at least {MIN_EVENT_SOURCES} required.")
            # Olayı yazan her kaynağın tam metni okunmuş olmalı. Bir kaynağın bu olaydaki haberlerinin
            # hiçbiri okunamıyorsa (paywall vb.) ve hepsi denenmişse o kaynak muaf tutulur.
            read_sources = {self.articles[i]["source"] for i in ev.article_ids if i in self.read_ok}
            unread = [src for src in covered if src not in read_sources and not all(
                i in self.read_attempted for i in ev.article_ids if self.articles[i]["source"] == src)]
            if unread:
                ids = [i for i in ev.article_ids if self.articles[i]["source"] in unread]
                errors.append(f"'{s.headline}': read the full text of at least one article from each source that "
                              f"covered this event; not read yet: {unread} (article_ids: {ids}).")
            # Görüş satırı sadece tam metni okunan kaynaklara yazılabilir; okunan her kaynağın da satırı olmalı.
            viewed = [v.source for v in s.source_views]
            if len(viewed) != len(set(viewed)):
                errors.append(f"'{s.headline}': a source appears more than once in source_views.")
            if set(viewed) - read_sources:
                errors.append(f"'{s.headline}': source_views may only contain sources whose full text you read for "
                              f"this event; not read: {sorted(set(viewed) - read_sources)}.")
            if read_sources - set(viewed):
                errors.append(f"'{s.headline}': you read the full text of {sorted(read_sources - set(viewed))} "
                              f"but gave no source_view for them.")

        briefs_min = min(BRIEFS_MIN, len(self.events) - len(seen))
        if not briefs_min <= len(digest.briefs) <= BRIEFS_MAX:
            errors.append(f"{len(digest.briefs)} briefs; must be between {briefs_min} and {BRIEFS_MAX}.")
        for b in digest.briefs:
            if b.event_id not in self.events:
                errors.append(f"brief event_id {b.event_id} does not exist.")
            elif b.event_id in seen:
                errors.append(f"event_id {b.event_id} is both a main story and a brief.")

        texts = [t for s in digest.stories for t in (s.headline, s.what_happened, *(v.view for v in s.source_views))]
        texts += [b.sentence for b in digest.briefs]
        words = sum(len(t.split()) for t in texts)
        if words > WORDS_MAX:
            errors.append(f"{words} words in total; must be at most {WORDS_MAX} (10 minute read).")
        if errors:
            return {"accepted": False, "errors": errors}

        self.result = render(digest, self.events, self.articles, self.sources)
        return {"accepted": True, "words": words}


# ======================= Araç tanımları (Gemini'ye gösterilen) =======================

INT_LIST = {"type": "array", "items": {"type": "integer"}}

TOOLS = [
    ("list_events", "Lists today's events: which of the selected sources covered each one, and its importance (1-5).",
     {"type": "object", "properties": {}}),
    ("get_event_articles", "Returns the titles and RSS summaries of the articles in an event.",
     {"type": "object", "properties": {"event_id": {"type": "integer"}}, "required": ["event_id"]}),
    ("read_full_article", "Reads the full text of an article (up to 4000 characters). Required: for each main story, "
     "at least one article from every source that covered it (submit_digest checks this).",
     {"type": "object", "properties": {"article_id": {"type": "integer"}}, "required": ["article_id"]}),
    ("search_articles", "Keyword search over all of today's articles from the selected sources. Use it to find "
     "sources that covered an event but were missed by the grouping. event_id null in a result means the article "
     "belongs to no event.",
     {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}),
    ("merge_events", "Merges events that are actually the same event but were split by mistake.",
     {"type": "object", "properties": {"event_ids": INT_LIST, "description": {"type": "string"}},
      "required": ["event_ids", "description"]}),
    ("add_articles_to_event", "Adds articles found with search_articles to an event.",
     {"type": "object", "properties": {"event_id": {"type": "integer"}, "article_ids": INT_LIST},
      "required": ["event_id", "article_ids"]}),
    ("submit_digest", "Submits the final draft. If it breaks the rules, a list of errors is returned; fix them and "
     "submit again. The job is done when it returns accepted=true.", Digest.model_json_schema()),
]


def make_system(sources: list[dict]) -> str:
    return f"""You are the editor of a daily comparative world-news email. Today is {TODAY}.
The reader chose these sources: {", ".join(f"{s['name']} ({s['country']})" for s in sources)}.

GOAL: a briefing the reader finishes in 5-10 minutes that covers the day's most important world news AND shows,
for each main event, how each of the chosen sources reports it.

You have tools. Decide yourself how to use them, but these steps are REQUIRED:
1. Call list_events and fix grouping mistakes: if the same event was split into several events, merge them
   with merge_events.
2. For EVERY event you pick as a main story, call search_articles with its key terms to find sources that
   covered it but were not grouped with it, and add them with add_articles_to_event. The email's
   "No matching article found in" line is computed from the grouping, so the grouping must be correct.
3. Pick {STORIES_MIN}-{TOP_STORIES} main events covered by at least {MIN_EVENT_SOURCES} of the chosen sources,
   preferring global significance and variety of topics and regions.
4. For EACH main story, read the full text of at least one article from EVERY source that covered it with
   read_full_article (submit_digest rejects the draft otherwise).
5. Write the digest, submit it with submit_digest, then fix whatever the validator rejects.

WRITING RULES (in English):
- Use ONLY information from the tools. No facts, numbers or context from memory.
- what_happened: 2-3 neutral sentences with the facts sources agree on.
- source_views: one item for EACH source whose full text you read for this event (and only those).
  Say concretely what that source emphasises, includes or omits, or how its wording differs from the others.
  Attribute to a source only what its own text says. If sources really report the event the same way, say so
  plainly; never invent a difference.
- briefs: {BRIEFS_MIN}-{BRIEFS_MAX} other notable events, one neutral sentence each.
- At most {WORDS_MAX} words in total. Be concise; do NOT pad sentences with filler or adjectives.
Briefly explain your reasoning in text before tool calls; it is logged.
"""


# ======================= Agent döngüsü =======================

def short(obj, n: int = 160) -> str:
    s = json.dumps(obj, ensure_ascii=False)
    return s if len(s) <= n else s[:n] + "…"


def run_agent(llm: Gemini, room: Newsroom, log: Log) -> tuple[str, str, str]:
    config = types.GenerateContentConfig(
        system_instruction=make_system(room.sources),
        tools=[types.Tool(function_declarations=[
            types.FunctionDeclaration(name=n, description=d, parameters_json_schema=p) for n, d, p in TOOLS])],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.3,
    )
    contents = [types.Content(role="user", parts=[types.Part(text="Prepare today's email.")])]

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
                text="You must submit the draft with the submit_digest tool.")]))
            continue

        parts = []
        for call in response.function_calls:
            args = dict(call.args or {})
            log(f"[{step}] 🔧 {call.name}({short(args, 120) if call.name != 'submit_digest' else '…'})")
            try:
                result = getattr(room, call.name)(**args)
            except Exception as e:
                result = {"error": f"{type(e).__name__}: {e}"}
            log(f"      → {short(result)}")
            parts.append(types.Part.from_function_response(name=call.name, response={"result": result}))
        contents.append(types.Content(role="user", parts=parts))

        if room.result:
            log(f"\n✅ Taslak {step}. adımda kabul edildi.")
            return room.result

    raise RuntimeError(f"Agent {MAX_STEPS} adımda kabul edilen bir taslak üretemedi.")


# ======================= Veri hazırlama ve çalıştırma =======================

def select_sources(names: list[str] | None) -> list[dict]:
    if not names:
        return list(SOURCES)
    by_name = {s["name"]: s for s in SOURCES}
    unknown = [n for n in names if n not in by_name]
    if unknown:
        raise ValueError(f"Bilinmeyen kaynak: {unknown}. Seçenekler: {list(by_name)}")
    return [by_name[n] for n in names]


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
    for old in DATA_DIR.glob(f"clusters_{TODAY}_*.json"):  # yeni haberlerle eski gruplamalar geçersiz
        old.unlink()
    return articles


def build_newsroom(llm: Gemini, sources: list[dict], refresh: bool, log: Log, run_id: str) -> Newsroom:
    names = {s["name"] for s in sources}
    articles = [a for a in load_news(refresh, log) if a["source"] in names]
    log(f"Seçilen kaynaklardan {len(articles)} haber: {', '.join(s['name'] for s in sources)}")
    if not articles:
        raise RuntimeError("Seçilen kaynaklardan bugün hiç haber gelmedi.")

    # Aynı kaynak seçimi için gruplama önbelleğe alınır (aynı gün tekrar çalıştırmada Gemini'ye gitmez)
    cluster_file = DATA_DIR / f"clusters_{TODAY}_{run_id}.json"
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
    return Newsroom(articles, clusters, sources)


def run_id_for(sources: list[dict]) -> str:
    """Kaynak seçimine özel kısa kimlik: aynı seçimin dosyaları (gruplama, log, bülten) aynı adı taşır."""
    return hashlib.md5(",".join(sorted(s["name"] for s in sources)).encode()).hexdigest()[:8]


def digest_path(source_names: list[str] | None) -> Path:
    """Bu kaynak seçimi için bugünün bülten dosyası (HTML). Düz metin hali aynı adla .txt."""
    return OUTPUT_DIR / f"digest_{TODAY}_{run_id_for(select_sources(source_names))}.html"


def run(source_names: list[str] | None = None, refresh: bool = False,
        on_log: Callable[[str], None] | None = None) -> tuple[str, str, str]:
    """Seçilen kaynaklar için bülteni üretir; (konu, html, düz metin) döndürür. Arayüz bunu çağırır."""
    sources = select_sources(source_names)
    run_id = run_id_for(sources)
    log = Log(OUTPUT_DIR / f"agent_log_{TODAY}_{run_id}.txt", on_log)
    started = time.time()

    llm = Gemini()
    room = build_newsroom(llm, sources, refresh, log, run_id)
    log(f"\n=== Agent başlıyor ({llm.model}) ===")
    subject, html_body, text_body = run_agent(llm, room, log)

    stem = OUTPUT_DIR / f"digest_{TODAY}_{run_id}"
    stem.with_suffix(".html").write_text(html_body)
    stem.with_suffix(".txt").write_text(text_body)
    log(f"Konu: {subject}")
    log(f"Kaydedildi: {stem}.html — süre {time.time() - started:.0f} sn")
    return subject, html_body, text_body


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seçilen kaynaklar için karşılaştırmalı haber bülteni üretir.")
    parser.add_argument("--sources", help='virgülle ayrılmış kaynak adları, ör. "BBC,Al Jazeera,TRT World,CGTN"')
    parser.add_argument("--refresh", action="store_true", help="bugünün haberlerini yeniden çek")
    args = parser.parse_args()
    run([n.strip() for n in args.sources.split(",")] if args.sources else None, refresh=args.refresh)
