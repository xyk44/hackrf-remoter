from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

import numpy as np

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

BAND_CATEGORIES = [
    (
        "Kamu & Telsiz",
        [
            ("Polis / Emniyet (VHF)", 148.0, 174.0, 25_000, "NFM", None),
            ("Polis / Kamu (UHF 406)", 406.0, 430.0, 25_000, "NFM", None),
            ("Polis / LMR (UHF 450)", 450.0, 470.0, 25_000, "NFM", None),
            ("TETRA Acil / Kamu (AB/TR)", 380.0, 400.0, 25_000, "NFM", None),
            ("Ambulans / İtfaiye (VHF)", 150.0, 174.0, 25_000, "NFM", None),
            ("Ambulans / İtfaiye (UHF)", 440.0, 470.0, 25_000, "NFM", None),
            ("PMR446 (El Telsizi)", 446.0, 446.2, 5_000, "NFM", 446.00625),
            ("FRS / GMRS (ABD)", 462.5, 467.8, 10_000, "NFM", None),
            ("CB Halk Bandı (27 MHz)", 26.96, 27.41, 5_000, "AM", 27.065),
            ("Amatör 2m (VHF)", 144.0, 146.0, 10_000, "NFM", 145.500),
            ("Amatör 70cm (UHF)", 430.0, 440.0, 25_000, "NFM", 433.500),
        ],
    ),
    (
        "Havacılık",
        [
            ("Kule / ATC Ses (Sivil)", 118.0, 137.0, 25_000, "AM", None),
            ("Acil Havacılık (Guard)", 121.0, 122.0, 10_000, "AM", 121.500),
            ("Askeri Havacılık (UHF)", 225.0, 400.0, 100_000, "AM", 243.000),
            ("ACARS Veri / Telemetri", 131.0, 132.0, 10_000, "AM", 131.550),
            ("ADS-B Radar (1090 MHz)", 1088.0, 1092.0, 50_000, "AM", 1090.000),
        ],
    ),
    (
        "Deniz & Uydu",
        [
            ("Marine VHF (Deniz / Ch 16)", 156.0, 162.0, 25_000, "NFM", 156.800),
            ("AIS Gemi Takip", 161.5, 162.5, 10_000, "NFM", 161.975),
            ("Demiryolu / Lojistik VHF", 160.0, 162.5, 10_000, "NFM", None),
            ("NOAA Hava Uyduları (APT)", 137.0, 138.0, 10_000, "WFM", 137.100),
            ("ISS / Amatör Uydu", 145.5, 146.1, 5_000, "NFM", 145.800),
        ],
    ),
    (
        "Yayın & ISM",
        [
            ("FM Radyo (87.5–108)", 87.5, 108.0, 100_000, "WFM", None),
            ("ISM 433 (Kumanda / IoT)", 430.0, 440.0, 50_000, "AM", 433.920),
            ("ISM 868 / LoRa (AB)", 863.0, 870.0, 50_000, "NFM", 868.100),
            ("ISM 915 / LoRa (ABD)", 902.0, 928.0, 100_000, "NFM", 915.000),
            ("GSM 900", 925.0, 960.0, 200_000, "NFM", None),
            ("Wi-Fi / ISM 2.4 GHz", 2400.0, 2483.5, 500_000, "WFM", None),
            ("Wi-Fi / Drone 5.8 GHz", 5725.0, 5875.0, 1_000_000, "WFM", None),
            ("Geniş Tarama (1–6 GHz)", 1.0, 6000.0, 2_000_000, "NFM", None),
        ],
    ),
]


@dataclass
class HackRFDevice:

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

    mode: str = "sim"
    serial: Optional[str] = None

    start_mhz: float = 87.5
    stop_mhz: float = 108.0
    bin_width_hz: int = 100_000

    center_mhz: float = 100.0
    sample_rate_mhz: float = 2.0
    fft_size: int = 2048
    fft_window: str = "hann"

    lna_gain: int = 24
    vga_gain: int = 24
    amp_enabled: bool = False

    def sanitized(self) -> "RFConfig":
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

    freqs_mhz: np.ndarray
    powers_db: np.ndarray
    timestamp: float
    source: str = "sim"


@dataclass
class PeakInfo:

    freq_mhz: float
    power_db: float
    label: str = ""


@dataclass
class BandStats:

    low_mhz: float
    high_mhz: float
    peak_mhz: float
    peak_db: float
    avg_db: float
    noise_db: float
    snr_db: float
    occupied_ratio: float


@dataclass
class Marker:

    freq_mhz: float
    label: str = ""
    color: str = "#ffd166"
    source: str = "script"


@dataclass
class RuntimeSnapshot:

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
