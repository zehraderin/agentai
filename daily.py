"""Sabah çalıştırması: günün ön sayfasını üretir ve eski dosyaları temizler.

1. Haberleri çeker, gruplar, editör agent'ı çalıştırır, sonucu output/front_page.json'a yazar (agent.run).
2. 7 günden eski data/ ve output/ dosyalarını siler.

    python daily.py              # bugünün ön sayfası
    python daily.py --refresh    # bugünün haberlerini önbellekten değil yeniden çeker
"""

import argparse
import time

from agent import DATA_DIR, FRONT_PAGE_FILE, OUTPUT_DIR, run

KEEP_DAYS = 7


def cleanup(days: int = KEEP_DAYS) -> int:
    cutoff = time.time() - days * 86400
    old = [f for d in (DATA_DIR, OUTPUT_DIR) if d.exists() for f in d.iterdir()
           if f.is_file() and f != FRONT_PAGE_FILE and f.stat().st_mtime < cutoff]
    for f in old:
        f.unlink()
    return len(old)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Günün haber ön sayfasını üretir.")
    parser.add_argument("--refresh", action="store_true", help="bugünün haberlerini yeniden çek")
    run(refresh=parser.parse_args().refresh)
    print(f"{cleanup()} eski dosya silindi.")
