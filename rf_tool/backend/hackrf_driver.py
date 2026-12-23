"""HackRF terminal araçları (hackrf_info, hackrf_sweep, hackrf_transfer) sarmalayıcısı ve simülasyon motoru."""

from __future__ import annotations

import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PySide6.QtCore import QThread, Signal

from .dsp import iq_bytes_to_psd_db, make_window
from .models import HackRFDevice, RFConfig, SpectrumFrame

_WINDOWS_EXTRA_PATHS = [
    Path(r"C:\radioconda\Library\bin"),
    Path.home() / "radioconda" / "Library" / "bin",
    Path(os.environ.get("LOCALAPPDATA", "")) / "radioconda" / "Library" / "bin",
    Path(r"C:\Program Files\PothosSDR\bin"),
    Path(r"C:\Program Files\HackRF"),
    Path(r"C:\hackrf"),
]


def find_hackrf_tool(name: str) -> Optional[str]:
    """`PATH` içinde ve Windows'ta yaygın Radioconda/PothosSDR dizinlerinde aracı arar."""
    found = shutil.which(name)
    if found:
        return found
    if sys.platform.startswith("win"):
        exe_name = name if name.lower().endswith(".exe") else f"{name}.exe"
        for directory in _WINDOWS_EXTRA_PATHS:
            candidate = directory / exe_name
            if candidate.exists():
                return str(candidate)
    return None


def _creation_flags() -> int:
    """Windows'ta GUI içinden alt süreç başlatırken siyah konsol penceresi açılmasını engeller."""
    if sys.platform.startswith("win"):
        return int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return 0


def _subprocess_env(exe_path: str) -> Dict[str, str]:
    """Windows'ta DLL'lerin (hackrf-0.dll, libusb) bulunması için araç dizinini PATH başına ekler."""
    env = os.environ.copy()
    exe_dir = str(Path(exe_path).parent)
    current_path = env.get("PATH", "")
    if exe_dir and exe_dir not in current_path.split(os.pathsep):
        env["PATH"] = f"{exe_dir}{os.pathsep}{current_path}" if current_path else exe_dir
    return env


def check_hackrf_binaries() -> Dict[str, Optional[str]]:
    """Sistemde kurulu HackRF komut satırı araçlarını kontrol eder."""
    return {
        "hackrf_info": find_hackrf_tool("hackrf_info"),
        "hackrf_sweep": find_hackrf_tool("hackrf_sweep"),
        "hackrf_transfer": find_hackrf_tool("hackrf_transfer"),
    }


def parse_hackrf_info(output: str) -> List[HackRFDevice]:
    """`hackrf_info` çıktısını HackRFDevice listesine ayrıştırır."""
    devices: List[HackRFDevice] = []
    if not output:
        return devices

    blocks = re.split(r"(?=Found HackRF)", output)
    idx = 0
    for block in blocks:
        if "Found HackRF" not in block:
            continue
        serial_m = re.search(r"Serial number:\s*([0-9a-fA-F]+)", block)
        board_m = re.search(r"Board ID Number:\s*(.+)", block)
        fw_m = re.search(r"Firmware Version:\s*(.+)", block)
        part_m = re.search(r"Part ID Number:\s*(.+)", block)
        devices.append(
            HackRFDevice(
                index=idx,
                serial=serial_m.group(1).strip() if serial_m else "",
                board_id=board_m.group(1).strip() if board_m else "HackRF",
                firmware=fw_m.group(1).strip() if fw_m else "Bilinmiyor",
                part_id=part_m.group(1).strip() if part_m else "",
                raw_info=block.strip(),
            )
        )
        idx += 1
    return devices


def probe_hackrf_devices(timeout: float = 5.0) -> Tuple[List[HackRFDevice], str, Optional[str]]:
    """Bağlı HackRF cihazlarını terminalde `hackrf_info` ile tarar.

    Returns:
        (devices, raw_output, error_message)
    """
    exe = find_hackrf_tool("hackrf_info")
    if not exe:
        return (
            [],
            "",
            "`hackrf_info` bulunamadı. Linux'ta kurmak için: sudo apt install hackrf libhackrf-dev",
        )
    try:
        proc = subprocess.run(
            [exe],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
            check=False,
            env=_subprocess_env(exe),
            creationflags=_creation_flags(),
        )
        combined = "\n".join(part for part in (proc.stdout.strip(), proc.stderr.strip()) if part)
        devices = parse_hackrf_info(combined)
        if not devices:
            hint = None
            lower = combined.lower()
            if "permission" in lower or "access" in lower:
                hint = (
                    "USB erişim izni hatası! udev kuralını kontrol edin veya kullanıcıyı "
                    "`plugdev` grubuna ekleyin."
                )
            elif "no hackrf boards found" in lower:
                hint = "Bağlı HackRF cihazı bulunamadı (USB kablosunu veya lsusb çıktısını kontrol edin)."
            elif proc.returncode != 0:
                hint = f"hackrf_info hata kodu {proc.returncode} ile çıktı."
            return [], combined, hint
        return devices, combined, None
    except subprocess.TimeoutExpired:
        return [], "", "hackrf_info zaman aşımına uğradı."
    except Exception as exc:
        return [], "", f"hackrf_info çalıştırılamadı: {exc}"


def build_sweep_command(cfg: RFConfig) -> List[str]:
    """`hackrf_sweep` komut dizisini üretir."""
    c = cfg.sanitized()
    start_int = int(math.floor(c.start_mhz))
    stop_int = int(math.ceil(c.stop_mhz))
    if stop_int <= start_int:
        stop_int = start_int + 1
    cmd = [
        "hackrf_sweep",
        "-f",
        f"{start_int}:{stop_int}",
        "-w",
        str(c.bin_width_hz),
        "-l",
        str(c.lna_gain),
        "-g",
        str(c.vga_gain),
    ]
    if c.amp_enabled:
        cmd.extend(["-a", "1"])
    if c.serial:
        cmd.extend(["-d", c.serial])
    return cmd


def build_iq_command(cfg: RFConfig, output_path: str = "-") -> List[str]:
    """`hackrf_transfer` alım (RX) komut dizisini üretir."""
    c = cfg.sanitized()
    freq_hz = int(round(c.center_mhz * 1e6))
    sr_hz = int(round(c.sample_rate_mhz * 1e6))
    cmd = [
        "hackrf_transfer",
        "-r",
        output_path,
        "-f",
        str(freq_hz),
        "-s",
        str(sr_hz),
        "-l",
        str(c.lna_gain),
        "-g",
        str(c.vga_gain),
    ]
    if c.amp_enabled:
        cmd.extend(["-a", "1"])
    if c.serial:
        cmd.extend(["-d", c.serial])
    return cmd


def format_command(cmd: List[str]) -> str:
    """Komut dizisini terminalde kopyalanabilir metne dönüştürür."""
    if sys.platform.startswith("win"):
        return subprocess.list2cmdline(cmd)
    return " ".join(shlex.quote(part) for part in cmd)


class IQCaptureWorker(QThread):
    """GUI'yi dondurmadan arka planda ham int8 I/Q alım kaydı yapar."""

    finished_capture = Signal(bool, str)

    def __init__(self, config: RFConfig, output_path: str | Path, duration_s: float = 2.0, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self.output_path = output_path
        self.duration_s = duration_s
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        ok, msg = capture_iq_file(
            self.config,
            self.output_path,
            duration_s=self.duration_s,
            stop_event=self._stop_event,
        )
        self.finished_capture.emit(ok, msg)


def capture_iq_file(
    cfg: RFConfig,
    output_path: str | Path,
    duration_s: float = 1.0,
    stop_event: Optional[threading.Event] = None,
) -> Tuple[bool, str]:
    """Belirtilen süre boyunca `hackrf_transfer -r` ile ham int8 I/Q dosyası kaydeder."""
    exe = find_hackrf_tool("hackrf_transfer")
    if not exe:
        return False, "`hackrf_transfer` bulunamadı. Linux'ta: sudo apt install hackrf"

    out = Path(output_path).expanduser()
    out.parent.mkdir(parents=True, exist_ok=True)
    c = cfg.sanitized()
    num_samples = int(max(1024, round(c.sample_rate_mhz * 1e6 * max(0.05, float(duration_s)))))
    cmd = build_iq_command(c, output_path=str(out))
    cmd[0] = exe
    cmd.extend(["-n", str(num_samples)])

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
            env=_subprocess_env(exe),
            creationflags=_creation_flags(),
        )
        t0 = time.monotonic()
        max_wait = max(5.0, float(duration_s) + 10.0)
        while proc.poll() is None:
            if stop_event is not None and stop_event.is_set():
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                return False, "IQ kaydı kullanıcı tarafından durduruldu."
            if time.monotonic() - t0 > max_wait:
                proc.terminate()
                return False, "IQ kaydı zaman aşımına uğradı."
            time.sleep(0.05)

        stderr = (proc.stderr.read() if proc.stderr else "").strip()
        if proc.returncode == 0 and out.exists():
            size_mb = out.stat().st_size / (1024 * 1024)
            return True, f"IQ kaydı tamamlandı: {out} ({size_mb:.2f} MB)"
        return False, f"hackrf_transfer hata verdi (kod {proc.returncode}): {stderr}"
    except Exception as exc:
        return False, f"IQ kaydı başlatılamadı: {exc}"


class AcquisitionWorker(QThread):
    """Arka planda HackRF Sweep, HackRF IQ FFT veya Simülasyon verisi üreten iş parçacığı."""

    frame_ready = Signal(object)  # SpectrumFrame
    log_message = Signal(str, str)  # (level, message)
    status_changed = Signal(str)
    command_changed = Signal(str)
    finished_with_error = Signal(str)

    def __init__(self, config: RFConfig, parent=None) -> None:
        super().__init__(parent)
        self.config = config.sanitized()
        self._stop_event = threading.Event()
        self._proc: Optional[subprocess.Popen] = None

    def stop(self) -> None:
        """Çalışan iş parçacığını ve varsa alt süreci güvenli şekilde sonlandırır."""
        self._stop_event.set()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass

    def run(self) -> None:
        if self.config.mode == "sweep":
            self._run_sweep()
        elif self.config.mode == "iq":
            self._run_iq()
        else:
            self._run_sim()

    # ------------------------------------------------------------------
    # HackRF Sweep Modu
    # ------------------------------------------------------------------
    def _run_sweep(self) -> None:
        exe = find_hackrf_tool("hackrf_sweep")
        if not exe:
            msg = "`hackrf_sweep` bulunamadı. Linux'ta kurmak için: sudo apt install hackrf"
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        cmd = build_sweep_command(self.config)
        self.command_changed.emit(format_command(cmd))
        cmd[0] = exe
        self.status_changed.emit("HackRF Sweep başlatılıyor...")
        self.log_message.emit("info", f"Çalıştırılıyor: {format_command(cmd)}")

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                bufsize=1,
                env=_subprocess_env(exe),
                creationflags=_creation_flags(),
            )
        except Exception as exc:
            msg = f"hackrf_sweep başlatılamadı: {exc}"
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        # stderr dinleyici thread
        def _drain_stderr(pipe) -> None:
            for line in iter(pipe.readline, ""):
                txt = line.strip()
                if txt:
                    level = "error" if ("error" in txt.lower() or "failed" in txt.lower()) else "sys"
                    self.log_message.emit(level, f"[hackrf_sweep] {txt}")

        stderr_thread = threading.Thread(target=_drain_stderr, args=(self._proc.stderr,), daemon=True)
        stderr_thread.start()

        start_hz = self.config.start_mhz * 1e6
        stop_hz = self.config.stop_mhz * 1e6
        bw_hz = float(self.config.bin_width_hz)
        num_bins = max(64, min(20000, int(round((stop_hz - start_hz) / bw_hz))))
        freqs_mhz = np.linspace(self.config.start_mhz, self.config.stop_mhz, num_bins, dtype=np.float64)
        grid = np.full(num_bins, -100.0, dtype=np.float32)
        filled = np.zeros(num_bins, dtype=bool)
        span_hz = max(stop_hz - start_hz, 1.0)

        last_hz_low: Optional[float] = None
        last_emit = 0.0
        sweep_seen = False

        self.status_changed.emit("HackRF Sweep aktif")
        try:
            assert self._proc.stdout is not None
            for raw in iter(self._proc.stdout.readline, ""):
                if self._stop_event.is_set():
                    break
                line = raw.strip()
                if not line:
                    continue
                parts = line.split(",")
                if len(parts) < 7:
                    continue
                try:
                    hz_low = float(parts[2])
                    hz_high = float(parts[3])
                    bin_w = float(parts[4])
                    db_vals = np.fromiter((float(x) for x in parts[6:]), dtype=np.float32)
                except ValueError:
                    continue
                if db_vals.size == 0 or bin_w <= 0:
                    continue

                # Yeni tarama başlangıcı algılama
                if last_hz_low is not None and hz_low < last_hz_low:
                    sweep_seen = True
                    now = time.monotonic()
                    if now - last_emit >= 0.04:
                        out_p = grid.copy()
                        if not np.all(filled):
                            valid_med = float(np.median(out_p[filled])) if np.any(filled) else -95.0
                            out_p[~filled] = valid_med
                        self.frame_ready.emit(
                            SpectrumFrame(
                                freqs_mhz=freqs_mhz,
                                powers_db=out_p,
                                timestamp=time.time(),
                                source="sweep",
                            )
                        )
                        last_emit = now
                last_hz_low = hz_low

                seg_freqs = hz_low + (np.arange(db_vals.size, dtype=np.float64) + 0.5) * bin_w
                # Eğer hz_high verildiyse aralık dışı örnekleri kırp
                mask = (seg_freqs >= start_hz) & (seg_freqs <= stop_hz) & (seg_freqs <= hz_high + bin_w)
                if not np.any(mask):
                    continue
                idx = np.clip(
                    np.round((seg_freqs[mask] - start_hz) / span_hz * (num_bins - 1)).astype(np.int64),
                    0,
                    num_bins - 1,
                )
                grid[idx] = db_vals[mask]
                filled[idx] = True

                # İlk tarama henüz sarmadıysa bile periyodik önizleme gönder
                if not sweep_seen and np.any(filled):
                    now = time.monotonic()
                    if now - last_emit >= 0.2:
                        out_p = grid.copy()
                        valid_med = float(np.median(out_p[filled]))
                        out_p[~filled] = valid_med
                        self.frame_ready.emit(
                            SpectrumFrame(
                                freqs_mhz=freqs_mhz,
                                powers_db=out_p,
                                timestamp=time.time(),
                                source="sweep",
                            )
                        )
                        last_emit = now
        finally:
            rc = self._cleanup_proc()

        if not self._stop_event.is_set() and rc not in (0, None):
            msg = f"hackrf_sweep beklenmedik şekilde sonlandı (çıkış kodu: {rc}). Terminal sekmesini kontrol edin."
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
        self.status_changed.emit("Durduruldu")

    # ------------------------------------------------------------------
    # HackRF IQ / Dar Bant FFT Modu
    # ------------------------------------------------------------------
    def _run_iq(self) -> None:
        exe = find_hackrf_tool("hackrf_transfer")
        if not exe:
            msg = "`hackrf_transfer` bulunamadı. Linux'ta kurmak için: sudo apt install hackrf"
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
            return

        cmd = build_iq_command(self.config, output_path="-")
        self.command_changed.emit(format_command(cmd))
        cmd[0] = exe
        self.status_changed.emit("HackRF IQ FFT başlatılıyor...")
        self.log_message.emit("info", f"Çalıştırılıyor: {format_command(cmd)}")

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

        def _drain_stderr(pipe) -> None:
            for line in iter(pipe.readline, b""):
                txt = line.decode("utf-8", errors="replace").strip()
                if txt:
                    level = "error" if ("error" in txt.lower() or "failed" in txt.lower()) else "sys"
                    self.log_message.emit(level, f"[hackrf_transfer] {txt}")

        threading.Thread(target=_drain_stderr, args=(self._proc.stderr,), daemon=True).start()

        fft_size = self.config.fft_size
        chunk_bytes = fft_size * 2
        window = make_window(self.config.fft_window, fft_size)
        half_bw = self.config.sample_rate_mhz / 2.0
        freqs_mhz = np.linspace(
            self.config.center_mhz - half_bw,
            self.config.center_mhz + half_bw,
            fft_size,
            dtype=np.float64,
        )

        self.status_changed.emit("HackRF IQ FFT aktif")
        last_emit = 0.0
        try:
            assert self._proc.stdout is not None
            while not self._stop_event.is_set():
                buf = bytearray()
                while len(buf) < chunk_bytes and not self._stop_event.is_set():
                    piece = self._proc.stdout.read(chunk_bytes - len(buf))
                    if not piece:
                        break
                    buf.extend(piece)
                if len(buf) < chunk_bytes:
                    break

                now = time.monotonic()
                if now - last_emit < 0.04:
                    continue
                psd = iq_bytes_to_psd_db(bytes(buf), fft_size, window)
                if psd is not None:
                    self.frame_ready.emit(
                        SpectrumFrame(
                            freqs_mhz=freqs_mhz,
                            powers_db=psd,
                            timestamp=time.time(),
                            source="iq",
                        )
                    )
                    last_emit = now
        finally:
            rc = self._cleanup_proc()

        if not self._stop_event.is_set() and rc not in (0, None):
            msg = f"hackrf_transfer beklenmedik şekilde sonlandı (çıkış kodu: {rc})."
            self.log_message.emit("error", msg)
            self.finished_with_error.emit(msg)
        self.status_changed.emit("Durduruldu")

    # ------------------------------------------------------------------
    # Simülasyon Modu (Donanım olmadan test için)
    # ------------------------------------------------------------------
    def _run_sim(self) -> None:
        self.command_changed.emit("# Simülasyon Modu (Gerçek HackRF bağlı değil)")
        self.status_changed.emit("Simülasyon aktif")
        self.log_message.emit(
            "info",
            f"Simülasyon başlatıldı: {self.config.start_mhz:.2f}–{self.config.stop_mhz:.2f} MHz",
        )
        rng = np.random.default_rng()

        if self.config.start_mhz < self.config.stop_mhz:
            f_start, f_stop = self.config.start_mhz, self.config.stop_mhz
        else:
            f_start, f_stop = 87.5, 108.0

        est_bins = int(round((f_stop - f_start) * 1e6 / max(self.config.bin_width_hz, 5000)))
        num_bins = max(512, min(2048, est_bins))
        freqs_mhz = np.linspace(f_start, f_stop, num_bins, dtype=np.float64)
        gain_offset = (self.config.lna_gain * 0.25) + (self.config.vga_gain * 0.15) + (10.0 if self.config.amp_enabled else 0.0)

        # Frekans aralığına göre gerçekçi sabit taşıyıcılar
        span = f_stop - f_start
        carriers = [
            (f_start + span * 0.14, 24.0, span * 0.008),
            (f_start + span * 0.28, 34.0, span * 0.011),
            (f_start + span * 0.44, 19.0, span * 0.006),
            (f_start + span * 0.61, 41.0, span * 0.013),
            (f_start + span * 0.77, 27.0, span * 0.009),
            (f_start + span * 0.89, 22.0, span * 0.007),
        ]

        t0 = time.monotonic()
        while not self._stop_event.is_set():
            elapsed = time.monotonic() - t0
            base_floor = -92.0 + gain_offset * 0.35
            powers = base_floor + rng.normal(0.0, 2.2, size=num_bins).astype(np.float32)

            # Hafif eğimli taban gürültü
            powers += (1.5 * np.sin(np.linspace(0, 3.0 * np.pi, num_bins))).astype(np.float32)

            for i, (cf, amp, bw) in enumerate(carriers):
                mod = 0.88 + 0.12 * math.sin(elapsed * (1.2 + i * 0.4) + i)
                drift = bw * 0.15 * math.sin(elapsed * 0.35 + i * 1.1)
                dist = (freqs_mhz - (cf + drift)) / max(bw, 1e-4)
                powers += (amp * mod * np.exp(-0.5 * dist * dist)).astype(np.float32)

            # Periyodik burst / hopping sinyali
            if (int(elapsed * 2.0) % 3) != 0:
                hop_pos = f_start + span * (0.2 + 0.6 * ((math.sin(elapsed * 0.8) + 1.0) * 0.5))
                dist = (freqs_mhz - hop_pos) / max(span * 0.006, 1e-4)
                powers += (32.0 * np.exp(-0.5 * dist * dist)).astype(np.float32)

            self.frame_ready.emit(
                SpectrumFrame(
                    freqs_mhz=freqs_mhz,
                    powers_db=powers,
                    timestamp=time.time(),
                    source="sim",
                )
            )
            self._stop_event.wait(0.06)

        self.status_changed.emit("Durduruldu")

    def _cleanup_proc(self) -> Optional[int]:
        proc = self._proc
        if proc is None:
            return None
        if proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=1.0)
                except Exception:
                    pass
        rc = proc.returncode
        self._proc = None
        return rc
