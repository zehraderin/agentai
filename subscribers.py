"""Abonelik kaydı: kim abone, hangi 4 kaynağı seçti, en son ne zaman e-posta aldı.

Şimdilik yerel bir JSON dosyasında (subscribers.json, git'e girmez) tutuluyor.
Buluta geçerken sadece bu dosya Supabase'e bağlanacak; app.py ve daily.py aynı fonksiyonları kullanmaya devam edecek.
"""

import json
from datetime import datetime
from pathlib import Path

FILE = Path("subscribers.json")


def load() -> list[dict]:
    return json.loads(FILE.read_text()) if FILE.exists() else []


def _save(subs: list[dict]) -> None:
    tmp = FILE.with_suffix(".tmp")  # önce geçici dosyaya yaz: yazarken hata olursa liste bozulmasın
    tmp.write_text(json.dumps(subs, ensure_ascii=False, indent=2))
    tmp.replace(FILE)


def subscribe(email: str, sources: list[str]) -> bool:
    """Aboneliği kaydeder. Adres zaten kayıtlıysa kaynak seçimini günceller. Yeni aboneyse True döner."""
    email = email.strip().lower()
    subs = load()
    for s in subs:
        if s["email"] == email:
            s["sources"] = sources
            _save(subs)
            return False
    subs.append({"email": email, "sources": sources,
                 "subscribed_at": datetime.now().isoformat(timespec="seconds"), "last_sent": None})
    _save(subs)
    return True


def unsubscribe(email: str) -> bool:
    """Aboneliği siler. Adres kayıtlı değilse False döner."""
    email = email.strip().lower()
    subs = load()
    kept = [s for s in subs if s["email"] != email]
    _save(kept)
    return len(kept) < len(subs)


def mark_sent(email: str, day: str) -> None:
    """Aynı gün iki kez e-posta gitmesin diye son gönderim tarihini kaydeder."""
    subs = load()
    for s in subs:
        if s["email"] == email:
            s["last_sent"] = day
    _save(subs)
