"""Günlük gönderim: her sabah 08:00'de (bulutta GitHub Actions) çalıştırılır.

1. Bugün henüz e-posta almamış aboneleri okur.
2. Aynı 4 kaynağı seçen aboneleri gruplar; her grup için bülten bir kez üretilir
   (o gün bu seçim için bülten zaten üretildiyse yeniden kullanılır).
3. E-postaları gönderir. Bir abonede ya da bir grupta hata olursa diğerleri etkilenmez.
4. 7 günden eski data/ ve output/ dosyalarını siler.

    python daily.py             # gerçek gönderim
    python daily.py --dry-run   # bültenleri üretir ama e-posta göndermez
"""

import argparse
import time
from collections import defaultdict
from pathlib import Path

import subscribers
from agent import DATA_DIR, OUTPUT_DIR, TODAY, digest_path, run
from send_email import send_email

KEEP_DAYS = 7


def mask(email: str) -> str:
    """Loglarda e-posta adresini gizle (bulutta loglar herkese açık olabilir): ali@gmail.com -> a***@gmail.com"""
    name, _, domain = email.partition("@")
    return f"{name[:1]}***@{domain}"


def get_digest(sources: list[str]) -> tuple[str, str, str]:
    """Bu kaynak seçimi için bugünün bültenini döndürür; yoksa agent'ı çalıştırıp üretir."""
    html_file = digest_path(sources)
    if html_file.exists():
        text = html_file.with_suffix(".txt").read_text()
        print(f"  Bugün üretilmiş bülten kullanılıyor: {html_file.name}")
        return text.splitlines()[0], html_file.read_text(), text
    return run(sources)


def cleanup(days: int = KEEP_DAYS) -> int:
    cutoff = time.time() - days * 86400
    old = [f for d in (DATA_DIR, OUTPUT_DIR) if d.exists() for f in d.iterdir()
           if f.is_file() and f.stat().st_mtime < cutoff]
    for f in old:
        f.unlink()
    return len(old)


def main(dry_run: bool = False) -> None:
    pending = [s for s in subscribers.load() if s.get("last_sent") != TODAY]
    print(f"{TODAY}: bugün e-posta bekleyen {len(pending)} abone")

    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for s in pending:
        groups[tuple(sorted(s["sources"]))].append(s["email"])

    sent = failed = 0
    for n, (sources, emails) in enumerate(groups.items(), 1):
        print(f"\n[{n}/{len(groups)}] {', '.join(sources)} → {len(emails)} abone")
        try:
            subject, html_body, text_body = get_digest(list(sources))
        except Exception as e:
            print(f"  ✗ Bülten üretilemedi: {type(e).__name__}: {e}")
            failed += len(emails)
            continue
        for email in emails:
            if dry_run:
                print(f"  (dry-run) gönderilmedi: {mask(email)}")
                continue
            try:
                send_email(email, subject, html_body, text_body)
                subscribers.mark_sent(email, TODAY)
                sent += 1
                print(f"  ✓ gönderildi: {mask(email)}")
            except Exception as e:
                failed += 1
                print(f"  ✗ gönderilemedi: {mask(email)}: {type(e).__name__}: {e}")

    removed = cleanup()
    print(f"\nÖzet: {sent} gönderildi, {failed} başarısız, {removed} eski dosya silindi.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Abonelere günlük bülteni gönderir.")
    parser.add_argument("--dry-run", action="store_true", help="e-posta göndermeden dene")
    main(parser.parse_args().dry_run)
