from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from .models import BandStats, PeakInfo


def make_window(name: str, size: int) -> np.ndarray:
    if name == "blackman":
        return np.blackman(size).astype(np.float32)
    if name == "hamming":
        return np.hamming(size).astype(np.float32)
    if name == "rect":
        return np.ones(size, dtype=np.float32)
    return np.hanning(size).astype(np.float32)


def iq_bytes_to_psd_db(
    raw_bytes: bytes,
    fft_size: int,
    window: np.ndarray,
) -> Optional[np.ndarray]:
    needed = fft_size * 2
    if len(raw_bytes) < needed:
        return None
    samples = np.frombuffer(raw_bytes[:needed], dtype=np.int8).astype(np.float32) / 128.0
    iq = samples[0::2] + 1j * samples[1::2]
    iq = iq - np.mean(iq)
    win_power = float(np.sum(window ** 2))
    spectrum = np.fft.fftshift(np.fft.fft(iq * window, n=fft_size))
    mag_sq = (np.abs(spectrum) ** 2) / max(win_power * fft_size, 1e-12)
    return (10.0 * np.log10(np.maximum(mag_sq, 1e-12))).astype(np.float32)


def estimate_noise_floor(powers_db: np.ndarray) -> float:
    if powers_db.size == 0:
        return -120.0
    return float(np.percentile(powers_db, 30))


def find_peaks(
    freqs_mhz: np.ndarray,
    powers_db: np.ndarray,
    threshold_db: float = -65.0,
    max_peaks: int = 8,
    min_sep_mhz: float = 0.25,
) -> List[PeakInfo]:
    n = powers_db.size
    if n < 3 or freqs_mhz.size != n:
        return []

    mid = powers_db[1:-1]
    is_local_max = (mid >= powers_db[:-2]) & (mid > powers_db[2:]) & (mid >= threshold_db)
    indices = np.nonzero(is_local_max)[0] + 1
    if indices.size == 0:
        return []

    order = np.argsort(powers_db[indices])[::-1]
    selected: List[PeakInfo] = []
    for idx in indices[order]:
        f = float(freqs_mhz[idx])
        p = float(powers_db[idx])
        if all(abs(f - s.freq_mhz) >= min_sep_mhz for s in selected):
            selected.append(PeakInfo(freq_mhz=f, power_db=p))
            if len(selected) >= max_peaks:
                break
    return selected


def measure_band(
    freqs_mhz: np.ndarray,
    powers_db: np.ndarray,
    low_mhz: float,
    high_mhz: float,
    occ_margin_db: float = 6.0,
) -> Optional[BandStats]:
    if freqs_mhz.size == 0 or powers_db.size == 0:
        return None
    lo, hi = (low_mhz, high_mhz) if low_mhz <= high_mhz else (high_mhz, low_mhz)
    mask = (freqs_mhz >= lo) & (freqs_mhz <= hi)
    if not np.any(mask):
        return None

    band_f = freqs_mhz[mask]
    band_p = powers_db[mask]
    peak_idx = int(np.argmax(band_p))
    peak_mhz = float(band_f[peak_idx])
    peak_db = float(band_p[peak_idx])

    lin = np.power(10.0, band_p / 10.0)
    avg_db = float(10.0 * np.log10(max(float(np.mean(lin)), 1e-12)))

    noise_db = estimate_noise_floor(powers_db)
    snr_db = peak_db - noise_db
    occupied_ratio = float(np.mean(band_p >= (noise_db + occ_margin_db)))

    return BandStats(
        low_mhz=lo,
        high_mhz=hi,
        peak_mhz=peak_mhz,
        peak_db=peak_db,
        avg_db=avg_db,
        noise_db=noise_db,
        snr_db=snr_db,
        occupied_ratio=occupied_ratio,
    )


def smooth_trace(powers_db: np.ndarray, kernel_size: int) -> np.ndarray:
    k = int(kernel_size)
    if k <= 1 or powers_db.size < k:
        return powers_db
    if k % 2 == 0:
        k += 1
    kernel = np.ones(k, dtype=np.float32) / float(k)
    return np.convolve(powers_db, kernel, mode="same").astype(np.float32)


class TraceTracker:

    def __init__(self, ema_alpha: float = 0.2) -> None:
        self.ema_alpha = ema_alpha
        self.freqs_mhz: Optional[np.ndarray] = None
        self.live_db: Optional[np.ndarray] = None
        self.max_hold_db: Optional[np.ndarray] = None
        self.min_hold_db: Optional[np.ndarray] = None
        self.avg_db: Optional[np.ndarray] = None
        self.baseline_freqs_mhz: Optional[np.ndarray] = None
        self.baseline_db: Optional[np.ndarray] = None

    def set_baseline(self, freqs_mhz: np.ndarray, powers_db: np.ndarray) -> None:
        self.baseline_freqs_mhz = freqs_mhz.astype(np.float64, copy=True)
        self.baseline_db = powers_db.astype(np.float32, copy=True)

    def clear_baseline(self) -> None:
        self.baseline_freqs_mhz = None
        self.baseline_db = None

    def get_baseline_for(self, freqs_mhz: np.ndarray) -> Optional[np.ndarray]:
        if self.baseline_db is None or self.baseline_freqs_mhz is None or freqs_mhz.size == 0:
            return None
        if (
            self.baseline_freqs_mhz.shape == freqs_mhz.shape
            and np.allclose(self.baseline_freqs_mhz[[0, -1]], freqs_mhz[[0, -1]], atol=1e-3)
        ):
            return self.baseline_db
        return np.interp(freqs_mhz, self.baseline_freqs_mhz, self.baseline_db).astype(np.float32)

    def reset_holds(self) -> None:
        self.max_hold_db = None
        self.min_hold_db = None
        self.avg_db = None

    def clear(self) -> None:
        self.freqs_mhz = None
        self.live_db = None
        self.reset_holds()

    def update(self, freqs_mhz: np.ndarray, powers_db: np.ndarray) -> None:
        if (
            self.freqs_mhz is None
            or self.freqs_mhz.shape != freqs_mhz.shape
            or not np.allclose(self.freqs_mhz[[0, -1]], freqs_mhz[[0, -1]], atol=1e-3)
        ):
            self.freqs_mhz = freqs_mhz.astype(np.float64, copy=True)
            self.live_db = powers_db.astype(np.float32, copy=True)
            self.max_hold_db = powers_db.astype(np.float32, copy=True)
            self.min_hold_db = powers_db.astype(np.float32, copy=True)
            self.avg_db = powers_db.astype(np.float32, copy=True)
            return

        self.live_db = powers_db.astype(np.float32, copy=True)
        if self.max_hold_db is None or self.max_hold_db.shape != powers_db.shape:
            self.max_hold_db = powers_db.astype(np.float32, copy=True)
        else:
            np.maximum(self.max_hold_db, powers_db, out=self.max_hold_db)

        if self.min_hold_db is None or self.min_hold_db.shape != powers_db.shape:
            self.min_hold_db = powers_db.astype(np.float32, copy=True)
        else:
            np.minimum(self.min_hold_db, powers_db, out=self.min_hold_db)

        if self.avg_db is None or self.avg_db.shape != powers_db.shape:
            self.avg_db = powers_db.astype(np.float32, copy=True)
        else:
            a = float(np.clip(self.ema_alpha, 0.02, 1.0))
            self.avg_db = ((1.0 - a) * self.avg_db + a * powers_db).astype(np.float32)


def export_spectrum_csv(
    path: str | Path,
    freqs_mhz: np.ndarray,
    powers_db: np.ndarray,
    max_hold_db: Optional[np.ndarray] = None,
) -> Path:
    out = Path(path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        if max_hold_db is not None and max_hold_db.shape == powers_db.shape:
            writer.writerow(["freq_mhz", "power_db", "max_hold_db"])
            for f, p, m in zip(freqs_mhz, powers_db, max_hold_db):
                writer.writerow([f"{float(f):.6f}", f"{float(p):.3f}", f"{float(m):.3f}"])
        else:
            writer.writerow(["freq_mhz", "power_db"])
            for f, p in zip(freqs_mhz, powers_db):
                writer.writerow([f"{float(f):.6f}", f"{float(p):.3f}"])
    return out


def export_spectrum_json(
    path: str | Path,
    freqs_mhz: np.ndarray,
    powers_db: np.ndarray,
    metadata: Optional[Dict[str, object]] = None,
) -> Path:
    out = Path(path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "metadata": metadata or {},
        "freq_mhz": [round(float(x), 6) for x in freqs_mhz],
        "power_db": [round(float(x), 3) for x in powers_db],
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def resample_to_width(values: np.ndarray, width: int) -> np.ndarray:
    if values.size == width:
        return values.astype(np.float32, copy=False)
    if values.size > width:
        edges = np.linspace(0, values.size, width + 1, dtype=np.int64)
        out = np.empty(width, dtype=np.float32)
        for i in range(width):
            s, e = edges[i], edges[i + 1]
            out[i] = float(np.max(values[s:e])) if e > s else float(values[min(s, values.size - 1)])
        return out
    xp = np.linspace(0.0, 1.0, values.size)
    x = np.linspace(0.0, 1.0, width)
    return np.interp(x, xp, values).astype(np.float32)


def demodulate_iq_to_audio(
    raw_bytes: bytes,
    sample_rate_hz: float = 2_000_000.0,
    demod_mode: str = "NFM",
    audio_rate_hz: int = 48_000,
    offset_hz: float = 250_000.0,
    prev_sample: complex = 0j,
    phase_acc: float = 0.0,
) -> Tuple[bytes, complex, float]:
    n_iq = len(raw_bytes) // 2
    if n_iq < 64:
        return b"", prev_sample, phase_acc

    samples = np.frombuffer(raw_bytes[: n_iq * 2], dtype=np.int8).astype(np.float32) / 128.0
    iq = samples[0::2] + 1j * samples[1::2]

    if offset_hz != 0.0:
        t = np.arange(iq.size, dtype=np.float64)
        phases = phase_acc - 2.0 * np.pi * offset_hz * t / sample_rate_hz
        iq = iq * np.exp(1j * phases).astype(np.complex64)
        phase_acc = float((phase_acc - 2.0 * np.pi * offset_hz * iq.size / sample_rate_hz) % (2.0 * np.pi))

    mode = demod_mode.upper()
    if mode == "WFM":
        dec1 = max(1, int(round(sample_rate_hz / 250_000.0)))
        usable = (iq.size // dec1) * dec1
        if usable == 0:
            return b"", prev_sample, phase_acc
        ch = iq[:usable].reshape(-1, dec1).mean(axis=1)
        ch_rate = sample_rate_hz / dec1

        ext = np.concatenate(([prev_sample], ch))
        prev_sample = complex(ch[-1])
        audio = np.angle(ext[1:] * np.conj(ext[:-1])).astype(np.float32)
        audio = audio * 0.6
    elif mode == "AM":
        dec1 = max(1, int(round(sample_rate_hz / 48_000.0)))
        usable = (iq.size // dec1) * dec1
        if usable == 0:
            return b"", prev_sample, phase_acc
        ch = iq[:usable].reshape(-1, dec1).mean(axis=1)
        ch_rate = sample_rate_hz / dec1
        prev_sample = complex(ch[-1])

        env = np.abs(ch).astype(np.float32)
        env = env - float(np.mean(env))
        peak = max(float(np.max(np.abs(env))), 1e-4)
        audio = (env / peak) * 0.6
    else:
        dec1 = max(1, int(round(sample_rate_hz / 50_000.0)))
        usable = (iq.size // dec1) * dec1
        if usable == 0:
            return b"", prev_sample, phase_acc
        ch = iq[:usable].reshape(-1, dec1).mean(axis=1)
        ch_rate = sample_rate_hz / dec1

        ext = np.concatenate(([prev_sample], ch))
        prev_sample = complex(ch[-1])
        audio = np.angle(ext[1:] * np.conj(ext[:-1])).astype(np.float32)
        audio = audio - float(np.mean(audio))
        audio = audio * 1.4

    out_len = max(1, int(round(audio.size * audio_rate_hz / ch_rate)))
    if out_len != audio.size:
        xp = np.linspace(0.0, 1.0, audio.size)
        x = np.linspace(0.0, 1.0, out_len)
        audio = np.interp(x, xp, audio).astype(np.float32)

    pcm = np.clip(audio * 32767.0, -32767.0, 32767.0).astype(np.int16)
    return pcm.tobytes(), prev_sample, phase_acc
