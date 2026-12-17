# Değişiklik günlüğü

## 0.4.0 — Tasarım önizlemesi (2026-12-15)

### Arayüz
- Arayüz baştan yazıldı. Yapı: kenar çubuğu, çalışma alanı, ajan paneli, durum çubuğu. Ekranlar: Çalışma alanı, Geçmiş, Analiz, Proje hafızası, Ajanlar, Ayarlar.
- Teknoloji: düz ES modülleri, harici bağımlılık ve CDN yok. Dosyalar: `static/css/app.css`, `static/js/*`, `static/i18n/*`, `static/img/*`.
- Açık, koyu ve sistem teması. Tema ilk boyamadan önce uygulanır (yanıp sönme yok) ve yeniden yüklemede korunur. Rahat ve sıkı yoğunluk seçenekleri var.
- Türkçe ve İngilizce arayüz (375 anahtar). İki dil tek kaynaktan (`scripts/i18n_source.py`) üretilir.
- "Partisyon" görünümü: her ajan bir satır, her aşama bir bölüm, onay noktasında durak işareti. Çalışırken canlı güncellenir.
- Komut paleti (⌘K) ve klavye kısayolları (⌘N, ⌘↵, ⌘., ⌘O, ⌘B, ⌘⌥B, ⌘1–6, Esc).
- Ajan paneli: durum, rol, canlı token ve süre, giriş durumu, açma/kapama.
- Geçmiş ekranı: arama, mod filtresi, proje veya tüm projeler kapsamı, ayrıntı çekmecesi (plan, danışma, sonuç, fark, dışa aktarma).
- Analiz ekranı: KPI'lar, moda ve ajana göre grafikler, günlük token, görev türü dağılımı, n= sayıları, küçük örneklem uyarısı, yöntem açıklaması.
- Uygulama simgesi (`scripts/assets/Trio.icns`).

### Çalıştırma
- Modlar Tek, Eco, Dengeli ve Pro oldu. 0.3'teki `trio` modu artık `balanced` olarak kaydedilir; eski ad takma ad olarak kabul edilir. Karşılaştırma sonucunda uyumluluk için `trio` anahtarı da döner.
- Planlanan modlar (Konsey, Gece, Yerel) arka uçta "henüz uygulanmadı" hatasıyla reddedilir.
- Plan şemasına `complexity`, `category` ve `consult_agents` alanları eklendi.
- Ajanlar ayarlardan kapatılabilir. Kurulu olmayan danışman, çalışmayı bozmadan atlanır ve not düşülür.
- Onaydan sonra git kontrol noktası alınır (`refs/trio/checkpoints/<id>`). Fark bu noktaya göre hesaplanır; kullanıcının önceden kaydedilmemiş değişiklikleri Codex'e yazılmaz, gizli dosyalar farkta gösterilmez.
- Çalışma başına token uyarı eşiği eklendi.
- macOS bildirimleri: onay gerektiğinde ve çalışma bittiğinde.
- Odak dosyası seçimi: macOS çoklu dosya seçicisi.
- Markdown dışa aktarma (`~/Downloads`).

### Hafıza ve ayarlar
- Proje hafızası (`memory.py`): 11 tür, sabitleme, düzenleme, silme, istem önizlemesi ve Markdown dışa aktarma. Gizli bilgi süzgeci ve hassas dosya listesi var.
  - Planlama istemine en fazla 250 kelime eklenir.
  - Otomatik notlar: aynı görevin notu güncellenir, toplamda en fazla 30 otomatik not tutulur.
- Kalıcı ayarlar (`settings.py`, `~/.config/trio/settings.json`). Doğrulama ve atomik yazma yapılır.
- Kota: yalnızca sağlayıcının bildirdiği değer gösterilir (`agy usage`). Diğerleri "bilgi yok" olarak döner.

### API
Yeni uç noktalar:
- `/api/settings`, `/api/modes`
- `/api/projects/pin`, `/api/runs/active`, `/api/runs/{id}/diff`
- `/api/history`, `/api/history/{id}`, `/api/history/{id}/export`
- `/api/analytics`
- `/api/memory`, `/api/memory/{id}`, `/api/memory/export`
- `/api/quota/{agent}`, `/api/pick-files`

### Testler
- 33 eski test korunuyor. Yeni testler: `tests/test_v04.py` (15 test). Toplam 48.
- Eski testlerde iki değişiklik var:
  - `test_trio_flow_with_approval`: paralellik ölçümü anlık sahte yanıtlarla belirsiz kaldığı için `FAKE_SLEEP=0.8` eklendi.
  - Mod beklentisi: `rec["mode"] == "balanced"`.
- Yeni betikler:
  - `scripts/check_i18n.py`: JS'de kullanılan her anahtarın iki dilde de var olduğunu ve yer tutucuların eşleştiğini denetler.
  - `scripts/demo_server.py`: sahte CLI'larla örnek veri üretir.
  - `scripts/ui_check.py`: Playwright ile uçtan uca akış ve ekran görüntüsü alır.

### Korunanlar
- `peers` komutu ve `peers-mcp` MCP sunucusu değişmedi.
- Giriş yine yalnızca resmî CLI komutlarıyla yapılır.

## 0.3.0
- Tek Mac uygulaması: Starlette arka ucu, pywebview penceresi, Terminal ile giriş, plan → danışma → onay → uygulama akışı.

## 0.2.0
- Durum klasörü depo dışına taşındı, profiller, CLI yedeği.

## 0.1.1
- Paralel `git stash create` sırasında oluşan index.lock yarışı düzeltildi.
