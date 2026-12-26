from __future__ import annotations

import subprocess
import threading
import time
from typing import Optional

import numpy as np
from PySide6.QtCore import QThread, Signal

from .dsp import demodulate_iq_to_audio, iq_bytes_to_psd_db, make_window
from .hackrf_driver import (
    _creation_flags,
    _subprocess_env,
    build_iq_command,
    find_hackrf_tool,
    format_command,
)
from .models import RFConfig, SpectrumFrame


class AudioDemodWorker(QThread):

    pcm_ready = Signal(bytes)
    frame_ready = Signal(object)
    log_message = Signal(str, str)
    finished_with_error = Signal(str)

    AUDIO_RATE = 48_000
    OFFSET_HZ = 250_000.0
    SAMPLE_RATE_MHZ = 2.0

    def __init__(
        self,
        config: RFConfig,
        freq_mhz: float,
        demod_mode: str = "NFM",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.config = config.sanitized()
        self.freq_mhz = float(freq_mhz)
        self.demod_mode = demod_mode.upper()
        self._stop_event = threading.Event()
        self._proc: Optional[subprocess.Popen] = None

    def set_demod_mode(self, mode: str) -> None:
        self.demod_mode = mode.upper()

    def stop(self) -> None:
        self._stop_event.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def run(self) -> None:
        if self.config.mode == "sim":
            self._run_sim_audio()
        else:
            self._run_hackrf_audio()

    def _run_sim_audio(self) -> None:
        self.log_message.emit(
            "info",
            f"Simülasyon ses dinleme başlatıldı: {self.freq_mhz:.3f} MHz ({self.demod_mode})",
        )
        rng = np.random.default_rng()
        chunk_samples = int(self.AUDIO_RATE * 0.05)
        t_idx = 0
        base_tone = 520.0 + (self.freq_mhz % 10.0) * 35.0
        spec_freqs = np.linspace(self.freq_mhz - 1.0, self.freq_mhz + 1.0, 512, dtype=np.float64)
        bw = 0.09 if self.demod_mode == "WFM" else 0.025
        chunk_idx = 0
        last_spec_ts = 0.0

        while not self._stop_event.is_set():
            t = (np.arange(chunk_samples, dtype=np.float64) + t_idx) / self.AUDIO_RATE
            t_idx += chunk_samples
            chunk_idx += 1

            mode = self.demod_mode
            if mode == "WFM":
                sig = 0.28 * np.sin(2.0 * np.pi * base_tone * t) + 0.14 * np.sin(2.0 * np.pi * (base_tone * 1.5) * t)
                noise = rng.normal(0.0, 0.04, size=chunk_samples)
            elif mode == "AM":
                envelope = 0.5 + 0.5 * np.sin(2.0 * np.pi * 2.0 * t)
                sig = 0.30 * envelope * np.sin(2.0 * np.pi * 780.0 * t)
                noise = rng.normal(0.0, 0.06, size=chunk_samples)
            else:
                sig = 0.32 * np.sin(2.0 * np.pi * base_tone * t)
                noise = rng.normal(0.0, 0.05, size=chunk_samples)

            pcm = np.clip((sig + noise) * 32767.0, -32767.0, 32767.0).astype(np.int16)
            self.pcm_ready.emit(pcm.tobytes())

            now_ts = time.monotonic()
            if now_ts - last_spec_ts >= 0.08:
                last_spec_ts = now_ts
                powers = -90.0 + rng.normal(0.0, 2.0, size=512).astype(np.float32)
                dist = (spec_freqs - self.freq_mhz) / bw
                amp = 38.0 + 4.0 * np.sin(chunk_idx * 0.25)
                powers += (amp * np.exp(-0.5 * dist * dist)).astype(np.float32)
                self.frame_ready.emit(
                    SpectrumFrame(
                        freqs_mhz=spec_freqs,
                        powers_db=powers,
                        timestamp=time.time(),
                        source="sim",
                    )
                )

            self._stop_event.wait(0.048)

    def _run_hackrf_audio(self) -> None:
        exe = find_hackrf_tool("hackrf_transfer")
        if not exe:
            msg = "`hackrf_transfer` bulunamadı. Ses dinleme için HackRF araçları gereklidir."
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        tuned_mhz = min(6000.0, max(1.0, self.freq_mhz + self.OFFSET_HZ / 1e6))
        actual_offset_hz = (tuned_mhz - self.freq_mhz) * 1e6

        iq_cfg = RFConfig(
            mode="iq",
            serial=self.config.serial,
            center_mhz=tuned_mhz,
            sample_rate_mhz=self.SAMPLE_RATE_MHZ,
            lna_gain=self.config.lna_gain,
            vga_gain=self.config.vga_gain,
            amp_enabled=self.config.amp_enabled,
        )
        cmd = build_iq_command(iq_cfg, output_path="-")
        self.log_message.emit("info", f"Ses dinleme ({self.demod_mode}): {format_command(cmd)}")
        cmd[0] = exe

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
                env=_subprocess_env(exe),
                creationflags=_creation_flags(),
            )
        except Exception as exc:
            msg = f"hackrf_transfer başlatılamadı: {exc}"
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        chunk_bytes = 200_000
        prev_sample = 0j
        phase_acc = 0.0
        fft_size = 2048
        window = make_window("hann", fft_size)
        half_sr_mhz = self.SAMPLE_RATE_MHZ / 2.0
        spec_freqs = np.linspace(
            tuned_mhz - half_sr_mhz,
            tuned_mhz + half_sr_mhz,
            fft_size,
            endpoint=False,
            dtype=np.float64,
        )
        chunk_idx = 0
        last_spec_ts = 0.0

        try:
            stdout = self._proc.stdout
            assert stdout is not None
            while not self._stop_event.is_set():
                buf = stdout.read(chunk_bytes)
                if not buf:
                    break
                chunk_idx += 1
                pcm, prev_sample, phase_acc = demodulate_iq_to_audio(
                    buf,
                    sample_rate_hz=self.SAMPLE_RATE_MHZ * 1e6,
                    demod_mode=self.demod_mode,
                    audio_rate_hz=self.AUDIO_RATE,
                    offset_hz=actual_offset_hz,
                    prev_sample=prev_sample,
                    phase_acc=phase_acc,
                )
                if pcm:
                    self.pcm_ready.emit(pcm)
                now_ts = time.monotonic()
                if now_ts - last_spec_ts >= 0.08:
                    last_spec_ts = now_ts
                    psd = iq_bytes_to_psd_db(buf, fft_size, window)
                    if psd is not None:
                        self.frame_ready.emit(
                            SpectrumFrame(
                                freqs_mhz=spec_freqs,
                                powers_db=psd,
                                timestamp=time.time(),
                                source="iq",
                            )
                        )
        finally:
            if self._proc is not None:
                if self._proc.poll() is None:
                    self._proc.terminate()
                    try:
                        self._proc.wait(timeout=1.5)
                    except subprocess.TimeoutExpired:
                        self._proc.kill()
                self._proc = None
