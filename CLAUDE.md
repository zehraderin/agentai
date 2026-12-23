# CLAUDE.md

Bu dosya projede çalışan herkes (ve Claude Code) için: proje ne, nereye gidiyor, hangi kararlar neden verildi. Kurulum ve çalıştırma için [README.md](README.md).

## Proje

Lisans son sınıf dersinin final projesi, iki kişilik grup. Gemini ile çalışan bir haber agent'ı.

**Teslim: 25 Aralık 2026, 23:59 (STIX).** Geç teslim kabul edilmiyor. Teslim edilecekler:
- Hocanın şablonuyla rapor (.docx): Abstract, Introduction, Method, Conclusion, References
- 5–10 dakikalık video, YouTube'a "Unlisted" yüklenir, linki rapora yazılır
- Uygulama linki: bu GitHub reposu yeterli

Takvim ve iş bölümünün ayrıntıları plan sayfasında: https://claude.ai/artifact/DAgceN29AbXX4UaPeZ48oT

## Şu anki durum

- **Agent tarafı hazır** (`agent` branch'i): `python daily.py` günün ön sayfasını `output/front_page.json`'a yazar; `agent.compare()` karşılaştırmayı yapar. Eski bülten, abonelik, e-posta ve eski `app.py` kaldırıldı.
- **Uygulama tarafı** (`frontend` branch'i): `frontend.py` (arayüz) ve `auth.py` (Supabase hesapları).
- Akış ve çalıştırma README'de.

## Hedef: haber uygulaması

- Ana sayfa (giriş yapmadan): kategorilere göre (World, Business, Technology, Science, Health) günün Top Stories'i.
- Haber kartı: başlık, 2–3 cümle özet, haberi yazan tüm kaynaklar ve linkleri.
- "Compare coverage" butonu: o haberin seçili kaynaklarda nasıl anlatıldığını karşılaştırır.
- Sağ üstte hesap: e-posta + şifre ile giriş, kullanıcı kaynaklarını ve kategorilerini seçer.

### Mimari

1. **Her sabah bir kez, tüm kaynaklarla:** haber çekme (sabit kod) → gruplama (tek Gemini çağrısı) → editör agent → JSON dosyası.
2. **Editör agent:** araçlarla çalışır (`list_events`, `get_event_articles`, `read_full_article`, `search_articles`, `merge_events`, `add_articles_to_event`, `create_event`). Günün 30–40 olayı için başlık, özet, kategori ve önem puanı yazar. Sonucu `submit_front_page` ile gönderir; kod kuralları kontrol eder, ihlal varsa agent hata listesi alıp düzeltir. Projeyi "agent" yapan kısım bu geri bildirim döngüsü.
3. **Uygulama:** sadece JSON'u okur. Kullanıcının kaynak / kategori seçimi agent'ı yeniden çalıştırmaz; sıradan kod kategorilere göre filtreler ve önem puanına göre sıralar. Seçili kaynaklar kartları filtrelemez, karşılaştırmada kullanılır; kartta olayı yazan tüm kaynaklar görünür.
4. **Compare coverage:** kullanıcı basınca o anda, sadece o olay ve seçili kaynaklar için çalışır; sonuç önbelleğe alınır.

### JSON sözleşmesi

Agent tarafı ile uygulama tarafını bağlayan format. Değiştirmek gerekirse iki taraf birlikte karar verir. Agent dosyayı `output/front_page.json`'a yazar (yazmadan önce bu formata uyduğunu kontrol eder); uygulama oradan okur.

```json
{
  "date": "2026-12-18",
  "stories": [
    {
      "id": 3,
      "category": "World",
      "importance": 5,
      "headline": "...",
      "summary": "...",
      "sources": [
        {"name": "BBC", "country": "UK", "url": "..."},
        {"name": "Al Jazeera", "country": "Qatar", "url": "..."}
      ],
      "image_url": "...",
      "image_source": "BBC",
      "image_source_url": "..."
    }
  ]
}
```

- `importance`: 1–5
- `category`: World, Business, Technology, Science, Health (kesin liste)
- `sources`: olayı yazan tüm kaynaklar
- `image_url`, `image_source`, `image_source_url`: opsiyonel. Kart görseli, görselin geldiği kaynak ve o haberin linki. Olayı yazan kaynakların hiçbirinin feed'inde görsel yoksa bu alanlar olmaz.
- Top Stories listesi JSON'da yok: uygulama, kullanıcının seçimine uyan haberleri `importance`'a göre sıralayıp kendisi çıkarır. Böylece kişiselleştirme agent'ı yeniden çalıştırmaz.
- Arayüz geliştirmek için örnek veri: [sample_front_page.json](sample_front_page.json). Haberler ve linkler uydurmadır.

Karşılaştırma ayrı bir fonksiyon: `compare(story_id, kaynak listesi)`. Çıktısı:

```json
{
  "story_id": 3,
  "views": [
    {"source": "BBC", "view": "..."},
    {"source": "Al Jazeera", "view": "..."}
  ]
}
```

Seçili kaynaklardan biri haberi yazmamışsa `views` listesinde yer almaz.

## İş bölümü

| Taraf | Kapsam | Dosyalar |
|---|---|---|
| Agent (Zehra) | Kategori feed'leri, haber çekme, gruplama, editör agent, JSON çıktısı, karşılaştırma fonksiyonu | sources.py, fetch_news.py, clustering.py, agent.py, llm.py, daily.py |
| Uygulama (arkadaşımız) | Ana sayfa, kartlar, Customize ekranı, filtreleme, Compare butonu, Supabase Auth, opsiyonel deploy | frontend.py, auth.py, .streamlit/ ve uygulamaya ait yeni dosyalar |

Herkes kendi branch'inde çalışır ve pull request ile `main`'e birleştirir. Başka tarafın dosyasında değişiklik gerekiyorsa önce o kişiyle konuşulur.

## Verilen kararlar

- **Kapsam basit tutulur.** Ders projesi; sunumda yapılan iş anlatılacak. Ek değerlendirme, karşılaştırmalı deney gibi işler istenmedikçe eklenmez. Basit ve açıklanabilir çözüm tercih edilir.
- **Model: `gemini-3.5-flash-lite`.** `gemini-3.8-flash` çok yavaştı ve sık sık aşırı yüklüydü.
- **Agent günde bir kez çalışır.** Her kaynak kombinasyonu için ayrı çalıştırmak hem yavaş (1–4 dakika) hem pahalı olurdu.
- **Kaynaklara etiket yok.** "Batı / Batı dışı" gibi gruplamalar kullanılmaz. Amaç farklı bakış açılarını göstermek; bu bir kullanıcı deneyimi hedefi, tarafsızlık iddiası değil.
- **Kaynak çeşitliliği:**
  - Kartta olayı yazan tüm kaynaklar eşit gösterilir. Sıralamayı `sources.py`'deki liste sırası belirlemez (ilk sürümde bu yüzden link hep BBC / Guardian oluyordu).
  - Önem için kaynak değil farklı ülke sayılır (`country` alanı); aynı ülkeden iki kaynak ağırlığı ikiye katlamaz.
  - Gruplamaya her kaynaktan eşit sayıda haber gider.
- **"En çok okunan" yok.** Gerçek okunma verisi yok; önem puanı agent'tan gelir.
- **Soru-cevap / chat agent yok.**
- **Hesap: Supabase Auth.** Şifreleri kendimiz saklamıyoruz. Giriş 22 Aralık akşamına kadar çalışmazsa kişiselleştirme hesapsız teslim edilir.
- **Deploy opsiyonel.** Teslim için GitHub reposu yeterli. Karar 21 Aralık akşamı verilecek.
- **Kullanıcıya görünen her şey İngilizce** (arayüz, başlıklar, özetler, karşılaştırmalar). Kod yorumları Türkçe.
- **Gizli bilgiler sadece `.env`'de** (Gemini anahtarı, Supabase ayarları). Repo herkese açık: `.env`, öğrenci numarası ya da kişisel bilgi asla commit edilmez.
- **Abonelik ve sabah e-postası yok.** Kapsamı büyütmemek için kaldırıldı. Agent'ı demodan önce elle çalıştırmak yeterli (`python daily.py`). Abonelik ve e-posta kodu kaldırıldı.
- **Kategoriler:** World, Business, Technology, Science, Health.

## Claude ile çalışırken

- Sadece istenen değişikliği yap. Ek düzenleme, refactor, dosya silme veya yeni dosya gerekiyorsa önce öner ve onay bekle.
- JSON sözleşmesini tek taraflı değiştirme.
- Commit ve push sadece istenince.
