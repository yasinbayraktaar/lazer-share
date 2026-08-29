# Pan-Tilt Görsel Hedef Takibi — ROS 2 + Gazebo Simülasyonu

Donanımsız, tamamen simülasyon ortamında çalışan 2 eksenli (pan-tilt) servo
kule projesi: Gazebo içindeki kamera görüntüsü ROS 2 topic'ine yayınlanır,
OpenCV **konsantrik nişan tahtasını** bulur, PID denetleyici piksel hatasını
servo açı komutuna çevirir, Gazebo'daki eklem motorları kuleyi hedefe döndürür.

![Takip önizlemesi](docs/onizleme.png)

## İçindekiler

- [Hedef](#hedef)
- [Sistem mimarisi](#sistem-mimarisi)
- [Kurulum](#kurulum)
- [Çalıştırma](#çalıştırma)
- [Nasıl izlerim?](#nasıl-izlerim)
- [Hedef nasıl bulunuyor?](#hedef-nasıl-bulunuyor)
- [ROS 2 arayüzü (topic'ler)](#ros-2-arayüzü-topicler)
- [Parametreler ve ayar](#parametreler-ve-ayar)
- [Testler](#testler)
- [Kontrol zinciri (teori)](#kontrol-zinciri-teori)
- [Sık karşılaşılan sorunlar](#sık-karşılaşılan-sorunlar)
- [Gerçek donanıma geçiş](#gerçek-donanıma-geçiş)

## Hedef

Klasik siyah-beyaz nişan tahtası, beyaz zemin levhası (26 cm) üzerine basılı:

| Halka | Çap | Yarıçap | Renk |
| --- | --- | --- | --- |
| Dış daire | 18 cm | 0.09 m | siyah |
| Orta halka | 12 cm | 0.06 m | beyaz |
| Merkez | 6 cm | 0.03 m | siyah |

Model: `models/bullseye_target/model.sdf` — üç eş eksenli ince silindir
(z-fighting olmasın diye 1.5 mm arayla dizili) + beyaz zemin levhası.

Hedef, kuleden `distance` (varsayılan 2.5 m) uzaklıktaki **düşey y-z
düzleminde** gezer; böylece levha her zaman kameraya diktir ve model hiç
dönmediği için hız komutunun gövde/dünya çerçevesi ayrımı ortadan kalkar.
Yörünge modları: `figure8` (varsayılan), `horizontal`, `vertical`, `circle`.
Ayrıca yavaş bir mesafe salınımı (`depth_amplitude`) hedefin görüntüdeki
boyutunu değiştirir — dedektörün ölçek bağımsızlığını da sınar.

Kamera 800×600 @30 Hz, 50° yatay görüş açısıdır: 18 cm'lik hedef 2.5 m'de
yaklaşık **62 piksel** çapında görünür (dedektör ~24 piksele kadar çalışır,
yani ~6.5 m'ye kadar).

## Sistem mimarisi

```
        ┌──────────────────────── Gazebo (gz sim) ────────────────────────┐
        │                                                                 │
        │  pan_tilt_camera modeli            bullseye_target modeli       │
        │  ├─ base_link                      └─ VelocityControl           │
        │  ├─ pan_joint  ← JointPositionController ← /pan_cmd             │
        │  ├─ tilt_joint ← JointPositionController ← /tilt_cmd            │
        │  └─ kamera sensörü → /camera/image                              │
        └───────┬─────────────────────────────────────────────▲───────────┘
                │ ros_gz_bridge                               │
                ▼                                             │
   /camera/image_raw ──► vision_node ──► /tracking/error ──► controller_node
   (sensor_msgs/Image)   OpenCV/YOLO      (Vector3Stamped)     PID
                              │                                   │
                              └──► /tracking/image_annotated       └──►
                                   (çizimli görüntü)          /pan_position_cmd
                                                              /tilt_position_cmd
```

Üç ROS 2 düğümü:

| Düğüm | Görevi |
| --- | --- |
| `vision_node` | Kamera görüntüsünde nişan tahtasını bulur, normalize piksel hatasını ve çizimli görüntüyü yayınlar. |
| `controller_node` | PID ile piksel hatasını açı hızına, entegrasyonla servo açı komutuna çevirir. Hedef kaybolursa bekler, sonra tarama moduna geçer. |
| `target_mover` | Nişan tahtasını Gazebo içinde gezdirir (hız komutu + poz geri beslemeli düzeltme). |

## Kurulum

### Seçenek A — Docker (önerilen, hiçbir şey kurmadan)

ROS 2 Jazzy + Gazebo Harmonic imajı otomatik hazırlanır:

```bash
# GUI'li (Linux + X11)
xhost +local:docker
docker compose -f ros2_ws/docker/docker-compose.yml up --build sim

# GUI'siz, sonucu mp4 olarak kaydeder → ros2_ws/docker/out/takip.mp4
docker compose -f ros2_ws/docker/docker-compose.yml run --rm headless

# Testler
docker compose -f ros2_ws/docker/docker-compose.yml run --rm test
```

### Seçenek B — Yerel kurulum (Ubuntu 24.04 + ROS 2 Jazzy)

```bash
sudo apt install ros-jazzy-ros-gz ros-jazzy-cv-bridge ros-jazzy-rqt-image-view \
                 python3-opencv python3-colcon-common-extensions

cd ros2_ws
colcon build --symlink-install
source install/setup.bash
```

> ROS 2 Humble + Gazebo Fortress kullanıyorsanız: paket adları `ros-humble-*`
> olur, SDF eklenti dosya adları `ignition-gazebo-*-system`, ortam değişkeni
> `IGN_GAZEBO_RESOURCE_PATH` (launch dosyası ikisini de ayarlar) ve mesaj
> tipleri `ignition.msgs.*` şeklindedir.

## Çalıştırma

```bash
ros2 launch pan_tilt_tracker sim.launch.py
```

Faydalı seçenekler:

```bash
# Hedef sadece yatayda gitsin / daire çizsin
ros2 launch pan_tilt_tracker sim.launch.py target_mode:=horizontal
ros2 launch pan_tilt_tracker sim.launch.py target_mode:=circle

# Ekransız çalıştır ve takip görüntüsünü videoya kaydet
ros2 launch pan_tilt_tracker sim.launch.py headless:=true record_path:=/tmp/takip.mp4

# Çizimli görüntü için ayrı bir pencere de aç
ros2 launch pan_tilt_tracker sim.launch.py image_view:=true

# Özel eğitilmiş YOLO ağırlığıyla tespit (aşağıya bakın)
ros2 launch pan_tilt_tracker sim.launch.py detector:=yolo
```

## Nasıl izlerim?

Dört ayrı yol var; hepsi aynı anda kullanılabilir:

1. **Gazebo penceresi** — 3B sahnede kulenin gerçekten döndüğünü görürsünüz.
   Pencerede iki `ImageDisplay` paneli hazır gelir: biri ham kamera
   (`camera/image`), diğeri OpenCV çizimli takip görüntüsü
   (`tracking/annotated`, ROS'tan Gazebo'ya geri köprülenir).
2. **rqt_image_view** — `image_view:=true` ile açılır, ya da elle:
   `ros2 run rqt_image_view rqt_image_view /tracking/image_annotated`
3. **Video kaydı** — `record_path:=/tmp/takip.mp4`. Sunucuda/GUI'siz ortamda
   (WSL, uzak makine, CI) simülasyonu sonradan izlemek için.
4. **Gazebo'suz hızlı önizleme** — hiçbir şey kurmadan, sadece
   `numpy` + `opencv-python` ile aynı tespit/PID kodunu sentetik bir kamera
   üzerinde çalıştırır:

   ```bash
   cd ros2_ws/src/pan_tilt_tracker
   python3 tools/preview.py --out /tmp/onizleme.mp4 --seconds 25
   ```

   Yukarıdaki ekran görüntüsü bu araçla üretildi. Kazanç ayarlarını ve işaret
   eşlemesini saniyeler içinde denemek için pratiktir.

Ayrıca sayısal takip: `ros2 topic echo /tracking/error`,
`ros2 topic echo /joint_states`, `ros2 topic hz /camera/image_raw`.

## Hedef nasıl bulunuyor?

Nişan tahtası siyah-beyaz olduğu için renk eşikleme işe yaramaz. `BullseyeDetector`
(`pan_tilt_tracker/detector.py`) **iç içe kontur zinciri** arar:

1. Görüntü griye çevrilir ve üç ayrı ikili görüntü denenir (Otsu, sabit eşik,
   adaptif eşik) — farklı ışık koşullarına karşı dayanıklılık için.
2. `findContours(..., RETR_TREE)` hiyerarşisinde şu zincir aranır:
   `A` (dış siyah dairenin sınırı) → `B` (A'nın deliği = beyaz halka) →
   `C` (B'nin çocuğu = merkezdeki siyah disk).
3. Zincir doğrulanır: merkezler üst üste binmeli, yarıçap oranları **3 : 2 : 1**
   olmalı (18/12/6 cm), dış kontur yeterince dairesel olmalı.
4. **Fotometrik kontrol**: gri değerler doğrudan örneklenir — dış halka koyu,
   orta halka açık olmalı. Eşikleme artefaktlarının ürettiği sahte zincirler
   bu adımda elenir (testlerde düz siyah daire ve gürültü reddediliyor).
5. Hedef uzaktayken merkez disk birkaç piksele düşer ve `C` bulunamayabilir;
   bu durumda `A + B` ikilisi daha düşük skorla kabul edilir.

Çıktı: piksel merkezi + görüntü merkezine göre normalize hata (`[-1, 1]`) + skor.

Alternatif dedektörler: `detector:=color` (HSV renk eşikleme, tek renkli
hedefler için) ve `detector:=yolo`. YOLO'nun hazır COCO ağırlıklarında nişan
tahtası sınıfı yoktur; bu mod kendi eğittiğiniz ağırlık içindir
(`yolo_model` parametresine `.pt` yolunu verin). Ultralytics kurulu değilse
düğüm otomatik olarak `bullseye` moduna döner.

## ROS 2 arayüzü (topic'ler)

| Topic | Tip | Yön | Açıklama |
| --- | --- | --- | --- |
| `/camera/image_raw` | `sensor_msgs/Image` | Gazebo → ROS | Kule kamerası, 800×600 @30 Hz, 50° |
| `/camera/camera_info` | `sensor_msgs/CameraInfo` | Gazebo → ROS | Kamera içsel parametreleri |
| `/tracking/error` | `geometry_msgs/Vector3Stamped` | vision → controller | `x`,`y`: normalize piksel hatası [-1,1]; `z`: 1 = hedef var |
| `/tracking/image_annotated` | `sensor_msgs/Image` | vision → izleme | Nişangâh + tespit çemberi + telemetri |
| `/tracking/state` | `std_msgs/String` | controller | `TAKIP` / `BEKLE` / `TARAMA` |
| `/pan_position_cmd` | `std_msgs/Float64` | controller → Gazebo | Pan eklemi hedef açısı [rad] |
| `/tilt_position_cmd` | `std_msgs/Float64` | controller → Gazebo | Tilt eklemi hedef açısı [rad] |
| `/joint_states` | `sensor_msgs/JointState` | Gazebo → ROS | Gerçek eklem açıları |
| `/target/cmd_vel` | `geometry_msgs/Twist` | target_mover → Gazebo | Hedef hız komutu |
| `/model_poses` | `tf2_msgs/TFMessage` | Gazebo → ROS | Model pozları (hedefin kapalı döngü düzeltmesi) |

Köprü tanımları: `ros2_ws/src/pan_tilt_tracker/config/bridge.yaml`.

## Parametreler ve ayar

Tüm parametreler `config/tracker.yaml` içinde. Simülasyon çalışırken canlı
değiştirebilirsiniz:

```bash
ros2 param set /controller_node pan_kp 3.0
ros2 param set /controller_node search_enabled false
ros2 param set /target_mover omega 0.6
```

| Parametre | Varsayılan | Anlamı |
| --- | --- | --- |
| `pan_kp` / `pan_ki` / `pan_kd` | 2.5 / 2.0 / 0.12 | Pan PID kazançları (normalize hata → rad/s) |
| `tilt_kp` / `tilt_ki` / `tilt_kd` | 2.0 / 1.6 / 0.10 | Tilt PID kazançları |
| `max_rate` | 2.0 rad/s | Servo açı hızı tavanı |
| `deadband` | 0.02 | Ölü bant — merkeze yakınken titremeyi keser |
| `lost_timeout` / `search_delay` | 0.4 s / 2.0 s | Hedef kaybında BEKLE ve TARAMA'ya geçiş süreleri |
| `min_area` | 60 px² | Bundan küçük konturlar gürültü sayılır |
| `ratio_tolerance` | 0.25 | 3:2:1 yarıçap oranı sapma toleransı |
| `min_contrast` | 35 | Siyah/beyaz halka arası en az gri fark |
| `detector` | `bullseye` | `bullseye` / `color` / `yolo` |
| `mode` (target_mover) | `figure8` | `figure8` / `horizontal` / `vertical` / `circle` |
| `distance` / `lateral_amplitude` | 2.5 m / 1.0 m | Hedefin uzaklığı ve yatay genliği |

Kazançlar rastgele seçilmedi: 30 Hz kamera gecikmesi + birinci mertebe servo
dinamiği modellenerek tarandı. Sadece P ile hareketli hedefte kalıcı bir takip
gecikmesi kalıyor (hata ≈ hedefin açısal hızı / kp); I terimi bunu kapatıyor.
Aynı taramayı `tools/preview.py --pan-kp ... --pan-ki ...` ile tekrarlayabilirsiniz.

## Testler

ROS ya da Gazebo gerektirmeyen çekirdek testleri:

```bash
cd ros2_ws/src/pan_tilt_tracker
python3 -m pytest test -v
```

25 test; kapsam:

- PID: ölü bant, çıkış sınırı, anti-windup, birinci mertebe sistemde yakınsama.
- Nişan tahtası dedektörü: 12–60 piksel yarıçap aralığında tespit, koyu arka
  plan, eksik halka (uzak hedef), ve **negatifler** — düz siyah daire, boş
  sahne, rastgele gürültü reddedilmeli.
- Projeksiyon ve işaret eşlemesi (`+tilt` aşağı baktırır vb.).
- **Uçtan uca kapalı döngü**: sentetik delik-iğnesi kamerayla
  render → tespit → PID → servo açısı zincirinin tamamı; statik hedefte açılar
  gerçek hedef yönüne 0.05 rad içinde oturmalı, hareketli hedefte ortalama
  hata 0.07'nin altında kalmalı.

## Kontrol zinciri (teori)

1. **Görüntüden hata**: hedefin piksel merkezi görüntü merkezine göre
   normalize edilir → `err_x`, `err_y` ∈ [-1, 1]. `err_x = 1`, hedefin
   kadrajın tam sağ kenarında olması demektir (yatay görüş açısının yarısı, 25°).
2. **Hatadan açı hızına (PID)**: `hız = Kp·e + Ki·∫e + Kd·ė`, çıkış `max_rate`
   ile sınırlı, integral anti-windup'lı.
3. **Hızdan açı komutuna**: `açı += işaret · hız · dt`, eklem limitlerine kırpılır.
   İşaret eşlemesi (`kinematics.py`): hedef sağdaysa (`err_x > 0`) pan açısı
   **azalır** (sağa döner), hedef aşağıdaysa (`err_y > 0`) tilt açısı **artar**.
4. **Açıdan harekete**: Gazebo'nun `JointPositionController` eklentisi kendi iç
   PID'iyle eklem torkunu üretir — yani gerçek bir servo gibi, komuta anında
   değil dinamiğiyle ulaşır.
5. **Hedef kaybı**: `lost_timeout` boyunca tespit gelmezse kule son yöne bakarak
   bekler; `search_delay` sonrası sinüzoidal tarama yaparak hedefi yeniden arar.

## Sık karşılaşılan sorunlar

| Belirti | Sebep / çözüm |
| --- | --- |
| Kamera görüntüsü boş, `/camera/image_raw` yayın yapmıyor | Dünya dosyasında `Sensors` sistemi ve render motoru şart; GUI'siz çalıştırırken `headless:=true` (yani `--headless-rendering`) kullanın. |
| Gazebo açılıyor ama modeller görünmüyor | `GZ_SIM_RESOURCE_PATH` ayarlanmamış. Launch dosyası bunu otomatik yapar; `gz sim` doğrudan çağrılıyorsa elle `export` edin. |
| Hedef hiç bulunamıyor | Görüntüdeki hedef çapı ~24 pikselin altına düşmüş olabilir: `distance` azaltın veya kameranın `horizontal_fov` değerini daraltın. `min_contrast` ve `dark_threshold` da ışığa göre ayarlanabilir. |
| `/joint_states` boş | `bridge.yaml` içindeki gz topic yolu dünya adını içerir (`pan_tilt_world`). Dünya adını değiştirdiyseniz orayı da güncelleyin. |
| Kule titriyor | `deadband` değerini artırın veya `pan_kp`/`pan_ki` değerini düşürün. |
| Hedefi geriden takip ediyor | `pan_ki`/`tilt_ki` artırın ya da `max_rate` tavanını yükseltin. |
| Kule ters yöne dönüyor | `pan_sign` / `tilt_sign` parametreleri (-1 / +1) ters çevrilmiş olabilir. |
| Docker'da Gazebo penceresi açılmıyor | `xhost +local:docker` çalıştırın; GPU yoksa `LIBGL_ALWAYS_SOFTWARE=1` ile deneyin. |

## Gerçek donanıma geçiş

Simülasyon ile gerçek kule arasındaki tek fark `vision_node`'un girdisi ve
`controller_node`'un çıktısıdır:

- Kamerayı `usb_cam` / `v4l2_camera` ile yayınlayın, `image_topic` parametresini
  o topic'e çevirin. Dedektör gerçek bir basılı nişan tahtasında da aynı
  şekilde çalışır (kontur oranı + fotometrik kontrol).
- `/pan_position_cmd` ve `/tilt_position_cmd` topic'lerini dinleyen küçük bir
  sürücü düğümü yazın (örn. seri port üzerinden Arduino'ya açı gönderen).
  Gazebo tarafında değişiklik gerekmez; aynı PID ve aynı işaret eşlemesi geçerlidir.
- Gerçek servolar genelde daha yavaştır: `max_rate` düşürülmeli, `pan_kd`
  artırılmalıdır.

## Dizin yapısı

```
ros2_ws/
├── docker/                     Dockerfile + compose (GUI, headless, test)
└── src/pan_tilt_tracker/
    ├── config/bridge.yaml      ROS ↔ Gazebo köprü tanımları
    ├── config/tracker.yaml     Tüm düğüm parametreleri
    ├── launch/sim.launch.py    Tek komutla tüm sistem
    ├── models/pan_tilt_camera  Servo kule + kamera SDF modeli
    ├── models/bullseye_target  18/12/6 cm nişan tahtası SDF modeli
    ├── worlds/                 pan_tilt_world.sdf (ışık, zemin, GUI panelleri)
    ├── pan_tilt_tracker/
    │   ├── detector.py         Nişan tahtası / HSV / YOLO tespiti (ROS'suz)
    │   ├── pid.py              Anti-windup'lı PID (ROS'suz)
    │   ├── kinematics.py       Kamera projeksiyonu, işaret eşlemesi (ROS'suz)
    │   ├── vision_node.py      Kamera → hata + çizimli görüntü
    │   ├── controller_node.py  Hata → servo açı komutu
    │   └── target_mover.py     Hedefi gezdirir
    ├── test/test_core.py       Gazebo'suz çekirdek + kapalı döngü testleri
    └── tools/preview.py        Gazebo'suz görsel önizleme (mp4 üretir)
```

## Lisans

MIT
