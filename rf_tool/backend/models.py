"""Veri modelleri ve varsayılan yapılandırma sabitleri."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

# HackRF donanım sınırları
HACKRF_MIN_FREQ_MHZ = 1.0
HACKRF_MAX_FREQ_MHZ = 6000.0
HACKRF_LNA_MIN = 0
HACKRF_LNA_MAX = 40
HACKRF_LNA_STEP = 8
HACKRF_VGA_MIN = 0
HACKRF_VGA_MAX = 62
HACKRF_VGA_STEP = 2
HACKRF_MIN_BIN_WIDTH_HZ = 2445
HACKRF_MAX_BIN_WIDTH_HZ = 5_000_000

# Hızlı frekans bant ön ayarları: (etiket, başlangıç_mhz, bitiş_mhz, bin_width_hz)
BAND_PRESETS = [
    ("FM Radyo", 87.5, 108.0, 100_000),
    ("Airband", 118.0, 137.0, 100_000),
    ("VHF 144", 144.0, 148.0, 50_000),
    ("ISM 433", 430.0, 440.0, 50_000),
    ("ISM 868", 863.0, 870.0, 50_000),
    ("GSM 900", 925.0, 960.0, 200_000),
    ("ISM 2.4G", 2400.0, 2483.5, 500_000),
    ("Geniş 1-6G", 1.0, 6000.0, 2_000_000),
]


@dataclass
class HackRFDevice:
    """`hackrf_info` çıktısından ayrıştırılan tek bir HackRF cihazı."""

    index: int = 0
    serial: str = ""
    board_id: str = "Bilinmiyor"
    firmware: str = "Bilinmiyor"
    part_id: str = ""
    raw_info: str = ""

    @property
    def display_name(self) -> str:
        short_serial = self.serial[-8:] if len(self.serial) > 8 else (self.serial or "N/A")
        return f"#{self.index} {self.board_id} ({short_serial})"


@dataclass
class RFConfig:
    """Aktif tarama / alım yapılandırması."""

    mode: str = "sim"  # "sweep" | "iq" | "sim"
    serial: Optional[str] = None

    # Sweep parametreleri
    start_mhz: float = 87.5
    stop_mhz: float = 108.0
    bin_width_hz: int = 100_000

    # IQ (dar bant FFT) parametreleri
    center_mhz: float = 100.0
    sample_rate_mhz: float = 2.0
    fft_size: int = 2048
    fft_window: str = "hann"

    # Kazanç ayarları
    lna_gain: int = 24  # 0..40, 8 dB adım
    vga_gain: int = 24  # 0..62, 2 dB adım
    amp_enabled: bool = False

    def sanitized(self) -> "RFConfig":
        """HackRF sınırlarına göre doğrulanmış bir kopya döndürür."""
        start = max(HACKRF_MIN_FREQ_MHZ, min(HACKRF_MAX_FREQ_MHZ - 1.0, float(self.start_mhz)))
        stop = max(start + 0.5, min(HACKRF_MAX_FREQ_MHZ, float(self.stop_mhz)))
        bin_w = max(HACKRF_MIN_BIN_WIDTH_HZ, min(HACKRF_MAX_BIN_WIDTH_HZ, int(self.bin_width_hz)))

        center = max(HACKRF_MIN_FREQ_MHZ, min(HACKRF_MAX_FREQ_MHZ, float(self.center_mhz)))
        sr = max(2.0, min(20.0, float(self.sample_rate_mhz)))
        fft_size = int(self.fft_size)
        if fft_size not in (512, 1024, 2048, 4096, 8192, 16384):
            fft_size = 2048

        lna = int(round(max(HACKRF_LNA_MIN, min(HACKRF_LNA_MAX, self.lna_gain)) / HACKRF_LNA_STEP) * HACKRF_LNA_STEP)
        vga = int(round(max(HACKRF_VGA_MIN, min(HACKRF_VGA_MAX, self.vga_gain)) / HACKRF_VGA_STEP) * HACKRF_VGA_STEP)

        mode = self.mode if self.mode in ("sweep", "iq", "sim") else "sim"
        window = self.fft_window if self.fft_window in ("hann", "blackman", "hamming", "rect") else "hann"

        return RFConfig(
            mode=mode,
            serial=self.serial or None,
            start_mhz=start,
            stop_mhz=stop,
            bin_width_hz=bin_w,
            center_mhz=center,
            sample_rate_mhz=sr,
            fft_size=fft_size,
            fft_window=window,
            lna_gain=lna,
            vga_gain=vga,
            amp_enabled=bool(self.amp_enabled),
        )


@dataclass
class SpectrumFrame:
    """Tek bir spektrum tarama karesi."""

    freqs_mhz: np.ndarray
    powers_db: np.ndarray
    timestamp: float
    source: str = "sim"  # "sweep" | "iq" | "sim"


@dataclass
class PeakInfo:
    """Tespit edilen spektrum tepesi."""

    freq_mhz: float
    power_db: float
    label: str = ""


@dataclass
class BandStats:
    """Belirli bir frekans bandına ait ölçüm istatistikleri."""

    low_mhz: float
    high_mhz: float
    peak_mhz: float
    peak_db: float
    avg_db: float
    noise_db: float
    snr_db: float
    occupied_ratio: float  # 0.0 - 1.0


@dataclass
class Marker:
    """Grafik üzerinde kullanıcı veya script tarafından eklenen işaretçi."""

    freq_mhz: float
    label: str = ""
    color: str = "#ffd166"
    source: str = "script"


@dataclass
class RuntimeSnapshot:
    """Script motoruna sunulan thread-safe durum özeti."""

    connected: bool = False
    running: bool = False
    mode: str = "sim"
    serial: Optional[str] = None
    start_mhz: float = 87.5
    stop_mhz: float = 108.0
    center_mhz: float = 100.0
    sample_rate_mhz: float = 2.0
    bin_width_hz: int = 100_000
    lna_gain: int = 24
    vga_gain: int = 24
    amp_enabled: bool = False
    devices: List[HackRFDevice] = field(default_factory=list)
