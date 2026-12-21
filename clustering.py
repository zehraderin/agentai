"""İlk gruplama: tüm başlıkları tek seferde Gemini'ye verip aynı olayı anlatan
haberleri kümeler. Agent bu kümelerle işe başlar, gerekirse düzeltir."""

from collections import defaultdict

from google.genai import types
from pydantic import BaseModel

from llm import Gemini


PER_SOURCE = 15  # gruplamaya her kaynaktan gönderilen haber sayısı (en yeniler)


class Cluster(BaseModel):
    event: str               # olayın kısa, tarafsız tanımı (İngilizce)
    article_ids: list[int]
    importance: int          # 1-5: küresel önem


class Clustering(BaseModel):
    clusters: list[Cluster]


PROMPT = """You are a news editor. Below are today's headlines from {n_sources} international news outlets.
Group the articles that report on the SAME specific event or development (not just the same broad topic:
"Ukraine war" is too broad; "Zelenskyy asks G20 for faster missile deliveries" is right).

Rules:
- Each article id may appear in at most one cluster.
- Put every newsworthy article in a cluster. An event covered by only one outlet is its own single-article
  cluster; do NOT drop it just because no other outlet covered it. Expect roughly 50-70 clusters.
- Skip only trivial items: lifestyle, sports, entertainment, opinion/analysis columns, quizzes, videos without news.
- `event`: one short, neutral English sentence describing the event.
- `importance`: 1-5, how significant the event is for a general global audience.

Articles (id | source (country) | title | summary):
{articles}
"""


def balanced_ids(articles: list[dict], per_source: int = PER_SOURCE) -> list[int]:
    """Her kaynaktan en yeni `per_source` haberin id'si. Çok haber yayınlayan bir kaynak gruplamaya
    hâkim olmasın diye her kaynaktan eşit sayıda haber gider (daha azı varsa hepsi). Seçilmeyen haberler
    kaybolmaz: agent search_articles ile bulup olaylara ekleyebilir."""
    by_source = defaultdict(list)
    for i, a in enumerate(articles):
        by_source[a["source"]].append(i)
    picked = []
    for ids in by_source.values():
        picked += sorted(ids, key=lambda i: articles[i]["published"], reverse=True)[:per_source]
    return sorted(picked)


def cluster_articles(llm: Gemini, articles: list[dict]) -> list[Cluster]:
    allowed = balanced_ids(articles)
    lines = [f"{i} | {articles[i]['source']} ({articles[i]['country']}) | {articles[i]['title']} | "
             f"{articles[i]['summary'][:200]}" for i in allowed]
    response = llm.generate(
        PROMPT.format(n_sources=len({a["source"] for a in articles}), articles="\n".join(lines)),
        types.GenerateContentConfig(response_mime_type="application/json",
                                    response_schema=Clustering, temperature=0.2))
    if response.parsed is None:
        raise RuntimeError(f"Gemini geçerli JSON döndürmedi:\n{(response.text or '')[:500]}")

    # Modelin uydurduğu ya da birden fazla kümede kullandığı id'leri temizle
    allowed, used, clusters = set(allowed), set(), []
    for c in response.parsed.clusters:
        ids = [i for i in dict.fromkeys(c.article_ids) if i in allowed and i not in used]
        if ids:
            used.update(ids)
            clusters.append(Cluster(event=c.event, article_ids=ids, importance=c.importance))
    return clusters
