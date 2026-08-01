# Lazer Share (web)

İki telefon arasında **hiçbir kurulum olmadan**, aynı Wi-Fi ağındayken
fotoğraf/video aktaran, tamamen tarayıcı tabanlı P2P uygulama. iOS Safari
dahil her modern tarayıcıda çalışır (Flutter/Xcode/Android Studio gerekmez).

## Canlı adres

**https://yasinbayraktaar.github.io/lazer-share/**

Her iki telefonda da sadece bu URL açılır — PC gerekmez, hangi yerde/ağda
olduğunuz önemli değil (tek şart: iki telefonun **aynı Wi-Fi ağında**
olması). `main` dalına yapılan her push, GitHub Pages tarafından otomatik
yeniden yayınlanır.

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
6. Kabul edilince dosyalar WebRTC üzerinden akar (1 MB'lık bloklar halinde
   okunup 64 KB'lık parçalar halinde gönderilir), alıcı tarafta bir galeri
   olarak birikir.
7. Aktarım bitince alıcı, her dosyayı sayfadan hiç ayrılmadan (lightbox
   içinde) önizleyebilir; kaydetmek için ayrı bir "Kaydet" dokunuşu gerekir
   (iOS Safari art arda otomatik indirmelere izin vermiyor).

## Yerel geliştirme / test

Üretimde canlı adres kullanılır; bu sadece kod üzerinde çalışırken hızlı
test etmek içindir. Statik dosyaları önbelleksiz servis eden küçük script:

```bash
python lazer_web/serve.py 8090
```

PC'nizin yerel Wi-Fi IP'sini bulun (PowerShell'de `Get-NetIPAddress`), örn.
`192.168.1.23`, sonra telefonda `http://192.168.1.23:8090` açın. Windows
Güvenlik Duvarı ilk seferde "Özel ağlar" için izin isteyebilir.

## Değişiklik yapıp yayınlama

```bash
cd lazer_web
git add -A
git commit -m "..."
git push
```

Push'tan ~1 dakika sonra canlı adres güncellenir.

## Bilinen sınırlar

- Sinyalleşme herkese açık, paylaşılan bir PeerJS broker'ı kullanıyor;
  oturum kodu çakışma ihtimali astronomik derecede düşük (36^6 kombinasyon)
  ama sıfır değil.
- Alıcı tarayıcı her dosyayı tamamen belleğe (Blob) alıp tutuyor; çok
  büyük videolarda (birkaç GB) tarayıcı belleği zorlanabilir.
- Kaydetme, tarayıcının "İndirilenler" / paylaşım akışına bağlıdır; iOS'ta
  Web Share API destekleniyorsa "Tümünü Paylaş/Kaydet" ile doğrudan
  Fotoğraflar'a kaydedilebilir, desteklenmiyorsa dosya bazlı "Kaydet"
  kullanılır.
- TURN sunucusu yok — çok kısıtlayıcı ağlarda (bazı kurumsal/misafir Wi-Fi)
  P2P bağlantı kurulamayabilir. Aynı ev/telefon hotspot Wi-Fi'sinde sorun
  beklenmez.
- Tek seferde tek alıcı bağlantısı desteklenir.
