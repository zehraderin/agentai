"""İlk gruplama: tüm başlıkları tek seferde Gemini'ye verip aynı olayı anlatan
haberleri kümeler. Agent bu kümelerle işe başlar, gerekirse düzeltir."""

from google.genai import types
from pydantic import BaseModel

from llm import Gemini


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
- Single-article clusters are allowed for notable stories only; skip trivial, lifestyle, sports and opinion items.
- `event`: one short, neutral English sentence describing the event.
- `importance`: 1-5, how significant the event is for a general global audience.

Articles (id | source (country) | title | summary):
{articles}
"""


def cluster_articles(llm: Gemini, articles: list[dict]) -> list[Cluster]:
    lines = [f"{i} | {a['source']} ({a['country']}) | {a['title']} | {a['summary'][:200]}"
             for i, a in enumerate(articles)]
    response = llm.generate(
        PROMPT.format(n_sources=len({a["source"] for a in articles}), articles="\n".join(lines)),
        types.GenerateContentConfig(response_mime_type="application/json",
                                    response_schema=Clustering, temperature=0.2))
    if response.parsed is None:
        raise RuntimeError(f"Gemini geçerli JSON döndürmedi:\n{(response.text or '')[:500]}")

    # Modelin uydurduğu ya da birden fazla kümede kullandığı id'leri temizle
    used, clusters = set(), []
    for c in response.parsed.clusters:
        ids = [i for i in dict.fromkeys(c.article_ids) if 0 <= i < len(articles) and i not in used]
        if ids:
            used.update(ids)
            clusters.append(Cluster(event=c.event, article_ids=ids, importance=c.importance))
    return clusters
