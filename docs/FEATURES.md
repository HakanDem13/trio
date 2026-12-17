# Trio 0.4.0 özellikleri

Durum işaretleri: **Çalışıyor** (uygulandı ve otomatik testle doğrulandı), **Kısmi** (çalışıyor ama sınırlı), **Planlanan** (arayüzde görünür, çalışmaz).

## Uygulama kabuğu
| Özellik | Durum | Not |
|---|---|---|
| Kenar çubuğu, çalışma alanı, ajan paneli, durum çubuğu | Çalışıyor | Panel ⌘B / ⌘⌥B ile gizlenir; 1180 pikselin altında ajan paneli kendiliğinden kapanır |
| Açık / koyu / sistem teması | Çalışıyor | Yeniden yüklemede korunur, macOS görünümünü canlı izler |
| Rahat / sıkı yoğunluk | Çalışıyor | |
| Türkçe / İngilizce | Çalışıyor | Ajanlara giden istemler dil seçiminden etkilenmez |
| Komut paleti (⌘K) | Çalışıyor | Ekran, mod, tema, dil, proje, çalışma eylemleri |
| Klavye kısayolları | Çalışıyor | Liste: Ayarlar > Kısayollar |
| Sabitlenen ve son projeler, proje arama | Çalışıyor | |
| macOS bildirimleri | Kısmi | `osascript` ile; Mac'te gerçek ortamda denenmedi |
| Erişilebilirlik | Kısmi | Klavye ile tam gezinme, görünür odak, ARIA rolleri, azaltılmış hareket desteği. Ekran okuyucuyla denenmedi |

## Çalıştırma
| Özellik | Durum | Not |
|---|---|---|
| Tek, Eco, Dengeli, Pro modları | Çalışıyor | |
| Konsey modu (ajanların tartışması) | Planlanan | |
| Gece modu (kuyruk, gözetimsiz) | Planlanan | |
| Yerel model danışman (Ollama vb.) | Planlanan | |
| Codex dışında lider ajan | Planlanan | Seçici görünür, yalnızca Codex etkin |
| Pro modda uygulama sonrası ikinci inceleme turu | Planlanan | |
| Görev türüne göre otomatik mod önerisi (öğrenen yönlendirme) | Planlanan | |
| Uygulamadan önce onay, Codex'e not | Çalışıyor | |
| Git kontrol noktası ve geri alma komutu | Çalışıyor | Geri alma otomatik değil; komut gösterilir |
| Önceden kaydedilmemiş değişiklikleri koruma | Çalışıyor | Silinmez, farka Codex'in işi olarak yazılmaz |
| Fark görünümü | Çalışıyor | Gizli dosyalar gizlenir, 400 KB sınırı |
| Odak dosyaları | Çalışıyor | macOS dosya seçicisi |
| Danışman açma/kapama, eksik CLI'ı atlama | Çalışıyor | |
| Token uyarı eşiği | Çalışıyor | Uyarır, durdurmaz |
| Sürükle-bırak dosya ekleme | Planlanan | |
| Uygulama içi terminal | Planlanan | |

## Bilgi ve ölçüm
| Özellik | Durum | Not |
|---|---|---|
| Partisyon (canlı ajan zaman çizelgesi) | Çalışıyor | |
| Etkinlik kaydı | Çalışıyor | Yalnızca gözlenebilir eylemler: komutlar, dosya değişiklikleri, aşamalar. Modelin iç düşünce metni gösterilmez |
| Çalışma başına token ve süre | Çalışıyor | "yerel ölçüm" etiketli |
| Geçmiş, arama, filtre, ayrıntı, Markdown dışa aktarma | Çalışıyor | |
| Analiz: moda/ajana göre, günlük, görev türleri | Çalışıyor | n= ve küçük örneklem uyarısıyla |
| Gemini kotası | Kısmi | `agy usage` çıktısı olduğu gibi gösterilir; ayrıştırılmaz |
| Codex ve Claude kotası | Planlanan | Resmî bir kota komutu bulunursa eklenecek; şimdilik "bilgi yok" |
| Maliyet hesabı | Kısmi | Yalnızca CLI'ın kendisi bildirirse (Claude `total_cost_usd`) "tahmini" etiketiyle |

## Hafıza
| Özellik | Durum | Not |
|---|---|---|
| Proje notları: ekleme, düzenleme, sabitleme, silme | Çalışıyor | |
| Plana ekleme (250 kelime sınırı) | Çalışıyor | Ayarlardan kapatılabilir |
| Çalışmadan otomatik not | Çalışıyor | Aynı görev güncellenir, en fazla 30 not |
| Gizli bilgi süzgeci | Çalışıyor | Anahtar ve token kalıpları, `.env`, `*.pem`, `id_rsa` vb. |
| Anlamsal arama veya özetleme | Planlanan | |
