# Lazer Share (web)

İki telefon arasında **hiçbir kurulum olmadan**, aynı Wi-Fi ağındayken
fotoğraf/video aktaran, tamamen tarayıcı tabanlı P2P uygulama. iOS Safari
dahil her modern tarayıcıda çalışır (Flutter/Xcode/Android Studio gerekmez).

## Nasıl çalışır

- Tek bir statik sayfa (`index.html` + `app.js` + `style.css`), hem gönderen
  hem alıcı rolünü URL'e göre üstlenir.
- Sinyalleşme (iki telefonun birbirini bulması) için herkese açık, ücretsiz
  [PeerJS bulut sunucusu](https://peerjs.com) kullanılır — bu adım için kısa
  süreliğine internet gerekir.
- Gerçek dosya aktarımı **WebRTC DataChannel** üzerinden doğrudan
  telefondan telefona akar (peer-to-peer). Aynı Wi-Fi ağındaysanız ICE
  genelde yerel bağlantıyı seçer, yani dosya baytları internete çıkmaz.
- Kurulum yok: her iki telefon da sadece bir tarayıcı sekmesinde bir URL açar.

## Akış

1. **Gönderen** telefon sayfayı açar (`?session` parametresi olmadan) →
   otomatik olarak rastgele bir oturum kodu (`lazershare-XXXXXX`) alır.
2. Galeriden fotoğraf/video seçer, "Devam Et"e basar.
3. Sayfa bir QR kod ve link gösterir (`...?session=lazershare-XXXXXX`).
4. **Alıcı** telefon kamerayla QR'ı okutup linki açar (aynı Wi-Fi'de olmaları
   yeterli, farklı işletim sistemi olabilir).
5. Alıcının tarayıcısında "X, Y dosya göndermek istiyor, kabul ediyor musun?"
   onayı çıkar.
6. Kabul edilince dosyalar parça parça (16 KB) WebRTC üzerinden akar, alıcı
   tarayıcısı her dosyayı indirir (Downloads / Dosyalar, tarayıcıya göre
   değişir).

## Yerel test (bu PC üzerinden)

Statik dosyaları herhangi bir basit sunucuyla servis edebilirsiniz:

```bash
python -m http.server 8090 --directory lazer_web
```

PC'nizin yerel Wi-Fi IP'sini bulun (Windows'ta `ipconfig` veya PowerShell'de
`Get-NetIPAddress`), örn. `192.168.1.23`. Sonra:

- **Gönderen telefon:** tarayıcıda `http://192.168.1.23:8090` açar.
- **Alıcı telefon:** gönderenin gösterdiği QR'ı okutur (aynı ağdaysa direkt
  çalışır).

Not: Windows Güvenlik Duvarı, gelen bağlantıları ilk seferde soracaktır —
"Özel ağlar" için izin verin, aksi halde telefonlar PC'ye ulaşamaz.

## Kalıcı / gerçek kullanım için barındırma

Yerel test için PC'nizin sürekli açık ve sunucuyu çalıştırıyor olması
gerekir. Gerçek kullanımda sayfayı ücretsiz bir statik barındırmaya
(GitHub Pages, Cloudflare Pages, Netlify vb.) tek seferlik deploy edip
URL'i favorilere eklemeniz daha pratik olur — sayfa PWA gibi davranır,
sinyalleşme dışında internet gerektirmez.

## Bilinen sınırlar

- Sinyalleşme herkese açık, paylaşılan bir PeerJS broker'ı kullanıyor;
  oturum kodu çakışma ihtimali astronomik derecede düşük (36^6 kombinasyon)
  ama sıfır değil.
- Alıcı tarayıcı her dosyayı tamamen belleğe (Blob) alıp indiriyor; çok
  büyük videolarda (birkaç GB) tarayıcı belleği zorlanabilir.
- İndirilen dosyaların telefon galerisine otomatik eklenmesi garanti değil;
  tarayıcı/OS'a göre Downloads/Dosyalar klasörüne düşebilir (özellikle iOS
  Safari'de "Dosyalara Kaydet" davranışı görülebilir).
- TURN sunucusu yok — çok kısıtlayıcı ağlarda (bazı kurumsal/misafir Wi-Fi)
  P2P bağlantı kurulamayabilir. Aynı ev/telefon hotspot Wi-Fi'sinde sorun
  beklenmez.
- Tek seferde tek alıcı bağlantısı desteklenir.

## Önceki Flutter denemesi

`../lazer_share/` klasöründeki Flutter projesi bu yaklaşımdan önce
denenmişti (native gönderen app + tarayıcı alıcı). iOS tarafında Xcode/Mac
gerektirdiği için (bu makine Windows) terk edildi; referans olarak
bırakıldı, aktif geliştirme burada (`lazer_web/`) devam ediyor.
