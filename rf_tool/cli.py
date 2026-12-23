"""Terminalden HackRF bağlantısı, tekil teşhis ve headless çalıştırma araçları."""

from __future__ import annotations

import argparse
import math
import sys
import threading
import time
from pathlib import Path
from typing import Optional

import numpy as np

from backend.dsp import export_spectrum_csv, find_peaks
from backend.hackrf_driver import (
    build_iq_command,
    build_sweep_command,
    check_hackrf_binaries,
    format_command,
    probe_hackrf_devices,
)
from backend.models import RFConfig


__version__ = "1.0.0"


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rf_tool",
        description="Windows & Linux HackRF Spektrum Analizörü ve Python Script Stüdyosu (v1.0.0)",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--check",
        "--info",
        action="store_true",
        dest="check",
        help="Terminalde hackrf_info ve araç kontrolü yapıp çıkar",
    )
    parser.add_argument(
        "--mode",
        choices=["sweep", "iq", "sim", "auto"],
        default="auto",
        help="Çalışma modu (varsayılan: auto - HackRF varsa sweep, yoksa sim)",
    )
    parser.add_argument("--serial", type=str, default=None, help="Kullanılacak HackRF seri numarası")
    parser.add_argument("--start", type=float, default=87.5, help="Sweep başlangıç frekansı (MHz)")
    parser.add_argument("--stop", type=float, default=108.0, help="Sweep bitiş frekansı (MHz)")
    parser.add_argument("--bin-width", type=int, default=100_000, help="hackrf_sweep bin genişliği (Hz)")
    parser.add_argument("--center", type=float, default=100.0, help="IQ FFT merkez frekansı (MHz)")
    parser.add_argument("--sample-rate", type=float, default=2.0, help="IQ örnekleme hızı (MSPS)")
    parser.add_argument(
        "--fft-size",
        type=int,
        choices=[512, 1024, 2048, 4096, 8192, 16384],
        default=2048,
        help="IQ FFT boyutu",
    )
    parser.add_argument(
        "--window",
        choices=["hann", "blackman", "hamming", "rect"],
        default="hann",
        help="IQ FFT pencere fonksiyonu",
    )
    parser.add_argument("--lna", type=int, default=24, help="LNA kazancı (0-40 dB, 8'in katı)")
    parser.add_argument("--vga", type=int, default=24, help="VGA kazancı (0-62 dB, 2'nin katı)")
    parser.add_argument("--amp", action="store_true", help="RF amplifikatörünü aç (+14 dB)")
    parser.add_argument("--autostart", action="store_true", help="GUI açılır açılmaz taramayı başlat")
    parser.add_argument("--script", type=str, default=None, help="Açılışta yüklenecek Python script yolu")
    parser.add_argument("--run-script", action="store_true", help="--script ile verilen dosyayı otomatik çalıştır")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="GUI açmadan terminalde çalış (simülasyon / sweep / script)",
    )
    parser.add_argument("--out-csv", type=str, default=None, help="Headless modda spektrum CSV çıktısı")
    parser.add_argument("--print-cmd", action="store_true", help="Oluşturulan hackrf terminal komutunu yazdır")
    return parser


def run_check() -> int:
    """Terminalde HackRF araçlarını ve bağlı cihazları raporlar."""
    print("=== RF Tool Sistem ve HackRF Kontrolü ===")
    bins = check_hackrf_binaries()
    for name, path in bins.items():
        status = f"OK ({path})" if path else "BULUNAMADI"
        print(f"  {name:<16}: {status}")

    print("\n=== Bağlı HackRF Cihazları (hackrf_info) ===")
    devices, raw, err = probe_hackrf_devices()
    if devices:
        for d in devices:
            print(f"  [{d.index}] {d.board_id} | Seri: {d.serial} | FW: {d.firmware}")
        return 0
    if raw:
        print(raw)
    if err:
        print(f"  [!] {err}")
    return 1


def resolve_config(args: argparse.Namespace) -> RFConfig:
    """Argümanlardan doğrulanmış RFConfig üretir; auto modunda donanımı yoklar."""
    mode = args.mode
    if mode == "auto":
        devices, _raw, _err = probe_hackrf_devices(timeout=3.0)
        mode = "sweep" if devices else "sim"
    cfg = RFConfig(
        mode=mode,
        serial=args.serial,
        start_mhz=args.start,
        stop_mhz=args.stop,
        bin_width_hz=args.bin_width,
        center_mhz=args.center,
        sample_rate_mhz=args.sample_rate,
        fft_size=args.fft_size,
        fft_window=args.window,
        lna_gain=args.lna,
        vga_gain=args.vga,
        amp_enabled=args.amp,
    ).sanitized()
    return cfg


def print_command(cfg: RFConfig) -> None:
    if cfg.mode == "sweep":
        print(format_command(build_sweep_command(cfg)))
    elif cfg.mode == "iq":
        print(format_command(build_iq_command(cfg, output_path="-")))
    else:
        print("# Simülasyon Modu")


def run_headless(cfg: RFConfig, script_path: Optional[Path], out_csv: Optional[str]) -> int:
    """Qt GUI olmadan terminalden tek bir ölçüm/simülasyon veya script çalıştırır."""
    from backend.hackrf_driver import AcquisitionWorker
    from backend.models import RuntimeSnapshot
    from scripting.engine import RFScriptAPI, SharedRFState
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    shared = SharedRFState()
    shared.update_snapshot(
        RuntimeSnapshot(
            connected=cfg.mode != "sim",
            running=True,
            mode=cfg.mode,
            serial=cfg.serial,
            start_mhz=cfg.start_mhz,
            stop_mhz=cfg.stop_mhz,
            center_mhz=cfg.center_mhz,
            sample_rate_mhz=cfg.sample_rate_mhz,
            bin_width_hz=cfg.bin_width_hz,
            lna_gain=cfg.lna_gain,
            vga_gain=cfg.vga_gain,
            amp_enabled=cfg.amp_enabled,
        )
    )

    got_frame = threading.Event()

    def on_frame(frame) -> None:
        shared.set_frame(frame)
        got_frame.set()

    worker = AcquisitionWorker(cfg)
    worker.frame_ready.connect(on_frame)
    worker.log_message.connect(lambda lvl, msg: print(f"[{lvl}] {msg}"))
    worker.start()

    print(f"[rf_tool] Headless mod aktif ({cfg.mode})...")
    deadline = time.monotonic() + 8.0
    while not got_frame.is_set() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.05)

    code = 0
    if not got_frame.is_set():
        print("[hata] Süre doldu, spektrum verisi alınamadı.", file=sys.stderr)
        code = 2
    elif script_path:
        stop_ev = threading.Event()
        api = RFScriptAPI(
            shared_state=shared,
            stop_event=stop_ev,
            emit_log=lambda lvl, msg: print(f"[{lvl}] {msg}"),
            emit_command=lambda name, payload: print(f"[cmd] {name}: {payload}"),
        )
        src = script_path.read_text(encoding="utf-8")
        ns = {
            "__name__": "__main__",
            "__file__": str(script_path),
            "rf": api,
            "np": np,
            "math": math,
            "time": time,
            "SCRIPT_DIR": script_path.parent,
        }
        exec(compile(src, str(script_path), "exec"), ns)
    else:
        _seq, frame = shared.get_frame()
        assert frame is not None
        peaks = find_peaks(frame.freqs_mhz, frame.powers_db, threshold_db=float(np.percentile(frame.powers_db, 30)) + 12.0)
        print(f"Aralık: {frame.freqs_mhz[0]:.2f} - {frame.freqs_mhz[-1]:.2f} MHz | Örnek: {frame.powers_db.size}")
        for i, p in enumerate(peaks[:8], start=1):
            print(f"  Pik {i}: {p.freq_mhz:.3f} MHz -> {p.power_db:.1f} dB")
        if out_csv:
            out = export_spectrum_csv(out_csv, frame.freqs_mhz, frame.powers_db)
            print(f"CSV kaydedildi: {out}")

    worker.stop()
    worker.wait(2500)
    return code
