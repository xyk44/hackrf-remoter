<div align="center">

![HackRF-Remoter](rf_tool/assets/banner.png)

# HackRF-Remoter (RF Tool v1.0)

**Cross-Platform HackRF Spectrum Analyzer, Waterfall Viewer, Live Audio Demodulator, Foxhunting & Python Script Studio**

[🇬🇧 English](#english) | [🇹🇷 Türkçe](#türkçe)

> **Disclaimer:** This tool is strictly for **Receive-Only (RX)** spectrum monitoring, signal analysis, recording, and educational/authorized RF diagnostics.

</div>

---

<a name="english"></a>
## 🇬🇧 English

### Overview

**HackRF-Remoter** is a desktop RF workbench built with **PySide6** and **pyqtgraph** for **Linux** and **Windows**. It wraps `hackrf_info`, `hackrf_sweep`, and `hackrf_transfer` into a unified real-time interface—and automatically falls back to a built-in **Simulation Mode** when no HackRF hardware is attached.

### Key Features

- **Cross-Platform HackRF Integration (Linux & Windows)**
  - Supports **Wideband Sweep** (`1–6000 MHz`, `2445 Hz – 5 MHz` bin width), **Narrowband IQ FFT** (`2–20 MSPS`, `512–16384` FFT with `Hann`, `Blackman`, `Hamming`, `Rect` windows), and **Simulation Mode**.
  - Automatic Radioconda (`C:\radioconda\Library\bin`) and PothosSDR path detection on Windows without console popups (`CREATE_NO_WINDOW`).
  - Live parameter updates with 350 ms debounce while scanning.
- **Spectrum & Waterfall Analyzer**
  - Live, Max Hold, Min Hold, and EMA Average traces, smoothing, **Auto dB** scaling, and 5 colormaps (`Turbo`, `Inferno`, `Viridis`, `Plasma`, `Grayscale`).
  - **Baseline Subtraction (Δ dB):** Capture an ambient noise baseline and subtract it in real time to highlight newly appearing signals.
  - Crosshair cursor, draggable **Band Region (A-B)** for real-time SNR & channel occupancy (`occupied_ratio`), automatic peak detection, and quick band presets (`FM Radio`, `Airband`, `VHF 144`, `ISM 433`, `ISM 868`, `GSM 900`, `ISM 2.4G`, `Wide 1–6G`).
- **Active Frequencies Panel & Live Audio Demodulation**
  - Right-side **Active Frequencies** table listing detected signals (`MHz`, `Live dB`, `Max dB`, `Hits`) with **Band A-B only** filter, **Freeze**, and **Clear**.
  - One-click actions on any selected frequency: **Mark**, **Focus Band A-B**, **Focus IQ**, **Capture Raw I/Q**, or send to **Foxhunting**.
  - **Live Audio Listening (`NFM` / `WFM` / `AM`):** Demodulates the selected frequency in real time (with `+250 kHz` offset tuning to avoid HackRF's center DC spike) while displaying the zoomed spectrum and waterfall around the listened frequency.
- **🦊 Foxhunting (Signal Hunting) Module**
  - Large **RSSI (dB)**, **S-Meter (`S1–S9+`)**, **Peak Hold**, and **SNR** readout.
  - Real-time RSSI-over-time plot with configurable **Squelch** threshold.
  - **Acoustic Geiger Beep:** Synthesizes proximity audio beeps that speed up and rise in pitch as signal strength increases.
  - **Bearing & Measurement Log:** Record bearing angle (`0–359°`), notes, and RSSI values, and export to CSV.
- **Auto-Trigger Capture & Exports**
  - **Auto-Trigger (Squelch Capture):** Automatically saves a timestamped **CSV** or **2s Raw int8 I/Q** capture to `captures/` whenever a peak (global or inside Band A-B) exceeds the threshold.
  - Manual **CSV**, **JSON**, **PNG** screenshot, and non-blocking background **Raw int8 I/Q** recording.
- **Integrated Python Script Studio**
  - Syntax-highlighted Python editor (`F5` / `Ctrl+Enter` to run, `Ctrl+S` to save) with live console, collapsible `rf.*` API reference, and 4 example scripts in `scripts/`.
- **Terminal & Diagnostics Tab**
  - Displays and copies the exact `hackrf_sweep` / `hackrf_transfer` command and provides one-click `hackrf_info`, `lsusb`, `id` (Linux) / PnP USB query (Windows).

### Installation

#### Linux (Debian / Ubuntu / Kali / Arch / Fedora)
```bash
# 1. Install system HackRF tools and Python venv
sudo apt update && sudo apt install -y hackrf libhackrf-dev python3-venv
sudo usermod -aG plugdev $USER   # re-login if USB permission is needed

# Arch Linux: sudo pacman -S hackrf python
# Fedora:     sudo dnf install hackrf hackrf-devel python3

# 2. Setup virtual environment and dependencies
cd rf_tool
chmod +x install.sh run.sh
./install.sh

# 3. Check HackRF & launch GUI
./run.sh --check
./run.sh
```

#### Windows
```powershell
# 1. Install Python dependencies
install_windows.bat

# 2. Check HackRF (Radioconda / PothosSDR are auto-detected)
run_windows.bat --check

# 3. Launch GUI
run_windows.bat
```

### CLI & Headless Usage
```bash
python main.py --version
python main.py --check
python main.py --mode sweep --start 87.5 --stop 108 --bin-width 100000 --lna 24 --vga 24 --autostart
python main.py --mode iq --center 100.0 --sample-rate 2 --fft-size 2048 --window blackman --autostart
python main.py --mode sim --script scripts/ornek_pik_tarama.py --run-script --autostart
python main.py --headless --mode sweep --start 88 --stop 108 --out-csv fm_live.csv
```

---

<a name="türkçe"></a>
## 🇹🇷 Türkçe

### Genel Bakış

**HackRF-Remoter**, **Linux** ve **Windows** üzerinde **PySide6** ve **pyqtgraph** ile geliştirilmiş masaüstü RF analiz stüdyosudur. `hackrf_info`, `hackrf_sweep` ve `hackrf_transfer` araçlarını tek bir gerçek zamanlı arayüzde birleştirir; HackRF donanımı bağlı olmadığında otomatik olarak dahili **Simülasyon Modu** ile çalışır.

### Temel Özellikler

- **Çapraz Platform HackRF Desteği (Linux & Windows)**
  - **Geniş Bant Sweep** (`1–6000 MHz`, `2445 Hz – 5 MHz` çözünürlük), **Dar Bant IQ FFT** (`2–20 MSPS`, `512–16384` FFT, `Hann`, `Blackman`, `Hamming`, `Rect` pencereleri) ve **Simülasyon Modu**.
  - Windows'ta Radioconda (`C:\radioconda\Library\bin`) ve PothosSDR dizinlerini otomatik algılar, arka planda konsol penceresi açmaz (`CREATE_NO_WINDOW`).
  - Tarama çalışırken yapılan frekans, çözünürlük ve kazanç değişikliklerini 350 ms gecikmeyle (debounce) canlı uygular.
- **Spektrum & Şelale (Waterfall) Analizörü**
  - Canlı, Max Hold, Min Hold ve EMA Ortalama izleri, yumuşatma, **Oto dB** ölçekleme ve 5 renk haritası (`Turbo`, `Inferno`, `Viridis`, `Plasma`, `Gri Tonlama`).
  - **Referans Çıkarma (Δ dB):** Ortam gürültüsünü referans olarak dondurup canlı spektrumdan çıkararak yalnızca yeni ortaya çıkan sinyalleri vurgular.
  - Crosshair imleç, sürüklenebilir **Bant Bölgesi (A-B)** ile anlık SNR & doluluk oranı ölçümü, otomatik pik tespiti ve hızlı bant ön ayarları (`FM Radyo`, `Airband`, `VHF 144`, `ISM 433`, `ISM 868`, `GSM 900`, `ISM 2.4G`, `Geniş 1–6G`).
- **Aktif Frekanslar Paneli & Canlı Ses Dinleme**
  - Sağ panelde tespit edilen aktif sinyalleri (`MHz`, `Canlı dB`, `Max dB`, `Görülme`) listeler; **Sadece Bant A-B**, **Dondur** ve **Temizle** kontrolleri sunar.
  - Seçili frekans üzerinde tek tıkla: **İşaretle**, **Bant A-B Odakla**, **IQ Odakla**, **Ham I/Q Al** veya **Foxhunting** sekmesine gönder.
  - **Canlı Ses Demodülasyonu (`NFM` / `WFM` / `AM`):** Seçili frekansı (`+250 kHz` DC spike kaçırma kaydırmasıyla) canlı olarak sese çevirir ve dinlenen frekans etrafındaki spektrum + şelale görüntüsünü eşzamanlı gösterir.
- **🦊 Foxhunting (Sinyal Avı) Modülü**
  - Büyük **RSSI (dB)**, **S-Metre (`S1–S9+`)**, **Tepe Tutma (Peak Hold)** ve **SNR** göstergesi.
  - Ayarlanabilir **Squelch** çizgili canlı RSSI-zaman grafiği.
  - **Akustik Geiger Bip Sesi:** Sinyal güçlendikçe hızlanan ve tizleşen yakınlık bip sesi üretir.
  - **Kerteriz & Ölçüm Noktaları:** Açı (`0–359°`), not ve RSSI değerlerini tabloya kaydedip CSV olarak dışa aktarır.
- **Otomatik Tetiklemeli Kayıt & Dışa Aktarım**
  - **Otomatik Tetikleme:** Eşik değer geçildiğinde `captures/` klasörüne otomatik zaman damgalı **CSV** veya **2 sn Ham int8 I/Q** kaydı alır.
  - Manuel **CSV**, **JSON**, **PNG** ekran görüntüsü ve arayüzü dondurmayan **Ham int8 I/Q** kaydı.
- **Entegre Python Script Stüdyosu**
  - Python renklendirmeli editör (`F5` / `Ctrl+Enter` çalıştır, `Ctrl+S` kaydet), canlı konsol, `rf.*` API referans paneli ve `scripts/` altında 4 hazır örnek script.
- **Terminal & Teşhis Sekmesi**
  - Çalıştırılan `hackrf_sweep` / `hackrf_transfer` komutunu gösterir ve tek tıkla kopyalar; Linux'ta `hackrf_info`, `lsusb`, `id`, Windows'ta PnP USB cihaz sorgusu sunar.

### Kurulum

#### Linux (Debian / Ubuntu / Kali / Arch / Fedora)
```bash
# 1. HackRF sistem araçlarını ve Python venv paketini kurun
sudo apt update && sudo apt install -y hackrf libhackrf-dev python3-venv
sudo usermod -aG plugdev $USER   # USB izni gerekirse oturumu kapatıp açın

# Arch Linux: sudo pacman -S hackrf python
# Fedora:     sudo dnf install hackrf hackrf-devel python3

# 2. Sanal ortamı ve Python bağımlılıklarını kurun
cd rf_tool
chmod +x install.sh run.sh
./install.sh

# 3. HackRF kontrolü ve GUI başlatma
./run.sh --check
./run.sh
```

#### Windows
```powershell
# 1. Python bağımlılıklarını kurun
install_windows.bat

# 2. HackRF kontrolü (Radioconda / PothosSDR otomatik algılanır)
run_windows.bat --check

# 3. GUI'yi başlatın
run_windows.bat
```

### Terminal (CLI) ve Headless Kullanımı
```bash
python main.py --version
python main.py --check
python main.py --mode sweep --start 87.5 --stop 108 --bin-width 100000 --lna 24 --vga 24 --autostart
python main.py --mode iq --center 100.0 --sample-rate 2 --fft-size 2048 --window blackman --autostart
python main.py --mode sim --script scripts/ornek_pik_tarama.py --run-script --autostart
python main.py --headless --mode sweep --start 88 --stop 108 --out-csv fm_canli.csv
```
