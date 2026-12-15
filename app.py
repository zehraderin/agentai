"""Arayüz: kullanıcı 4 haber kaynağı seçer, agent bülteni hazırlar, bülten ekranda gösterilir ve e-postayla gönderilir.
Kullanıcı ayrıca her sabah 08:00'de otomatik bülten almak için abone olabilir (gönderimi daily.py yapar).
Site bir erişim koduyla korunur: kod .env'de (bulutta Streamlit secrets'ta) ACCESS_CODE olarak tanımlanır.

    streamlit run app.py
"""

import hmac
import os
import re

import streamlit as st
import streamlit.components.v1 as components
from dotenv import load_dotenv

import subscribers
from agent import run
from send_email import email_configured, send_email
from sources import SOURCES

N_SOURCES = 4
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

st.set_page_config(page_title="Daily News Briefing", page_icon="📰", layout="centered")
st.title("📰 Daily News Briefing")

# Erişim kodu: doğru kod girilene kadar sayfanın geri kalanı gösterilmez.
load_dotenv()
ACCESS_CODE = os.getenv("ACCESS_CODE", "")
if not ACCESS_CODE:
    st.error("ACCESS_CODE is not set (in .env, or in Streamlit secrets on the cloud).")
    st.stop()
if not st.session_state.get("authorized"):
    with st.form("access"):
        code = st.text_input("Access code", type="password")
        if st.form_submit_button("Enter"):
            if hmac.compare_digest(code.encode(), ACCESS_CODE.encode()):
                st.session_state.authorized = True
                st.rerun()
            st.error("Wrong access code.")
    st.stop()

st.write(f"Choose {N_SOURCES} news sources. An AI agent reads today's articles from them and writes a short "
         "briefing that compares how each source reports the main events.")

labels = {f"{s['name']} ({s['country']})": s["name"] for s in SOURCES}
chosen = st.multiselect(f"News sources (choose {N_SOURCES})", list(labels), max_selections=N_SOURCES)
email = st.text_input("Your email address", placeholder="name@example.com")

if not email_configured():
    st.info("Email sending is not set up yet (GMAIL_ADDRESS / GMAIL_APP_PASSWORD in .env). "
            "The briefing will only be shown on this page.")

ready = len(chosen) == N_SOURCES and (not email or EMAIL_RE.match(email))
if email and not EMAIL_RE.match(email):
    st.warning("Please enter a valid email address.")
can_subscribe = len(chosen) == N_SOURCES and bool(email) and bool(EMAIL_RE.match(email))

col_create, col_subscribe = st.columns(2)
create = col_create.button("Create briefing now", type="primary", disabled=not ready, use_container_width=True)
if col_subscribe.button("Subscribe (every day at 08:00)", disabled=not can_subscribe, use_container_width=True):
    new = subscribers.subscribe(email, [labels[c] for c in chosen])
    st.success(f"Subscribed! {email} will receive a briefing from these sources every day at 08:00 (Turkey time)."
               if new else f"Updated: {email} will now receive a briefing from these sources every day at 08:00.")

with st.expander("Unsubscribe"):
    unsub_email = st.text_input("Email address to unsubscribe", key="unsub_email")
    if st.button("Unsubscribe", disabled=not unsub_email):
        if subscribers.unsubscribe(unsub_email):
            st.success(f"{unsub_email} has been unsubscribed.")
        else:
            st.info(f"{unsub_email} is not subscribed.")

if create:
    with st.status("Preparing your briefing… (usually 1-4 minutes)", expanded=True) as status:
        progress = {"stage": None, "read": 0}

        def show(stage: str, label: str | None = None):
            if stage != progress["stage"]:
                progress["stage"] = stage
                status.write(stage)
            status.update(label=label or stage)

        def on_log(msg: str):
            # Agent'ın teknik logu yerine kullanıcıya sadece sade aşamaları göster.
            # Ayrıntılı log yine output/agent_log_*.txt dosyasına yazılıyor.
            if "Kaynaklar çekiliyor" in msg or "haberleri önbellekten" in msg:
                show("Fetching today's news…")
            elif "gruplanıyor" in msg or "Gruplama önbellekten" in msg:
                show("Grouping stories…")
            elif "Agent başlıyor" in msg:
                show("Choosing the main stories…")
            elif "🔧 read_full_article" in msg:
                progress["read"] += 1
                show("Reading full articles…", f"Reading full articles… ({progress['read']} read)")
            elif "🔧 submit_digest" in msg:
                show("Writing your briefing…")

        try:
            subject, html_body, text_body = run([labels[c] for c in chosen], on_log=on_log)
        except Exception as e:
            status.update(label="Something went wrong", state="error")
            st.error(f"The briefing could not be created: {e}")
            st.stop()
        status.update(label="Briefing ready", state="complete", expanded=False)

    st.session_state["digest"] = (subject, html_body, text_body)
    if email and email_configured():
        try:
            send_email(email, subject, html_body, text_body)
            st.success(f"Sent to {email}")
        except Exception as e:
            st.error(f"The briefing was created but the email could not be sent: {e}")

if "digest" in st.session_state:
    subject, html_body, _ = st.session_state["digest"]
    st.subheader(subject)
    components.html(html_body, height=900, scrolling=True)
