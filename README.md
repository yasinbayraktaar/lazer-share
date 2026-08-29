# Pan-Tilt Görsel Hedef Takibi — ROS 2 + Gazebo Simülasyonu

Donanımsız, tamamen simülasyon ortamında çalışan 2 eksenli (pan-tilt) servo
kule projesi: Gazebo içindeki kamera görüntüsü ROS 2 topic'ine yayınlanır,
OpenCV (veya YOLO) hedefi bulur, PID denetleyici piksel hatasını servo açı
komutuna çevirir, Gazebo'daki eklem motorları kuleyi hedefe döndürür.

![Takip önizlemesi](docs/onizleme.png)

## İçindekiler

- [Sistem mimarisi](#sistem-mimarisi)
- [Kurulum](#kurulum)
- [Çalıştırma](#çalıştırma)
- [Nasıl izlerim?](#nasıl-izlerim)
- [ROS 2 arayüzü (topic'ler)](#ros-2-arayüzü-topicler)
- [Parametreler ve ayar](#parametreler-ve-ayar)
- [Testler](#testler)
- [Nasıl çalışıyor (teori)](#nasıl-çalışıyor-teori)
- [Sık karşılaşılan sorunlar](#sık-karşılaşılan-sorunlar)
- [Gerçek donanıma geçiş](#gerçek-donanıma-geçiş)

## Sistem mimarisi

```
        ┌──────────────────────── Gazebo (gz sim) ────────────────────────┐
        │                                                                 │
        │  pan_tilt_camera modeli            target_ball modeli           │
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
| `vision_node` | Kamera görüntüsünde hedefi bulur (HSV renk eşikleme veya YOLO), normalize piksel hatasını ve çizimli görüntüyü yayınlar. |
| `controller_node` | PID ile piksel hatasını açı hızına, entegrasyonla servo açı komutuna çevirir. Hedef kaybolursa bekler, sonra tarama moduna geçer. |
| `target_mover` | Hedef küreyi Gazebo içinde yay veya daire çizerek gezdirir (hız komutu + poz geri beslemeli düzeltme). |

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
# YOLO ile tespit (pip install ultralytics gerekir; yoksa renk moduna döner)
ros2 launch pan_tilt_tracker sim.launch.py detector:=yolo

# Hedef tam tur atsın (kule ara ara hedefi kaybedip tarama moduna geçer)
ros2 launch pan_tilt_tracker sim.launch.py target_mode:=circle

# Ekransız çalıştır ve takip görüntüsünü videoya kaydet
ros2 launch pan_tilt_tracker sim.launch.py headless:=true record_path:=/tmp/takip.mp4

# Çizimli görüntü için ayrı bir pencere de aç
ros2 launch pan_tilt_tracker sim.launch.py image_view:=true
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

## ROS 2 arayüzü (topic'ler)

| Topic | Tip | Yön | Açıklama |
| --- | --- | --- | --- |
| `/camera/image_raw` | `sensor_msgs/Image` | Gazebo → ROS | Kule kamerası, 640×480 @30 Hz |
| `/camera/camera_info` | `sensor_msgs/CameraInfo` | Gazebo → ROS | Kamera içsel parametreleri |
| `/tracking/error` | `geometry_msgs/Vector3Stamped` | vision → controller | `x`,`y`: normalize piksel hatası [-1,1]; `z`: 1 = hedef var |
| `/tracking/image_annotated` | `sensor_msgs/Image` | vision → izleme | Nişangâh + tespit çemberi + telemetri |
| `/tracking/state` | `std_msgs/String` | controller | `TAKIP` / `BEKLE` / `TARAMA` |
| `/pan_position_cmd` | `std_msgs/Float64` | controller → Gazebo | Pan eklemi hedef açısı [rad] |
| `/tilt_position_cmd` | `std_msgs/Float64` | controller → Gazebo | Tilt eklemi hedef açısı [rad] |
| `/joint_states` | `sensor_msgs/JointState` | Gazebo → ROS | Gerçek eklem açıları |
| `/target/cmd_vel` | `geometry_msgs/Twist` | target_mover → Gazebo | Hedef küre hız komutu |
| `/model_poses` | `tf2_msgs/TFMessage` | Gazebo → ROS | Model pozları (hedefin kapalı döngü düzeltmesi) |

Köprü tanımları: `ros2_ws/src/pan_tilt_tracker/config/bridge.yaml`.

## Parametreler ve ayar

Tüm parametreler `config/tracker.yaml` içinde. Simülasyon çalışırken canlı
değiştirebilirsiniz:

```bash
ros2 param set /controller_node pan_kp 3.0
ros2 param set /controller_node search_enabled false
ros2 param set /vision_node min_area 100.0
```

Öne çıkanlar:

| Parametre | Varsayılan | Anlamı |
| --- | --- | --- |
| `pan_kp` / `pan_ki` / `pan_kd` | 2.5 / 2.0 / 0.12 | Pan PID kazançları (normalize hata → rad/s) |
| `tilt_kp` / `tilt_ki` / `tilt_kd` | 2.0 / 1.6 / 0.10 | Tilt PID kazançları |
| `max_rate` | 2.0 rad/s | Servo açı hızı tavanı |
| `deadband` | 0.02 | Ölü bant — merkeze yakınken titremeyi keser |
| `lost_timeout` / `search_delay` | 0.4 s / 2.0 s | Hedef kaybında BEKLE ve TARAMA'ya geçiş süreleri |
| `hsv_lower1..upper2` | kırmızı | Renk eşiği (kırmızı HSV'de 0'da sarıldığı için iki aralık) |
| `detector` | `color` | `color` (HSV) veya `yolo` (ultralytics) |
| `mode` (target_mover) | `arc` | Hedef yörüngesi: `arc` (ileri-geri yay) veya `circle` |

Kazançlar rastgele seçilmedi: 30 Hz kamera gecikmesi + birinci mertebe servo
dinamiği modellenerek tarandı. Sadece P ile hareketli hedefte kalıcı bir takip
gecikmesi kalıyor (hata ≈ hedefin açısal hızı / kp); I terimi bunu kapatıyor.
Aynı taramayı `tools/preview.py --pan-kp ... --pan-ki ...` ile tekrarlayabilirsiniz.

## Testler

ROS ya da Gazebo gerektirmeyen çekirdek testleri (PID, dedektör, projeksiyon ve
uçtan uca kapalı döngü simülasyonu):

```bash
cd ros2_ws/src/pan_tilt_tracker
python3 -m pytest test -v
```

Son iki test, sentetik delik-iğnesi kamera modeliyle **render → OpenCV tespiti →
PID → servo açısı** zincirinin tamamını çalıştırır; işaret eşlemesi ters
çevrilirse ya da kazançlar bozulursa test kırmızıya döner.

## Nasıl çalışıyor (teori)

1. **Görüntüden hata**: hedefin piksel merkezi görüntü merkezine göre
   normalize edilir → `err_x`, `err_y` ∈ [-1, 1]. `err_x = 1`, hedefin
   kadrajın tam sağ kenarında olması demektir (yatay görüş açısının yarısı, 30°).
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
| `/joint_states` boş | `bridge.yaml` içindeki gz topic yolu dünya adını içerir (`pan_tilt_world`). Dünya adını değiştirdiyseniz orayı da güncelleyin. |
| Kule titriyor | `deadband` değerini artırın veya `pan_kp`/`pan_ki` değerini düşürün. |
| Hedefi geriden takip ediyor | `pan_ki`/`tilt_ki` artırın ya da `max_rate` tavanını yükseltin. |
| Kule ters yöne dönüyor | `pan_sign` / `tilt_sign` parametreleri (-1 / +1) ters çevrilmiş olabilir. |
| Docker'da Gazebo penceresi açılmıyor | `xhost +local:docker` çalıştırın; GPU yoksa `LIBGL_ALWAYS_SOFTWARE=1` ile deneyin. |

## Gerçek donanıma geçiş

Simülasyon ile gerçek kule arasındaki tek fark `vision_node`'un girdisi ve
`controller_node`'un çıktısıdır:

- Kamerayı `usb_cam` / `v4l2_camera` ile yayınlayın, `image_topic` parametresini
  o topic'e çevirin.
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
    ├── models/                 pan_tilt_camera + target_ball SDF modelleri
    ├── worlds/                 pan_tilt_world.sdf (ışık, zemin, GUI panelleri)
    ├── pan_tilt_tracker/
    │   ├── detector.py         HSV / YOLO tespiti + çizim (ROS'suz)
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
