"""Gemini istemcisi: geçici yoğunluk hatalarında bekleyip tekrar dener.

Ayarlar (.env):
    GEMINI_API_KEY   zorunlu
    GEMINI_MODEL     model (varsayılan gemini-3.5-flash-lite)
"""

import os
import sys
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()

MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

RETRYABLE = {429, 500, 503, 504}  # kota / geçici sunucu hataları
WAITS = [5, 15, 30, 60, 120]      # denemeler arası bekleme (sn)


class Gemini:
    def __init__(self):
        api_key = os.getenv("GEMINI_API_KEY")
        if not api_key:
            sys.exit("GEMINI_API_KEY bulunamadı (.env).")
        # SDK'nın kendi sessiz tekrar denemelerini kapatıyoruz; ne olduğunu görebilmek için kendimiz yapıyoruz.
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            timeout=180_000, retry_options=types.HttpRetryOptions(attempts=1)))
        self.model = MODEL

    def generate(self, contents, config: types.GenerateContentConfig) -> types.GenerateContentResponse:
        for wait in [*WAITS, None]:
            try:
                return self.client.models.generate_content(model=self.model, contents=contents, config=config)
            except errors.APIError as e:
                if e.code not in RETRYABLE or wait is None:
                    raise
                print(f"   ⏳ {self.model}: {e.code} {e.status}; {wait} sn sonra tekrar deneniyor", flush=True)
                time.sleep(wait)
