"""Python Script Editörü, Örnek Scriptler, API Referansı ve Canlı Konsol."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from scripting.engine import API_REFERENCE
from .code_editor import CodeEditor

DEFAULT_TEMPLATE = '''"""RF Tool Özel Otomasyon Scripti

Kullanılabilir hazır nesneler: `rf`, `np`, `math`, `time`, `print`
Çalıştırmak için F5 veya Ctrl+Enter tuşlarını kullanabilirsiniz.
"""

durum = rf.status()
print(f"Mod: {durum['mode']} | Aralık: {durum['start_mhz']:.2f} - {durum['stop_mhz']:.2f} MHz")

if not durum["running"]:
    rf.start()
    rf.sleep(0.4)

freqs, powers = rf.wait_sweep(timeout=5.0)
print(f"Alınan örnek sayısı: {len(freqs)} | En yüksek güç: {powers.max():.1f} dB")

pikler = rf.find_peaks(threshold_db=float(np.percentile(powers, 30)) + 12.0, max_peaks=5)
rf.clear_markers()
for i, p in enumerate(pikler, start=1):
    print(f"  Pik {i}: {p['freq_mhz']:.3f} MHz ({p['power_db']:.1f} dB)")
    rf.add_marker(p["freq_mhz"], f"P{i}")
'''


class ScriptWidget(QWidget):
    """Entegre script geliştirme ve çalıştırma sekmesi."""

    run_script_requested = Signal(str, str)  # (code, file_path)
    stop_script_requested = Signal()

    def __init__(self, scripts_dir: Path, parent=None) -> None:
        super().__init__(parent)
        self.scripts_dir = scripts_dir
        self.current_path: Optional[Path] = None
        self._build_ui()
        self._load_example_list()
        self.editor.setPlainText(DEFAULT_TEMPLATE)
        self._save_shortcut = QShortcut(QKeySequence.StandardKey.Save, self)
        self._save_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._save_shortcut.activated.connect(self.save_file)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # Araç çubuğu (bölünmüş görünümde taşmayan kompakt 2 satır)
        tb = QHBoxLayout()
        tb.setSpacing(5)

        self.run_btn = QPushButton("▶ Çalıştır (F5)")
        self.run_btn.setObjectName("runScriptBtn")
        self.run_btn.clicked.connect(self._emit_run)
        tb.addWidget(self.run_btn)

        self.stop_btn = QPushButton("■ Durdur")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_script_requested.emit)
        tb.addWidget(self.stop_btn)

        tb.addStretch(1)
        self.api_toggle_btn = QPushButton("API")
        self.api_toggle_btn.setCheckable(True)
        self.api_toggle_btn.setChecked(False)
        self.api_toggle_btn.setToolTip("rf API referans panelini göster/gizle")
        self.api_toggle_btn.toggled.connect(self._toggle_api_panel)
        tb.addWidget(self.api_toggle_btn)

        self.examples_combo = QComboBox()
        self.examples_combo.setMinimumWidth(120)
        self.examples_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.examples_combo.setMinimumContentsLength(14)
        self.examples_combo.currentIndexChanged.connect(self._on_example_selected)
        tb.addWidget(self.examples_combo)
        root.addLayout(tb)

        tb2 = QHBoxLayout()
        tb2.setSpacing(5)
        self.new_btn = QPushButton("Yeni")
        self.new_btn.clicked.connect(self.new_file)
        self.open_btn = QPushButton("Aç...")
        self.open_btn.clicked.connect(self.open_file_dialog)
        self.save_btn = QPushButton("Kaydet")
        self.save_btn.clicked.connect(self.save_file)
        self.save_as_btn = QPushButton("Farklı...")
        self.save_as_btn.clicked.connect(self.save_file_as)
        for btn in (self.new_btn, self.open_btn, self.save_btn, self.save_as_btn):
            btn.setFixedHeight(26)
            tb2.addWidget(btn)

        # Dosya başlık satırı (uzun yolların pencereyi genişletmesini önle)
        self.file_label = QLabel("<kaydedilmemiş>")
        self.file_label.setStyleSheet("color: #93a4b7; font-size: 11px;")
        self.file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        tb2.addSpacing(6)
        tb2.addWidget(self.file_label, 1)
        root.addLayout(tb2)

        # Ana dikey splitter: Üstte (Editör + API), Altta Konsol
        vsplit = QSplitter(Qt.Orientation.Vertical)

        hsplit = QSplitter(Qt.Orientation.Horizontal)
        self.editor = CodeEditor()
        self.editor.run_requested.connect(self._emit_run)
        hsplit.addWidget(self.editor)

        # Sağ API referans paneli (varsayılan gizli, API butonu ile açılır)
        self.api_panel = QWidget()
        api_layout = QVBoxLayout(self.api_panel)
        api_layout.setContentsMargins(6, 0, 0, 0)
        api_layout.setSpacing(4)

        api_title = QLabel("rf API Referansı (çift tıkla → ekle)")
        api_title.setStyleSheet("color: #7dd3fc; font-weight: 600;")
        api_layout.addWidget(api_title)

        self.api_list = QListWidget()
        mono = QFont("JetBrains Mono")
        mono.setFamilies(["JetBrains Mono", "DejaVu Sans Mono", "Consolas", "monospace"])
        mono.setPointSize(9)
        self.api_list.setFont(mono)
        for sig, desc in API_REFERENCE:
            item = QListWidgetItem(sig)
            item.setToolTip(desc)
            item.setData(Qt.ItemDataRole.UserRole, sig.split(" / ")[0])
            self.api_list.addItem(item)
        self.api_list.itemDoubleClicked.connect(self._insert_api_item)
        api_layout.addWidget(self.api_list)

        self.api_panel.setMinimumWidth(200)
        self.api_panel.setMaximumWidth(320)
        self.api_panel.setVisible(False)
        hsplit.addWidget(self.api_panel)
        hsplit.setSizes([700, 230])

        vsplit.addWidget(hsplit)

        # Alt Konsol
        console_box = QWidget()
        console_layout = QVBoxLayout(console_box)
        console_layout.setContentsMargins(0, 4, 0, 0)
        console_layout.setSpacing(3)

        c_head = QHBoxLayout()
        c_title = QLabel("Script Konsolu")
        c_title.setStyleSheet("color: #7dd3fc; font-weight: 600;")
        self.status_label = QLabel("Hazır")
        self.status_label.setStyleSheet("color: #93a4b7; font-size: 11px;")
        clear_btn = QPushButton("Konsolu Temizle")
        clear_btn.setFixedHeight(26)
        clear_btn.clicked.connect(lambda: self.console.clear())
        c_head.addWidget(c_title)
        c_head.addSpacing(10)
        c_head.addWidget(self.status_label)
        c_head.addStretch(1)
        c_head.addWidget(clear_btn)
        console_layout.addLayout(c_head)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        c_font = QFont("JetBrains Mono")
        c_font.setFamilies(["JetBrains Mono", "DejaVu Sans Mono", "Consolas", "monospace"])
        c_font.setPointSize(9)
        self.console.setFont(c_font)
        self.console.setMaximumBlockCount(4000)
        console_layout.addWidget(self.console)

        vsplit.addWidget(console_box)
        vsplit.setSizes([430, 190])
        root.addWidget(vsplit, 1)

    def _load_example_list(self) -> None:
        self.examples_combo.blockSignals(True)
        self.examples_combo.clear()
        self.examples_combo.addItem("Örnek script seç...", None)
        if self.scripts_dir.exists():
            for path in sorted(self.scripts_dir.glob("*.py")):
                self.examples_combo.addItem(path.stem, path)
        self.examples_combo.blockSignals(False)

    def _toggle_api_panel(self, checked: bool) -> None:
        self.api_panel.setVisible(checked)

    def _on_example_selected(self, index: int) -> None:
        path = self.examples_combo.itemData(index)
        if path is None:
            return
        self.load_file(Path(path))

    def _insert_api_item(self, item: QListWidgetItem) -> None:
        snippet = item.data(Qt.ItemDataRole.UserRole) or item.text()
        self.editor.insert_snippet(snippet + "\n")

    def _emit_run(self) -> None:
        code = self.editor.toPlainText()
        if not code.strip():
            self.append_log("warn", "Çalıştırılacak kod yok.")
            return
        self.run_script_requested.emit(code, str(self.current_path) if self.current_path else "")

    def set_running(self, running: bool, status_text: str = "") -> None:
        self.run_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        if status_text:
            self.status_label.setText(status_text)
        else:
            self.status_label.setText("Çalışıyor..." if running else "Hazır")

    def append_log(self, level: str, message: str) -> None:
        colors = {
            "stdout": "#e2e8f0",
            "info": "#7dd3fc",
            "sys": "#4ade80",
            "warn": "#fbbf24",
            "error": "#f87171",
        }
        color = colors.get(level, "#dbe4ee")
        ts = datetime.now().strftime("%H:%M:%S")
        escaped = (
            message.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        html = f'<span style="color:#64748b">[{ts}]</span> <span style="color:{color}">{escaped}</span>'
        self.console.appendHtml(html)
        self.console.moveCursor(QTextCursor.MoveOperation.End)

    def new_file(self) -> None:
        self.current_path = None
        self.file_label.setText("<kaydedilmemiş>")
        self.file_label.setToolTip("")
        self.editor.setPlainText(DEFAULT_TEMPLATE)
        self.examples_combo.setCurrentIndex(0)

    def load_file(self, path: Path) -> bool:
        try:
            text = path.read_text(encoding="utf-8")
        except Exception as exc:
            QMessageBox.warning(self, "Dosya Açılamadı", f"Script okunamadı:\n{exc}")
            return False
        self.current_path = path
        self.file_label.setText(path.name)
        self.file_label.setToolTip(str(path))
        self.editor.setPlainText(text)
        return True

    def open_file_dialog(self) -> None:
        start_dir = str(self.scripts_dir if self.scripts_dir.exists() else Path.home())
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Python Script Aç",
            start_dir,
            "Python Dosyaları (*.py);;Tüm Dosyalar (*)",
        )
        if file_path:
            self.load_file(Path(file_path))

    def save_file(self) -> None:
        if self.current_path is None:
            self.save_file_as()
            return
        try:
            self.current_path.write_text(self.editor.toPlainText(), encoding="utf-8")
            self.file_label.setText(f"{self.current_path.name} (kaydedildi)")
            self.file_label.setToolTip(str(self.current_path))
            self.append_log("sys", f"Kaydedildi: {self.current_path}")
        except Exception as exc:
            QMessageBox.warning(self, "Kaydetme Hatası", f"Dosya kaydedilemedi:\n{exc}")

    def save_file_as(self) -> None:
        start_dir = str(self.current_path or (self.scripts_dir / "yeni_script.py"))
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Script Kaydet",
            start_dir,
            "Python Dosyaları (*.py);;Tüm Dosyalar (*)",
        )
        if not file_path:
            return
        path = Path(file_path)
        if path.suffix != ".py":
            path = path.with_suffix(".py")
        self.current_path = path
        self.save_file()
        self._load_example_list()
