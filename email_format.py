"""E-postanın içeriği: agent'ın doldurduğu taslak şeması ve onu HTML + düz metne çeviren render().

"No matching article found in" satırı ve kaynak linkleri modele bırakılmaz, burada koddan hesaplanır."""

import html
from datetime import date

from pydantic import BaseModel

from clustering import Cluster


class SourceView(BaseModel):
    source: str              # tam metni okunan kaynağın adı
    view: str                # bu kaynağın olayı nasıl anlattığı / neyi öne çıkardığı


class Story(BaseModel):
    event_id: int
    headline: str
    what_happened: str
    source_views: list[SourceView]  # tam metni okunan her kaynak için ayrı satır


class Brief(BaseModel):
    event_id: int
    sentence: str


class Digest(BaseModel):
    """'Digest' = günün haber bülteni: ana olaylar + kısa haberler."""
    stories: list[Story]
    briefs: list[Brief]


def sources_for(cluster: Cluster, articles: list[dict], sources: list[dict]) -> list[tuple[str, str]]:
    """Kümede yer alan her kaynak için ilk linki döndür (kaynak listesi sırasıyla)."""
    links = {}
    for i in cluster.article_ids:
        links.setdefault(articles[i]["source"], articles[i]["link"])
    return [(s["name"], links[s["name"]]) for s in sources if s["name"] in links]


def missing_sources(cluster: Cluster, articles: list[dict], sources: list[dict]) -> list[str]:
    present = {articles[i]["source"] for i in cluster.article_ids}
    return [s["name"] for s in sources if s["name"] not in present]


def render(digest: Digest, events: dict[int, Cluster], articles: list[dict],
           sources: list[dict]) -> tuple[str, str, str]:
    """(konu, html, düz metin) döndürür. `events`: event_id -> küme; `sources`: kullanıcının seçtiği kaynaklar."""
    today = date.today().strftime("%d %B %Y")
    names = ", ".join(s["name"] for s in sources)
    subject = f"Daily News Briefing – {today} | {names}"

    e = html.escape
    link_style = 'style="color:#1a5fb4"'
    h = [
        '<div style="font-family:Georgia,serif;max-width:640px;margin:auto;color:#222;line-height:1.55">',
        '<h1 style="font-size:22px;margin-bottom:4px">Daily News Briefing</h1>',
        f'<p style="color:#666;margin-top:0">{today} · {len(articles)} articles from {e(names)}</p>',
    ]
    t = [subject, "=" * len(subject), ""]

    for n, s in enumerate(digest.stories, 1):
        ev = events[s.event_id]
        links = sources_for(ev, articles, sources)
        missing = missing_sources(ev, articles, sources)
        h.append(f'<h2 style="font-size:18px;border-top:2px solid #222;padding-top:12px">{n}. {e(s.headline)}</h2>')
        h.append(f"<p><b>What happened:</b> {e(s.what_happened)}</p>")
        h.append('<p style="margin-bottom:4px"><b>Different perspectives:</b></p><ul style="margin-top:0">')
        t += [f"{n}. {s.headline}", f"What happened: {s.what_happened}", "Different perspectives:"]
        country = {src["name"]: src["country"] for src in sources}
        for v in s.source_views:
            h.append(f"<li><b>{e(v.source)} ({e(country.get(v.source, '?'))}):</b> {e(v.view)}</li>")
            t.append(f"  • {v.source} ({country.get(v.source, '?')}): {v.view}")
        viewed = {v.source for v in s.source_views}
        others = [name for name, _ in links if name not in viewed]
        if others:  # olayı yazmış ama tam metni alınamamış kaynaklar (paywall vb.)
            h.append(f"<li>Also reported by {e(', '.join(others))} (full text not available).</li>")
            t.append(f"  • Also reported by {', '.join(others)} (full text not available).")
        h.append("</ul>")
        if missing:
            h.append(f'<p style="color:#666;font-size:14px"><b>No matching article found in:</b> {e(", ".join(missing))}</p>')
            t.append(f"No matching article found in: {', '.join(missing)}")
        h.append('<p style="font-size:14px">🔗 ' + " · ".join(
            f'<a href="{e(url)}" {link_style}>{e(name)}</a>' for name, url in links) + "</p>")
        t += ["Sources: " + " | ".join(f"{name}: {url}" for name, url in links), ""]

    if digest.briefs:
        h.append('<h2 style="font-size:18px;border-top:2px solid #222;padding-top:12px">In brief</h2><ul>')
        t.append("In brief")
        for b in digest.briefs:
            name, url = sources_for(events[b.event_id], articles, sources)[0]
            h.append(f'<li>{e(b.sentence)} <a href="{e(url)}" {link_style}>({e(name)})</a></li>')
            t.append(f"  • {b.sentence} ({name}: {url})")
        h.append("</ul>")

    h.append('<p style="color:#888;font-size:12px;border-top:1px solid #ccc;padding-top:8px">'
             "This briefing was generated automatically by an AI agent (Gemini) from the selected sources' "
             "articles. See the original articles for full details.</p></div>")
    return subject, "\n".join(h), "\n".join(t)
