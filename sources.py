# Her kaynağın birden fazla feed'i olabilir (World, Business, Technology, Science, Health).
# Haberin kategorisini feed değil agent belirler; feed'ler sadece konu çeşitliliği için.
# Kategori feed'i olmayan kaynaklarda (Al Jazeera, Africanews, TRT World) genel feed kullanılır.
SOURCES = [
    {"name": "BBC", "country": "UK", "type": "public", "kind": "rss", "feeds": [
        "https://feeds.bbci.co.uk/news/world/rss.xml",
        "https://feeds.bbci.co.uk/news/business/rss.xml",
        "https://feeds.bbci.co.uk/news/technology/rss.xml",
        "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml",
        "https://feeds.bbci.co.uk/news/health/rss.xml"]},
    {"name": "The Guardian", "country": "UK", "type": "independent", "kind": "rss", "feeds": [
        "https://www.theguardian.com/world/rss",
        "https://www.theguardian.com/business/rss",
        "https://www.theguardian.com/technology/rss",
        "https://www.theguardian.com/science/rss",
        "https://www.theguardian.com/society/health/rss"]},
    {"name": "DW", "country": "Germany", "type": "public", "kind": "rss", "feeds": [
        "https://rss.dw.com/rdf/rss-en-top",
        "https://rss.dw.com/rdf/rss-en-bus",
        "https://rss.dw.com/rdf/rss-en-science"]},
    {"name": "France 24", "country": "France", "type": "public", "kind": "rss", "feeds": [
        "https://www.france24.com/en/rss",
        "https://www.france24.com/en/business-tech/rss",
        "https://www.france24.com/en/health/rss"]},
    {"name": "NPR", "country": "USA", "type": "public", "kind": "rss", "feeds": [
        "https://feeds.npr.org/1004/rss.xml",   # World
        "https://feeds.npr.org/1006/rss.xml",   # Business
        "https://feeds.npr.org/1019/rss.xml",   # Technology
        "https://feeds.npr.org/1007/rss.xml",   # Science
        "https://feeds.npr.org/1128/rss.xml"]},  # Health
    {"name": "Al Jazeera", "country": "Qatar", "type": "public", "kind": "rss", "feeds": [
        "https://www.aljazeera.com/xml/rss/all.xml"]},
    {"name": "TRT World", "country": "Türkiye", "type": "public", "kind": "sitemap", "feeds": [
        "https://www.trtworld.com/sitemap_index.xml"]},
    {"name": "CGTN", "country": "China", "type": "public", "kind": "rss", "feeds": [
        "https://www.cgtn.com/subscribe/rss/section/world.xml",
        "https://www.cgtn.com/subscribe/rss/section/business.xml",
        "https://www.cgtn.com/subscribe/rss/section/tech-sci.xml"]},
    {"name": "The Hindu", "country": "India", "type": "independent", "kind": "rss", "feeds": [
        "https://www.thehindu.com/news/international/feeder/default.rss",
        "https://www.thehindu.com/business/feeder/default.rss",
        "https://www.thehindu.com/sci-tech/technology/feeder/default.rss",
        "https://www.thehindu.com/sci-tech/science/feeder/default.rss",
        "https://www.thehindu.com/sci-tech/health/feeder/default.rss"]},
    {"name": "Africanews", "country": "Africa (pan-African)", "type": "independent", "kind": "rss", "feeds": [
        "https://www.africanews.com/feed/rss"]},
]
