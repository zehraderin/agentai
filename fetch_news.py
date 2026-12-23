"""1. adım: kaynaklardan son 24 saatin haberlerini topla.

Tek başına çalıştırınca özet istatistik yazar ve data/news_YYYY-MM-DD.json kaydeder:
    python fetch_news.py
"""

import calendar
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

import feedparser
import requests

from sources import SOURCES

USER_AGENT = "NewsDigest/0.1 (university course project)"
TIMEOUT = 20  # saniye; yanıt vermeyen bir kaynak tüm akışı kilitlemesin
MAX_AGE_HOURS = 24

SITEMAP_NS = {
    "sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
    "image": "http://www.google.com/schemas/sitemap-image/1.1",
}


def clean_text(raw: str) -> str:
    """HTML etiketlerini ve fazla boşlukları temizle."""
    text = re.sub(r"<[^>]+>", " ", raw or "")
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def make_article(source: dict, title: str, summary: str, link: str, published: float,
                 image: str = "") -> dict:
    return {
        "source": source["name"],
        "country": source["country"],
        "type": source["type"],
        "title": clean_text(title),
        "summary": clean_text(summary)[:600],
        "link": link,
        "published": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(published)),
        "image": image,  # haberin görseli; feed'de yoksa ""
    }


def http_get(url: str) -> bytes:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
    resp.raise_for_status()
    return resp.content


def rss_image(entry) -> str:
    """RSS haberinin görseli. Kaynaklar farklı alan kullanıyor: media:content (Guardian, CGTN, The Hindu),
    media:thumbnail (BBC, France 24) ya da enclosure (Africanews). Birden fazlaysa en genişi alınır."""
    candidates = [*(entry.get("media_content") or []), *(entry.get("media_thumbnail") or [])]
    candidates += [{"url": l.get("href")} for l in entry.get("links", [])
                   if l.get("rel") == "enclosure" and l.get("type", "").startswith("image")]
    candidates = [c for c in candidates if c.get("url") and c.get("medium", "image") == "image"]
    if not candidates:
        return ""
    url = max(candidates, key=lambda c: int(c.get("width") or 0))["url"]
    # BBC feed'de sadece 240 piksellik küçük resim var; aynı adresin geniş hali de mevcut
    return url.replace("/ace/standard/240/", "/ace/standard/976/")


def fetch_rss(source: dict, cutoff: float) -> list[dict]:
    """Kaynağın tüm feed'lerini okur. Bir feed bozuksa diğerleri yine okunur; hepsi bozuksa hata verir."""
    articles, errors = [], []
    for url in source["feeds"]:
        try:
            feed = feedparser.parse(http_get(url))
            if not feed.entries:
                raise ValueError("feed boş")
        except Exception as e:
            errors.append(f"{url}: {type(e).__name__}: {e}")
            continue
        for entry in feed.entries:
            parsed = entry.get("published_parsed") or entry.get("updated_parsed")
            if not parsed or not entry.get("title") or not entry.get("link"):
                continue  # tarihi olmayan haberi güncel kabul etmiyoruz
            published = calendar.timegm(parsed)  # feedparser UTC verir
            if published >= cutoff:
                articles.append(make_article(source, entry.title, entry.get("summary", ""),
                                             entry.link, published, rss_image(entry)))
    if len(errors) == len(source["feeds"]):
        raise ValueError("; ".join(errors))
    for err in errors:
        print(f"  ⚠ {source['name']}: {err}")
    return articles


def fetch_sitemap(source: dict, cutoff: float) -> list[dict]:
    """RSS'i olmayan siteler (ör. TRT World) için: sitemap index'teki en yeni
    iki aylık sitemap'i okur (ay başında bir önceki ayın son günü de gelsin diye).
    Başlık, özet ve görsel <image:title> / <image:caption> / <image:loc> alanlarından alınır;
    tarih olarak <lastmod> (son güncelleme) kullanılır."""
    index = ET.fromstring(http_get(source["feeds"][0]))
    sitemap_urls = [loc.text for loc in index.findall("sm:sitemap/sm:loc", SITEMAP_NS)][:2]

    articles = []
    for sm_url in sitemap_urls:
        root = ET.fromstring(http_get(sm_url))
        for url in root.findall("sm:url", SITEMAP_NS):
            link = url.findtext("sm:loc", namespaces=SITEMAP_NS)
            lastmod = url.findtext("sm:lastmod", namespaces=SITEMAP_NS)
            title = url.findtext("image:image/image:title", namespaces=SITEMAP_NS)
            if not (link and lastmod and title):
                continue
            published = datetime.fromisoformat(lastmod.replace("Z", "+00:00")).timestamp()
            if published >= cutoff:
                summary = url.findtext("image:image/image:caption", default="", namespaces=SITEMAP_NS)
                image = url.findtext("image:image/image:loc", default="", namespaces=SITEMAP_NS)
                articles.append(make_article(source, title, summary, link, published, image))
    return articles


FETCHERS = {"rss": fetch_rss, "sitemap": fetch_sitemap}


def fetch_source(source: dict) -> tuple[dict, list[dict], str | None]:
    """Tek bir kaynağı çek. (kaynak, haberler, hata) döndürür."""
    cutoff = time.time() - MAX_AGE_HOURS * 3600
    try:
        return source, FETCHERS[source["kind"]](source, cutoff), None
    except Exception as e:  # ağ hatası, bozuk XML vb. — diğer kaynaklar etkilenmesin
        return source, [], f"{type(e).__name__}: {e}"


def fetch_all(verbose: bool = True) -> list[dict]:
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(fetch_source, SOURCES))

    seen_links, seen_titles, articles = set(), set(), []
    for source, items, error in results:
        if verbose:
            status = f"HATA: {error}" if error else f"{len(items):3} haber"
            print(f"  {source['name']:13} {source['country']:22} {status}")
        for a in items:
            # aynı haber farklı linkle ikinci kez gelebiliyor: aynı kaynakta aynı başlığı da tekrar say
            title_key = (a["source"], a["title"].lower())
            if a["link"] not in seen_links and title_key not in seen_titles:
                seen_links.add(a["link"])
                seen_titles.add(title_key)
                articles.append(a)
    return articles


if __name__ == "__main__":
    print("Kaynaklar çekiliyor...")
    articles = fetch_all()
    print(f"\nToplam {len(articles)} haber (son {MAX_AGE_HOURS} saat)")

    out = Path("data") / f"news_{date.today().isoformat()}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(articles, ensure_ascii=False, indent=2))
    print(f"Kaydedildi: {out}")
