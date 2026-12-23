# RF Tool v1.0 — HackRF Spektrum Analizörü & Script Stüdyosu

Hem **Linux** hem **Windows** ortamında **HackRF** bağlantısı kurup **GUI üzerinden gerçek zamanlı spektrum + waterfall analizi** yapabileceğiniz ve entegre **Python script editörüyle** otomasyon çalıştırabileceğiniz masaüstü aracıdır.

> **Not:** Bu araç yalnızca **alım (RX)**, spektrum izleme, kayıt ve sinyal analizi amaçlıdır.

## Özellikler (v1.0.0)

- **Windows & Linux Çapraz Platform Desteği**:
  - `hackrf_info`, `hackrf_sweep` ve `hackrf_transfer -r` (RX) araçlarını doğrudan kullanır.
  - Windows'ta Radioconda (`C:\radioconda\Library\bin`) ve PothosSDR dizinlerini `PATH` gerektirmeden otomatik algılar; alt süreçlerde konsol penceresi açılmasını engeller (`CREATE_NO_WINDOW`).
  - Donanım bağlı değilse otomatik olarak **Simülasyon Modu** ile test edilebilir.
- **Birleşik `Spektrum & Script` Çalışma Sekmesi (`PySide6` + `pyqtgraph`)**:
  - **Spektrum & Şelale** ve **Script Editörü + Canlı Konsol** aynı sekmede yan yana açılır; üst çubuktan **Yan Yana**, **Üst / Alt**, **Sadece Spektrum**, **Sadece Script** ve **Paneli Gizle/Göster** seçilebilir.
  - Canlı, Max Hold, Min Hold, EMA Ortalama izleri, yumuşatma, **Oto dB** ölçekleme, renk haritaları (`Turbo`, `Inferno`, `Viridis`, `Plasma`, `Gri Tonlama`).
  - Crosshair imleç, sürüklenebilir **Bant Bölgesi (A-B)** SNR & doluluk ölçümü, otomatik pik tespiti, hızlı bant ön ayarları.
  - **Canlı ayar güncelleme:** Tarama çalışırken frekans, çözünürlük, FFT boyutu/penceresi, LNA/VGA/AMP veya mod değiştirildiğinde 350 ms debounce ile otomatik uygulanır.
  - CSV, JSON, PNG ekran görüntüsü ve GUI'yi dondurmayan arka plan ham int8 I/Q alım kaydı (`IQCaptureWorker`).
- **Entegre Script Editörü**:
  - Satır numaralı, Python renklendirmeli, otomatik girintili editör (`F5` / `Ctrl+Enter` çalıştır, `Ctrl+S` kaydet).
  - Açılır/kapanır `rf.*` API referans paneli (çift tıkla → editöre ekle).
  - Canlı konsol ve `scripts/` klasöründe 4 hazır örnek script.
- **Terminal & Teşhis Sekmesi**:
  - Çalıştırılan `hackrf_sweep` / `hackrf_transfer` komutunu platforma uygun formatta gösterir ve tek tıkla kopyalar.
  - Linux'ta `hackrf_info`, `lsusb`, `id`; Windows'ta `hackrf_info`, araç kontrolü ve USB PnP cihaz sorgusu sunar.

## Kurulum

### Windows
```powershell
# Python bağımlılıklarını kur (gerekirse)
install_windows.bat

# HackRF kontrolü
run_windows.bat --check

# GUI'yi canlı HackRF sweep ile başlat
run_windows.bat --mode sweep --start 87.5 --stop 108 --autostart
```

> Windows'ta HackRF araçları için [Radioconda](https://github.com/conda-forge/miniforge) veya PothosSDR önerilir (`C:\radioconda\Library\bin` otomatik bulunur).

### Linux
```bash
sudo apt update && sudo apt install -y hackrf libhackrf-dev python3-venv
sudo usermod -aG plugdev $USER

cd rf_tool
chmod +x install.sh run.sh
./install.sh

# HackRF kontrolü
./run.sh --check

# GUI'yi başlat (HackRF varsa canlı, yoksa simülasyon)
./run.sh
```

> Arch Linux: `sudo pacman -S hackrf python`  
> Fedora: `sudo dnf install hackrf hackrf-devel python3`

## Terminal Kullanım Örnekleri

```bash
# Sürüm ve cihaz kontrolü
python main.py --version
python main.py --check

# Canlı sweep (FM bandı)
python main.py --mode sweep --start 87.5 --stop 108 --bin-width 100000 --lna 24 --vga 24 --autostart

# Dar bant IQ FFT modu (özel FFT boyutu ve pencere)
python main.py --mode iq --center 100.0 --sample-rate 2 --fft-size 2048 --window blackman --autostart

# Açılışta script yükleyip çalıştırma
python main.py --mode sim --script scripts/ornek_pik_tarama.py --run-script --autostart

# GUI olmadan (headless) ölçüm + CSV
python main.py --headless --mode sweep --start 88 --stop 108 --bin-width 250000 --out-csv fm_canli.csv
```

## Klasör Yapısı

```text
rf_tool/
├── main.py                  # Ana giriş noktası
├── cli.py                   # CLI argümanları, --check, --version ve --headless
├── install.sh / run.sh      # Linux kurulum ve başlatıcı
├── install_windows.bat      # Windows bağımlılık kurulumu
├── run_windows.bat          # Windows başlatıcı
├── requirements.txt         # Python bağımlılıkları
├── backend/
│   ├── models.py            # HackRF, config, frame ve analiz modelleri
│   ├── dsp.py               # FFT, pik tespiti, bant ölçümü, CSV/JSON
│   └── hackrf_driver.py     # hackrf_info / sweep / transfer + IQCaptureWorker + simülasyon
├── scripting/
│   └── engine.py            # Thread-safe `rf` API ve ScriptWorker
├── gui/
│   ├── theme.py             # Koyu RF laboratuvar teması
│   ├── colormaps.py         # Waterfall renk haritaları
│   ├── code_editor.py       # Satır numaralı Python editörü
│   ├── spectrum_widget.py   # Spektrum + waterfall + Oto dB + işaretçiler
│   ├── script_widget.py     # Script editörü + API paneli + konsol
│   ├── terminal_widget.py   # Platforma duyarlı teşhis sekmesi
│   └── main_window.py       # Birleşik çalışma alanı ve canlı ayar yönetimi
└── scripts/
    ├── ornek_pik_tarama.py
    ├── ornek_bant_izleyici.py
    ├── ornek_ism433_kayit.py
    └── ornek_iq_yakalama.py
```
