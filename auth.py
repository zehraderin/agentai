"""Supabase ile hesap işlemleri: kayıt, giriş, çıkış ve kullanıcı tercihleri.

Ayarlar (.env veya Streamlit secrets): SUPABASE_URL, SUPABASE_ANON_KEY
Tablo: user_preferences (user_id, categories, sources), kurulum SQL'i README'de.
Ayarlar yoksa auth_enabled() False döner ve uygulama hesapsız (oturum bazlı) çalışır.
"""

import os

import streamlit as st
from dotenv import load_dotenv

load_dotenv()


def _setting(name: str) -> str:
    value = os.getenv(name, "")
    if not value:
        try:
            value = st.secrets.get(name, "")  # bulutta Streamlit secrets
        except Exception:
            value = ""
    return value


def auth_enabled() -> bool:
    return bool(_setting("SUPABASE_URL") and _setting("SUPABASE_ANON_KEY"))


def _client():
    """Her kullanıcı oturumu kendi istemcisini kullanır (girişler karışmasın diye paylaşılmaz)."""
    if "supabase_client" not in st.session_state:
        from supabase import create_client
        st.session_state.supabase_client = create_client(_setting("SUPABASE_URL"), _setting("SUPABASE_ANON_KEY"))
    return st.session_state.supabase_client


def current_user():
    """Giriş yapmış kullanıcının {'id', 'email'} bilgisi; giriş yoksa None."""
    return st.session_state.get("user")


def sign_up(email: str, password: str) -> str:
    """Kayıt olur. 'signed_in' ya da 'confirm_email' döner; hata olursa Exception fırlatır."""
    result = _client().auth.sign_up({"email": email, "password": password})
    if result.session and result.user:
        st.session_state.user = {"id": result.user.id, "email": result.user.email}
        return "signed_in"
    return "confirm_email"  # Supabase'de e-posta doğrulaması açıksa kullanıcı önce maili onaylar


def sign_in(email: str, password: str) -> None:
    result = _client().auth.sign_in_with_password({"email": email, "password": password})
    st.session_state.user = {"id": result.user.id, "email": result.user.email}


def sign_out() -> None:
    try:
        _client().auth.sign_out()
    except Exception:
        pass  # çıkışta ağ hatası olsa bile yerel oturumu kapat
    st.session_state.pop("user", None)
    st.session_state.pop("supabase_client", None)


def load_preferences():
    """Kayıtlı tercihleri (categories, sources) döner; kayıt yoksa None."""
    user = current_user()
    rows = _client().table("user_preferences").select("categories,sources").eq("user_id", user["id"]).execute().data
    return rows[0] if rows else None


def save_preferences(categories: list[str], sources: list[str]) -> None:
    user = current_user()
    _client().table("user_preferences").upsert(
        {"user_id": user["id"], "categories": categories, "sources": sources}).execute()


def delete_preferences() -> None:
    user = current_user()
    _client().table("user_preferences").delete().eq("user_id", user["id"]).execute()
