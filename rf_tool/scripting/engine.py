"""Script motoru ve Python otomasyon API'si (`rf`)."""

from __future__ import annotations

import builtins
import io
import math
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from PySide6.QtCore import QObject, QThread, Signal

from backend.dsp import export_spectrum_csv, export_spectrum_json, find_peaks, measure_band
from backend.hackrf_driver import capture_iq_file, probe_hackrf_devices
from backend.models import RFConfig, RuntimeSnapshot, SpectrumFrame


class ScriptStopped(Exception):
    """Kullanıcı script çalışmasını durdurduğunda fırlatılır."""


class SharedRFState:
    """GUI thread ile script thread arasında thread-safe veri paylaşımı."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._new_frame_cv = threading.Condition(self._lock)
        self._frame: Optional[SpectrumFrame] = None
        self._frame_seq: int = 0
        self._snapshot = RuntimeSnapshot()

    def set_frame(self, frame: SpectrumFrame) -> None:
        with self._new_frame_cv:
            self._frame = frame
            self._frame_seq += 1
            self._new_frame_cv.notify_all()

    def get_frame(self) -> Tuple[int, Optional[SpectrumFrame]]:
        with self._lock:
            return self._frame_seq, self._frame

    def wait_for_frame(
        self,
        last_seq: int,
        timeout: float = 5.0,
        stop_event: Optional[threading.Event] = None,
    ) -> Optional[SpectrumFrame]:
        deadline = time.monotonic() + max(0.05, float(timeout))
        with self._new_frame_cv:
            while self._frame_seq <= last_seq:
                if stop_event is not None and stop_event.is_set():
                    return None
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._new_frame_cv.wait(timeout=min(remaining, 0.1))
            return self._frame

    def update_snapshot(self, snapshot: RuntimeSnapshot) -> None:
        with self._lock:
            self._snapshot = snapshot

    def get_snapshot(self) -> RuntimeSnapshot:
        with self._lock:
            return self._snapshot


class RFScriptAPI:
    """Kullanıcı scriptlerine `rf` adıyla sunulan otomasyon arayüzü."""

    def __init__(
        self,
        shared_state: SharedRFState,
        stop_event: threading.Event,
        emit_log: Callable[[str, str], None],
        emit_command: Callable[[str, dict], None],
    ) -> None:
        self._state = shared_state
        self._stop_event = stop_event
        self._emit_log = emit_log
        self._emit_command = emit_command

    # -- Durum & Yardımcılar --
    def should_stop(self) -> bool:
        """Kullanıcı Durdur butonuna bastıysa True döner."""
        return self._stop_event.is_set()

    def _check_stop(self) -> None:
        if self._stop_event.is_set():
            raise ScriptStopped("Script kullanıcı tarafından durduruldu.")

    def log(self, *args: Any) -> None:
        """Script konsoluna zaman damgalı mesaj yazar."""
        msg = " ".join(str(a) for a in args)
        self._emit_log("info", msg)

    def sleep(self, seconds: float) -> None:
        """Durdur butonuna duyarlı bekleme fonksiyonu."""
        end = time.monotonic() + max(0.0, float(seconds))
        while time.monotonic() < end:
            self._check_stop()
            time.sleep(min(0.05, max(0.0, end - time.monotonic())))

    def status(self) -> Dict[str, Any]:
        """Aktif RF durumu, mod, frekans aralığı ve kazançları dict olarak döner."""
        s = self._state.get_snapshot()
        return {
            "connected": s.connected,
            "running": s.running,
            "mode": s.mode,
            "serial": s.serial,
            "start_mhz": s.start_mhz,
            "stop_mhz": s.stop_mhz,
            "center_mhz": s.center_mhz,
            "sample_rate_mhz": s.sample_rate_mhz,
            "bin_width_hz": s.bin_width_hz,
            "lna_gain": s.lna_gain,
            "vga_gain": s.vga_gain,
            "amp_enabled": s.amp_enabled,
            "device_count": len(s.devices),
        }

    def devices(self) -> List[Dict[str, str]]:
        """`hackrf_info` ile bağlı HackRF cihazlarını listeler."""
        found, _raw, err = probe_hackrf_devices()
        if err:
            self._emit_log("warn", err)
        return [
            {
                "index": str(d.index),
                "serial": d.serial,
                "board_id": d.board_id,
                "firmware": d.firmware,
            }
            for d in found
        ]

    # -- Kontrol (GUI'ye sinyal gönderir) --
    def set_range(self, start_mhz: float, stop_mhz: float, bin_width_hz: Optional[int] = None) -> None:
        """Sweep frekans aralığını (MHz) günceller."""
        self._check_stop()
        payload: Dict[str, Any] = {"start_mhz": float(start_mhz), "stop_mhz": float(stop_mhz)}
        if bin_width_hz is not None:
            payload["bin_width_hz"] = int(bin_width_hz)
        self._emit_command("set_range", payload)

    def set_center(self, center_mhz: float, sample_rate_mhz: float = 2.0) -> None:
        """IQ FFT modu merkez frekans ve örnekleme hızını günceller."""
        self._check_stop()
        self._emit_command(
            "set_center",
            {"center_mhz": float(center_mhz), "sample_rate_mhz": float(sample_rate_mhz)},
        )

    def set_gain(
        self,
        lna: Optional[int] = None,
        vga: Optional[int] = None,
        amp: Optional[bool] = None,
    ) -> None:
        """LNA (0-40, adım 8), VGA (0-62, adım 2) ve AMP ayarlarını günceller."""
        self._check_stop()
        payload: Dict[str, Any] = {}
        if lna is not None:
            payload["lna_gain"] = int(lna)
        if vga is not None:
            payload["vga_gain"] = int(vga)
        if amp is not None:
            payload["amp_enabled"] = bool(amp)
        self._emit_command("set_gain", payload)

    def set_mode(self, mode: str) -> None:
        """Çalışma modunu değiştirir: 'sweep', 'iq' veya 'sim'."""
        self._check_stop()
        if mode not in ("sweep", "iq", "sim"):
            raise ValueError("mode 'sweep', 'iq' veya 'sim' olmalıdır.")
        self._emit_command("set_mode", {"mode": mode})

    def start(self) -> None:
        """Spektrum taramasını başlatır."""
        self._check_stop()
        self._emit_command("start", {})

    def stop(self) -> None:
        """Spektrum taramasını durdurur."""
        self._emit_command("stop", {})

    def add_marker(self, freq_mhz: float, label: str = "", color: str = "#ffd166") -> None:
        """Canlı spektrum grafiğine işaretçi (marker) ekler."""
        self._check_stop()
        self._emit_command(
            "add_marker",
            {"freq_mhz": float(freq_mhz), "label": str(label), "color": str(color)},
        )

    def clear_markers(self) -> None:
        """Script tarafından eklenen işaretçileri temizler."""
        self._emit_command("clear_markers", {})

    # -- Veri Okuma & Analiz --
    def get_spectrum(self) -> Tuple[Optional[np.ndarray], Optional[np.ndarray]]:
        """Son spektrum karesini `(freqs_mhz, powers_db)` numpy dizileri olarak döner."""
        self._check_stop()
        _seq, frame = self._state.get_frame()
        if frame is None:
            return None, None
        return frame.freqs_mhz.copy(), frame.powers_db.copy()

    def wait_sweep(self, timeout: float = 5.0) -> Tuple[np.ndarray, np.ndarray]:
        """Bir sonraki yeni spektrum karesini bekler ve `(freqs_mhz, powers_db)` döner."""
        self._check_stop()
        seq, _ = self._state.get_frame()
        frame = self._state.wait_for_frame(seq, timeout=timeout, stop_event=self._stop_event)
        self._check_stop()
        if frame is None:
            raise TimeoutError(f"{timeout:.1f} sn içinde yeni spektrum verisi alınamadı. Tarama başlatıldı mı?")
        return frame.freqs_mhz.copy(), frame.powers_db.copy()

    def find_peaks(
        self,
        threshold_db: float = -65.0,
        max_peaks: int = 10,
        min_sep_mhz: float = 0.25,
    ) -> List[Dict[str, float]]:
        """Güncel spektrumda eşik üstü tepeleri bulur."""
        freqs, powers = self.get_spectrum()
        if freqs is None or powers is None:
            return []
        peaks = find_peaks(freqs, powers, threshold_db, max_peaks, min_sep_mhz)
        return [{"freq_mhz": round(p.freq_mhz, 5), "power_db": round(p.power_db, 2)} for p in peaks]

    def measure_band(self, low_mhz: float, high_mhz: float, occ_margin_db: float = 6.0) -> Optional[Dict[str, float]]:
        """Belirtilen frekans bandındaki pik, ortalama güç, SNR ve doluluk oranını ölçer."""
        freqs, powers = self.get_spectrum()
        if freqs is None or powers is None:
            return None
        stats = measure_band(freqs, powers, low_mhz, high_mhz, occ_margin_db)
        if stats is None:
            return None
        return {
            "low_mhz": stats.low_mhz,
            "high_mhz": stats.high_mhz,
            "peak_mhz": round(stats.peak_mhz, 5),
            "peak_db": round(stats.peak_db, 2),
            "avg_db": round(stats.avg_db, 2),
            "noise_db": round(stats.noise_db, 2),
            "snr_db": round(stats.snr_db, 2),
            "occupied_ratio": round(stats.occupied_ratio, 4),
        }

    # -- Kayıt / Dışa Aktarım (yalnızca RX) --
    def save_csv(self, path: str) -> str:
        """Güncel spektrum verisini CSV dosyasına kaydeder."""
        freqs, powers = self.get_spectrum()
        if freqs is None or powers is None:
            raise RuntimeError("Kaydedilecek spektrum verisi yok.")
        out = export_spectrum_csv(path, freqs, powers)
        self._emit_log("sys", f"CSV kaydedildi: {out}")
        return str(out)

    def save_json(self, path: str) -> str:
        """Güncel spektrum verisini JSON dosyasına kaydeder."""
        freqs, powers = self.get_spectrum()
        if freqs is None or powers is None:
            raise RuntimeError("Kaydedilecek spektrum verisi yok.")
        snap = self._state.get_snapshot()
        out = export_spectrum_json(
            path,
            freqs,
            powers,
            metadata={"mode": snap.mode, "lna_gain": snap.lna_gain, "vga_gain": snap.vga_gain},
        )
        self._emit_log("sys", f"JSON kaydedildi: {out}")
        return str(out)

    def capture_iq(
        self,
        path: str,
        freq_mhz: float,
        sample_rate_mhz: float = 2.0,
        duration_s: float = 1.0,
        lna_gain: int = 24,
        vga_gain: int = 24,
        amp_enabled: bool = False,
    ) -> bool:
        """HackRF üzerinden ham int8 I/Q alım kaydı (RX) yapar."""
        self._check_stop()
        snap = self._state.get_snapshot()
        cfg = RFConfig(
            mode="iq",
            serial=snap.serial,
            center_mhz=freq_mhz,
            sample_rate_mhz=sample_rate_mhz,
            lna_gain=lna_gain,
            vga_gain=vga_gain,
            amp_enabled=amp_enabled,
        )
        self._emit_log("info", f"IQ kaydı başlıyor: {freq_mhz:.3f} MHz, {duration_s:.1f} sn -> {path}")
        ok, msg = capture_iq_file(cfg, path, duration_s=duration_s, stop_event=self._stop_event)
        self._emit_log("sys" if ok else "error", msg)
        return ok


class _ConsoleStream(io.TextIOBase):
    """print() çıktılarını gerçek zamanlı satır bazlı script konsoluna yönlendirir."""

    def __init__(self, level: str, emit_fn: Callable[[str, str], None]) -> None:
        super().__init__()
        self._level = level
        self._emit = emit_fn
        self._buf = ""

    def write(self, s: str) -> int:
        if not s:
            return 0
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._emit(self._level, line)
        return len(s)

    def flush(self) -> None:
        if self._buf:
            self._emit(self._level, self._buf)
            self._buf = ""


class ScriptWorker(QThread):
    """Kullanıcı Python scriptini arka plan iş parçacığında çalıştırır."""

    log_message = Signal(str, str)  # (level, message)
    rf_command = Signal(str, object)  # (command_name, payload_dict)
    run_finished = Signal(bool, str)  # (success, summary)

    def __init__(
        self,
        code: str,
        shared_state: SharedRFState,
        script_path: Optional[str] = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.code = code
        self.shared_state = shared_state
        self.script_path = script_path
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        stdout_stream = _ConsoleStream("stdout", self.log_message.emit)
        stderr_stream = _ConsoleStream("error", self.log_message.emit)

        def _safe_print(*args: Any, **kwargs: Any) -> None:
            sep = kwargs.get("sep", " ")
            end = kwargs.get("end", "\n")
            text = sep.join(str(a) for a in args) + end
            stdout_stream.write(text)

        api = RFScriptAPI(
            shared_state=self.shared_state,
            stop_event=self._stop_event,
            emit_log=self.log_message.emit,
            emit_command=lambda name, payload: self.rf_command.emit(name, payload),
        )

        # Çalışma dizini script dosyasının klasörü olsun
        base_dir = str(Path(self.script_path).parent) if self.script_path else str(Path.cwd())
        script_globals: Dict[str, Any] = {
            "__name__": "__main__",
            "__file__": self.script_path or "<editör>",
            "__builtins__": builtins,
            "print": _safe_print,
            "rf": api,
            "np": np,
            "math": math,
            "time": time,
            "SCRIPT_DIR": Path(base_dir),
        }

        filename = self.script_path or "<rf_script.py>"
        self.log_message.emit("sys", f"--- Script başlatıldı: {filename} ---")
        t0 = time.monotonic()
        try:
            compiled = compile(self.code, filename, "exec")
            exec(compiled, script_globals)
            stdout_stream.flush()
            stderr_stream.flush()
            dt = time.monotonic() - t0
            summary = f"Tamamlandı ({dt:.2f} sn)"
            self.log_message.emit("sys", f"--- {summary} ---")
            self.run_finished.emit(True, summary)
        except ScriptStopped:
            stdout_stream.flush()
            summary = "Kullanıcı tarafından durduruldu"
            self.log_message.emit("warn", f"--- {summary} ---")
            self.run_finished.emit(False, summary)
        except SyntaxError as exc:
            msg = f"Sözdizimi hatası (satır {exc.lineno}): {exc.msg}"
            self.log_message.emit("error", msg)
            if exc.text:
                self.log_message.emit("error", exc.text.rstrip())
            self.run_finished.emit(False, msg)
        except Exception as exc:
            stdout_stream.flush()
            tb = traceback.format_exc()
            for line in tb.strip().splitlines():
                stderr_stream.write(line + "\n")
            stderr_stream.flush()
            self.run_finished.emit(False, str(exc))


# Script editörü yan panelinde gösterilen hızlı API referansı
API_REFERENCE: List[Tuple[str, str]] = [
    ("rf.status()", "Bağlantı, mod, frekans ve kazanç bilgilerini döner"),
    ("rf.devices()", "hackrf_info ile bağlı cihazları listeler"),
    ("rf.set_range(88, 108, bin_width_hz=100000)", "Sweep frekans aralığını değiştirir"),
    ("rf.set_center(433.92, sample_rate_mhz=2.0)", "IQ FFT merkez frekansını ayarlar"),
    ("rf.set_gain(lna=24, vga=24, amp=False)", "LNA / VGA / AMP kazançlarını ayarlar"),
    ("rf.start() / rf.stop()", "Spektrum taramasını başlatır / durdurur"),
    ("rf.wait_sweep(timeout=5.0)", "Yeni tarama karesi bekler: (freqs, powers)"),
    ("rf.get_spectrum()", "Son kareyi döner: (freqs_mhz, powers_db)"),
    ("rf.find_peaks(threshold_db=-65, max_peaks=8)", "Eşik üstü tepe frekanslarını bulur"),
    ("rf.measure_band(88.0, 108.0)", "Bant pik, ortalama, SNR ve doluluk ölçer"),
    ("rf.add_marker(freq_mhz, 'Etiket')", "Grafiğe canlı işaretçi ekler"),
    ("rf.clear_markers()", "Script işaretçilerini temizler"),
    ("rf.save_csv('cikti.csv')", "Spektrum verisini CSV olarak kaydeder"),
    ("rf.save_json('cikti.json')", "Spektrum verisini JSON olarak kaydeder"),
    ("rf.capture_iq('kayit.iq', 433.92, duration_s=1.0)", "Ham int8 I/Q alım kaydı yapar"),
    ("rf.sleep(0.5)", "Durdur butonuna duyarlı bekleme"),
    ("rf.should_stop()", "Durdurma istendiyse True döner"),
]
