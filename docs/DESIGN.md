# Tasarım yaklaşımı

## Ne için tasarlandı
Trio, bir geliştiricinin üç yapay zekâ aboneliğini tek bir iş akışında yönettiği masaüstü aracıdır. Kullanıcı ekranın başında oturur, görevi yazar, planı okur, onaylar ve sonucu denetler. Arayüzün asıl işi şu soruları yanıtlamak:

- Şu an kim çalışıyor?
- Benden ne bekleniyor?
- Ne değişti?
- Bu iş neye mal oldu?

## Kimlik
- **Renk yalnızca ajanlara ait.** Arayüzün kendisi nötr mürekkep tonlarında. Codex camgöbeği, Claude bakır, Gemini çivit renginde; yerel model için arduvaz ayrıldı. Bir rengi gördüğünde hangi ajanın konuştuğunu bilirsin. Başarı, uyarı ve hata durum renkleri ayrı tutuldu ve ajan renkleriyle karışmaz.
- **İşaret:** üç düğümlü bir üçgen. Üst düğüm Codex, yani lider; alttaki iki düğüm danışmanlar. Simge, logo ve ajan rozetleri aynı geometriden çıkar.
- **Yazı tipi:** macOS'un kendi SF Pro ve SF Mono yazı tipleri. Uygulama Mac'e yabancı görünmesin ve yazı tipi indirmesin diye bu seçildi. Sayılar tablolarda hizalı (tabular) rakamlarla yazılır.

## Partisyon
Uygulamanın akılda kalan tek öğesi bu. Bir orkestra partisyonu gibi her ajan bir satır, her aşama (plan, danışma, onay, uygulama, rapor) bir bölüm. Paralel çalışan danışmanlar alt alta, aynı anda çalan iki enstrüman gibi görünür. Onay noktası bir durak işaretiyle (fermata) gösterilir: müzik orada sen işaret verene kadar bekler. Çalışırken bir oynatma çizgisi ilerler. Bu görünüm "üç ajan aynı anda ne yaptı" sorusunu tek bakışta yanıtlar.

Bunun dışındaki her şey bilerek sade tutuldu: kartlar ince çizgili, gölge yok denecek kadar az, hareket yalnızca bir eyleme yanıt olarak var (çekmece açılması, durum değişimi). Sistem "hareketi azalt" ayarı açıksa animasyonlar kapanır.

## Dürüst bilgi
Tasarımın bir parçası da neyin bilinip neyin bilinmediğini göstermek. Her sayının kaynağı etiketlidir:
- **yerel ölçüm:** CLI'ın bu Mac'te bildirdiği token ve süre.
- **sağlayıcı bildirdi:** sağlayıcının kendi kota çıktısı.
- **tahmini:** yalnızca CLI'ın kendisinin verdiği maliyet.
- **bilgi yok.**

Token sayısı abonelik kotası gibi gösterilmez. Planlanan özellikler arayüzde kesik çizgiyle ve "Planlanan" etiketiyle görünür; tıklanamaz.

## Düzen
```
┌─────────┬──────────────────────────────────┬──────────┐
│ trio    │ proje · dal · AGENTS.md    ⌘K    │ Ajanlar  │
│ + Yeni  ├──────────────────────────────────┤ Codex ●  │
│ Çalışma │ [görev yazma alanı, mod, Planla] │ Claude ● │
│ Geçmiş  │ Plan ─ Danışma ─ Onay ─ ...      │ Gemini ● │
│ Analiz  │ [partisyon]                       │ Yerel ┄  │
│ Hafıza  │ [plan] [danışmanlar] [etkinlik]   │          │
│ Ajanlar │ [onay kapısı — yapışkan]          │          │
│ Ayarlar │ [sonuç, fark, geri alma]          │          │
│ Projeler│                                   │          │
├─────────┴──────────────────────────────────┴──────────┤
│ proje · dal · ●●● · süre · token (yerel)   durum · sürüm│
└───────────────────────────────────────────────────────┘
```
- İçerik sola hizalı, okuma genişliği sınırlı. 2560 piksel ekranda içerik ortada kalır, satırlar uzamaz.
- 1180 pikselin altında ajan paneli gizlenir; ⌘⌥B ile geri açılır.
- Onay kapısı ekranın altına yapışır, yani plan uzun olsa da onay düğmesi görünür kalır.

## Metin
Düğmeler ne yaptıklarını söyler: "Planla", "Onayla ve uygula", "Reddet", "Durdur". Hata ve boş ekranlar ne olduğunu ve ne yapılacağını söyler; özür dilemez.
