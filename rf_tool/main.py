#!/usr/bin/env python3
"""RF Tool giriş noktası (Linux/Windows uyumlu)."""

from __future__ import annotations

import signal
import sys
from pathlib import Path

# Paket kökünü Python yoluna ekle
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cli import build_arg_parser, print_command, resolve_config, run_check, run_headless


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.check:
        return run_check()

    cfg = resolve_config(args)

    if args.print_cmd:
        print_command(cfg)
        return 0

    script_path = Path(args.script).expanduser().resolve() if args.script else None
    if script_path is not None and not script_path.exists():
        print(f"[hata] Script dosyası bulunamadı: {script_path}", file=sys.stderr)
        return 1

    if args.headless:
        return run_headless(cfg, script_path=script_path, out_csv=args.out_csv)

    from PySide6.QtWidgets import QApplication
    from gui.main_window import MainWindow

    # Ctrl+C terminalden GUI'yi temiz kapatabilsin
    signal.signal(signal.SIGINT, signal.SIG_DFL)

    app = QApplication(sys.argv[:1])
    app.setApplicationName("RF Tool")
    app.setOrganizationName("RF Tool")

    auto_start = bool(args.autostart or args.mode in ("sweep", "iq"))
    win = MainWindow(
        initial_config=cfg,
        auto_start=auto_start,
        startup_script=script_path,
        auto_run_script=bool(args.run_script and script_path is not None),
    )
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
