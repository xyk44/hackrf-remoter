"""Terminal & HackRF Teşhis sekmesi."""

from __future__ import annotations

import shutil
import subprocess
import sys
from datetime import datetime

from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


from backend.hackrf_driver import _creation_flags, _subprocess_env, find_hackrf_tool


class TerminalWidget(QWidget):
    """Aktif HackRF terminal komutunu, cihaz teşhis çıktısını ve ham logları gösterir."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        mono = QFont("JetBrains Mono")
        mono.setFamilies(["JetBrains Mono", "DejaVu Sans Mono", "Consolas", "monospace"])
        mono.setPointSize(9)

        # Aktif Terminal Komutu
        cmd_box = QGroupBox("Aktif Terminal Komutu")
        cmd_layout = QHBoxLayout(cmd_box)
        self.cmd_edit = QLineEdit()
        self.cmd_edit.setReadOnly(True)
        self.cmd_edit.setFont(mono)
        self.cmd_edit.setPlaceholderText("Tarama başlatıldığında çalıştırılan hackrf komutu burada görünür")
        copy_btn = QPushButton("Kopyala")
        copy_btn.clicked.connect(self._copy_cmd)
        cmd_layout.addWidget(self.cmd_edit, 1)
        cmd_layout.addWidget(copy_btn)
        root.addWidget(cmd_box)

        # Hızlı Teşhis Araçları (platforma duyarlı)
        is_win = sys.platform.startswith("win")
        diag_title = "HackRF & Windows Teşhis Araçları" if is_win else "HackRF & Linux Teşhis Araçları"
        diag_box = QGroupBox(diag_title)
        diag_layout = QVBoxLayout(diag_box)

        btn_row = QHBoxLayout()
        if is_win:
            actions = [
                ("hackrf_info", ["hackrf_info"]),
                ("Araçları Kontrol Et", None),
                (
                    "USB Cihazları (HackRF)",
                    [
                        "powershell",
                        "-NoProfile",
                        "-Command",
                        "Get-PnpDevice -PresentOnly | Where-Object { $_.FriendlyName -match 'HackRF|Great Scott' -or $_.InstanceId -match '1D50' } | Format-Table -AutoSize Status,Class,FriendlyName,InstanceId",
                    ],
                ),
            ]
            tip_text = (
                "İpucu (Windows): HackRF araçları PATH içinde değilse Radioconda "
                "(C:\\radioconda\\Library\\bin) veya PothosSDR dizini otomatik aranır. "
                "USB sürücüsü görünmüyorsa Zadig ile WinUSB sürücüsünü kontrol edin."
            )
        else:
            actions = [
                ("hackrf_info", ["hackrf_info"]),
                ("Araçları Kontrol Et", None),
                ("lsusb", ["lsusb"]),
                ("Kullanıcı Grupları", ["id"]),
            ]
            tip_text = (
                "İpucu (Linux USB izni): Eğer hackrf_info izin hatası veriyorsa kullanıcıyı plugdev grubuna ekleyin "
                "(`sudo usermod -aG plugdev $USER`) ve hackrf udev kurallarını yükleyin."
            )

        for label, cmd in actions:
            btn = QPushButton(label)
            if cmd is None:
                btn.clicked.connect(self._check_tools)
            else:
                btn.clicked.connect(lambda _=False, c=cmd: self._run_diag(c))
            btn_row.addWidget(btn)
        btn_row.addStretch(1)
        clear_btn = QPushButton("Logları Temizle")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        btn_row.addWidget(clear_btn)
        diag_layout.addLayout(btn_row)

        tip = QLabel(tip_text)
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #93a4b7; font-size: 11px;")
        diag_layout.addWidget(tip)
        root.addWidget(diag_box)

        # Log Görünümü
        log_label = QLabel("Canlı Sistem ve HackRF Terminal Çıktısı")
        log_label.setStyleSheet("color: #7dd3fc; font-weight: 600;")
        root.addWidget(log_label)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(mono)
        self.log_view.setMaximumBlockCount(5000)
        root.addWidget(self.log_view, 1)

    def set_command(self, cmd_text: str) -> None:
        self.cmd_edit.setText(cmd_text)

    def _copy_cmd(self) -> None:
        text = self.cmd_edit.text()
        if text:
            QApplication.clipboard().setText(text)
            self.append_log("sys", f"Panoya kopyalandı: {text}")

    def append_log(self, level: str, message: str) -> None:
        colors = {
            "info": "#7dd3fc",
            "sys": "#4ade80",
            "warn": "#fbbf24",
            "error": "#f87171",
            "stdout": "#e2e8f0",
        }
        color = colors.get(level, "#dbe4ee")
        ts = datetime.now().strftime("%H:%M:%S")
        escaped = (
            message.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        self.log_view.appendHtml(
            f'<span style="color:#64748b">[{ts}]</span> <span style="color:{color}">{escaped}</span>'
        )
        self.log_view.moveCursor(QTextCursor.MoveOperation.End)

    def _check_tools(self) -> None:
        self.append_log("info", "=== Kurulu HackRF CLI araçları kontrol ediliyor ===")
        extra = () if sys.platform.startswith("win") else ("lsusb",)
        for tool in ("hackrf_info", "hackrf_sweep", "hackrf_transfer", *extra):
            found = find_hackrf_tool(tool) if tool.startswith("hackrf_") else shutil.which(tool)
            if found:
                self.append_log("sys", f"  [OK] {tool}: {found}")
            else:
                self.append_log("warn", f"  [EKSİK] {tool} bulunamadı.")

    def _run_diag(self, cmd: list) -> None:
        exe = find_hackrf_tool(cmd[0]) if cmd[0].startswith("hackrf_") else shutil.which(cmd[0])
        if not exe:
            self.append_log("error", f"`{cmd[0]}` bulunamadı.")
            return
        self.append_log("info", f"$ {' '.join(cmd[:3]) if len(cmd) > 3 else ' '.join(cmd)}")
        try:
            proc = subprocess.run(
                [exe, *cmd[1:]],
                capture_output=True,
                text=True,
                errors="replace",
                timeout=8.0,
                check=False,
                env=_subprocess_env(exe),
                creationflags=_creation_flags(),
            )
            if proc.stdout.strip():
                for line in proc.stdout.strip().splitlines():
                    self.append_log("stdout", line)
            if proc.stderr.strip():
                for line in proc.stderr.strip().splitlines():
                    self.append_log("warn", line)
            if proc.returncode != 0 and not proc.stdout.strip() and not proc.stderr.strip():
                self.append_log("warn", f"Çıkış kodu: {proc.returncode}")
        except subprocess.TimeoutExpired:
            self.append_log("error", "Komut zaman aşımına uğradı.")
        except Exception as exc:
            self.append_log("error", f"Çalıştırılamadı: {exc}")
