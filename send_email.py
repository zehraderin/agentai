"""Bülteni Gmail üzerinden e-postayla gönderir.

Ayarlar (.env):
    GMAIL_ADDRESS        gönderen Gmail adresi
    GMAIL_APP_PASSWORD   Gmail "uygulama şifresi" (normal şifre DEĞİL):
                         Google Hesabı > Güvenlik > 2 Adımlı Doğrulama açık olmalı > Uygulama şifreleri
"""

import os
import smtplib
from email.message import EmailMessage

from dotenv import load_dotenv

load_dotenv()


def email_configured() -> bool:
    return bool(os.getenv("GMAIL_ADDRESS") and os.getenv("GMAIL_APP_PASSWORD"))


def send_email(to: str, subject: str, html_body: str, text_body: str) -> None:
    sender, password = os.getenv("GMAIL_ADDRESS"), os.getenv("GMAIL_APP_PASSWORD")
    if not (sender and password):
        raise RuntimeError("E-posta ayarlı değil: .env dosyasına GMAIL_ADDRESS ve GMAIL_APP_PASSWORD ekleyin.")

    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, to
    msg.set_content(text_body)                   # HTML göstermeyen e-posta istemcileri için düz metin
    msg.add_alternative(html_body, subtype="html")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as smtp:
        smtp.login(sender, password.replace(" ", ""))  # Google şifreyi boşluklu gösterir
        smtp.send_message(msg)
