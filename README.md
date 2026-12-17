# Trio 0.4.0

Mac için tek uygulama: **Codex** projeyi yönetir ve dosyaları değiştirir; **Claude** ve **Gemini** gerektiğinde, salt okunur olarak danışmanlık yapar.

1. Görevi yazarsın, bir mod seçersin (Tek, Eco, Dengeli, Pro).
2. Codex depoyu salt okunur inceler, plan çıkarır ve danışmanlara gerek olup olmadığına karar verir.
3. Claude (mimari, kullanıcı deneyimi) ve Gemini (performans, test) paralel ve salt okunur çalışır.
4. Plan ve öneriler sana gösterilir. Onaylarsan Trio önce bir git kontrol noktası alır, sonra Codex kodu yazar, testleri çalıştırır ve rapor verir.

Arayüz Türkçe ve İngilizce; açık, koyu ve sistem temasıyla çalışır. Ekran görüntüleri `docs/screenshots/` klasöründe.

## Kurulum (macOS)

Gerekenler: macOS 13 veya üstü, [uv](https://docs.astral.sh/uv/), ve resmî CLI'lar: `codex`, `claude`, `agy`. Yalnızca Codex zorunlu; diğerleri yoksa Trio onları atlar.

Depoyu klonla, sonra depo klasöründe şunları çalıştır:

```bash
uv sync --extra mac --extra test
uv run pytest -q                 # sahte CLI'larla 48 test; ağ ve kota kullanmaz
bash scripts/make-mac-app.sh     # ~/Applications/Trio.app oluşturur (simgesiyle)
open ~/Applications/Trio.app
```

0.3.0 kuruluysa bu klasörü yanına aç; eski klasör ve ayarlar olduğu gibi kalır. Çalışma geçmişi aynı yerde (`~/.local/state/peers-mcp/`) tutulduğu için 0.3.0 çalışmaları Geçmiş ekranında görünür.

**İlk açılış**

- **Ajanlar** ekranında (⌘5) her sağlayıcı için "Terminalde giriş yap"a bas. Terminal'de resmî giriş komutu açılır (`codex login`, `claude auth login`, `agy login`). Giriş tarayıcıda yapılır; Trio şifre veya token görmez ve saklamaz.
- macOS "Trio Terminal'i denetlemek istiyor" diye sorabilir. Giriş komutlarını açabilmek için izin ver.
- **Klasör seç** ile proje klasörünü aç.

Pencere açılmazsa tarayıcıda çalıştır: `.venv/bin/trio-app --browser`. Kayıtlar: `~/Library/Logs/Trio.log`.

## Kullanım

| Kısayol | İşlev |
|---|---|
| ⌘K | Komut paleti: ekranlar, modlar, tema, dil, projeler |
| ⌘N | Yeni görev |
| ⌘↵ | Planla; onay bekleniyorsa onayla |
| ⌘. | Çalışmayı durdur |
| ⌘O | Proje klasörü aç |
| ⌘B / ⌘⌥B | Kenar çubuğu / ajan paneli |
| ⌘1–6 | Çalışma alanı, Geçmiş, Analiz, Hafıza, Ajanlar, Ayarlar |

**Modlar**

| Mod | Ne yapar |
|---|---|
| Tek | Yalnızca Codex. Karşılaştırma için. |
| Eco | Codex en fazla bir danışmana kısa sorular sorar. En az token. |
| Dengeli | Codex gerektiğinde danışır. Varsayılan. (0.3'teki "Üçlü".) |
| Pro | Her açık danışmana her zaman sorulur, daha ayrıntılı yanıt istenir. |
| Konsey, Gece, Yerel | Planlanan. Arayüzde görünür ama seçilemez. |

**Güvenlik**

- Codex dosya değiştirmeden önce `refs/trio/checkpoints/…` altına bir kontrol noktası yazılır. Çalışma dizinine ve stash listesine dokunulmaz. Rapor, geri alma komutunu gösterir; geri alma otomatik yapılmaz.
- Kaydedilmemiş değişikliklerin varsa onay ekranı bunu söyler. Trio onları silmez ve rapordaki farka Codex'in işi olarak yazmaz.
- Danışmanlar geçici kopyalarda çalışır; dosya değiştirirlerse rapor bunu uyarı olarak gösterir.

**Proje hafızası** (⌘4): Codex her planda kısa proje notlarını görür (en fazla 250 kelime, sabitlenenler önce). Notları sen ekleyebilirsin; her başarılı çalışma da tek satırlık bir karar notu bırakır (aynı görev tekrarlanınca not güncellenir, en fazla 30 otomatik not). Anahtar, şifre veya token içeren metinler ve `.env` gibi dosyalar reddedilir.

**Kaynak kullanımı**: Token sayıları her CLI'ın bu Mac'te bildirdiği değerlerdir ve "yerel ölçüm" olarak etiketlenir. Abonelik kotası tahmin edilmez. Kota yalnızca sağlayıcı kendisi bildiriyorsa (şimdilik `agy usage`) Ajanlar ekranında "sağlayıcı bildirdi" etiketiyle gösterilir; Codex ve Claude için "bilgi yok" yazar.

## Dosyalar nerede

- Ayarlar: `~/.config/trio/settings.json` (Trio yalnızca bu dosyaya yazar).
- Çalışma kayıtları, farklar, hafıza: `~/.local/state/peers-mcp/projects/<proje>-<hash>/`. Depoya hiçbir şey yazılmaz.
- Roller ve profiller: `~/.config/peers-mcp/profiles.toml` (örnek: `examples/profiles.toml`).
- Depo kökündeki `AGENTS.md`: Codex bunu her çalıştırmada kendiliğinden okur.

## Nasıl çalışır

| Aşama | Komut | İzin |
|---|---|---|
| Plan | `codex exec --json --sandbox read-only --output-schema …` | Salt okunur |
| Danışma | `claude -p --permission-mode plan …` ve `agy -p --mode plan --sandbox …`, geçici kopyalarda, paralel | Salt okunur, dosya hash kontrolü |
| Onay | Sen | — |
| Kontrol noktası | `git stash create` + `git update-ref refs/trio/checkpoints/<id>` | Çalışma dizinine dokunmaz |
| Uygulama | `codex exec --json --sandbox workspace-write --output-schema …` | Yalnızca proje klasörüne yazar |

**Telemetri:** Anthropic'in belgelediği `DISABLE_TELEMETRY` ve `DISABLE_ERROR_REPORTING` değişkenleri Claude Code'un metriklerini kapatır. Trio bunları varsayılan olarak açmaz; istersen `~/Applications/Trio.app/Contents/MacOS/Trio` içindeki iki satırın başındaki `#` işaretini kaldır.

## Geliştirme

- Arayüzü sahte CLI'larla, gerçek ajan çağırmadan açmak için: `uv run python scripts/demo_server.py /tmp/triodemo 8765 demotoken --seed`, sonra tarayıcıda `http://127.0.0.1:8765/`.
- Uçtan uca arayüz testi ve ekran görüntüleri: `uv run python scripts/ui_check.py http://127.0.0.1:8765 docs/screenshots` (Playwright gerekir).
- Metinler `scripts/i18n_source.py` içinde iki dil yan yana durur; `python scripts/i18n_source.py` JSON'ları üretir, `python scripts/check_i18n.py` eksik anahtar arar.

Ayrıntılar: `CHANGELOG.md`, `docs/FEATURES.md` (uygulanan ve planlanan), `docs/DESIGN.md` (tasarım yaklaşımı).

MIT
