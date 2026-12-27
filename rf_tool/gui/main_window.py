from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import numpy as np

from PySide6.QtCore import QIODevice, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from backend.adsb_decoder import ADSBWorker
from backend.audio_worker import AudioDemodWorker
from backend.dsp import export_spectrum_csv, export_spectrum_json
from backend.hackrf_driver import (
    AcquisitionWorker,
    IQCaptureWorker,
    build_iq_command,
    build_sweep_command,
    format_command,
    probe_hackrf_devices,
)
from backend.models import (
    BAND_CATEGORIES,
    BAND_PRESETS,
    HackRFDevice,
    RFConfig,
    RuntimeSnapshot,
    SpectrumFrame,
)
from scripting.engine import ScriptWorker, SharedRFState
from .active_freqs_widget import ActiveFreqsWidget
from .adsb_widget import ADSBWidget
from .foxhunting_widget import FoxhuntingWidget
from .script_widget import ScriptWidget
from .spectrum_widget import SpectrumWidget
from .terminal_widget import TerminalWidget
from .theme import DARK_STYLESHEET


class IQCaptureDialog(QDialog):

    def __init__(self, center_mhz: float, sample_rate_mhz: float, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ham I/Q Kaydı (RX)")
        self.setMinimumWidth(340)
        layout = QFormLayout(self)

        self.freq_spin = QDoubleSpinBox()
        self.freq_spin.setRange(1.0, 6000.0)
        self.freq_spin.setDecimals(3)
        self.freq_spin.setValue(center_mhz)
        self.freq_spin.setSuffix(" MHz")
        layout.addRow("Merkez Frekans:", self.freq_spin)

        self.sr_combo = QComboBox()
        for val in ("2", "4", "8", "10", "12.5", "16", "20"):
            self.sr_combo.addItem(f"{val} MSPS", float(val))
        idx = self.sr_combo.findData(sample_rate_mhz)
        if idx >= 0:
            self.sr_combo.setCurrentIndex(idx)
        layout.addRow("Örnekleme Hızı:", self.sr_combo)

        self.dur_spin = QDoubleSpinBox()
        self.dur_spin.setRange(0.2, 60.0)
        self.dur_spin.setDecimals(1)
        self.dur_spin.setValue(2.0)
        self.dur_spin.setSuffix(" sn")
        layout.addRow("Süre:", self.dur_spin)

        btns = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addRow(btns)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        p = self.parentWidget()
        if p is not None:
            center = p.window().frameGeometry().center()
            self.move(center.x() - self.width() // 2, center.y() - self.height() // 2)


class MainWindow(QMainWindow):

    def __init__(
        self,
        initial_config: Optional[RFConfig] = None,
        auto_start: bool = False,
        startup_script: Optional[Path] = None,
        auto_run_script: bool = False,
    ) -> None:
        super().__init__()
        self.setWindowTitle("RF Tool — HackRF Spektrum Analizörü & Script Stüdyosu")
        self.resize(1380, 820)
        self.setStyleSheet(DARK_STYLESHEET)

        self.scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
        self.shared_state = SharedRFState()
        self.devices: List[HackRFDevice] = []
        self.acq_worker: Optional[AcquisitionWorker] = None
        self.script_worker: Optional[ScriptWorker] = None
        self.iq_worker: Optional[IQCaptureWorker] = None
        self.audio_worker: Optional[AudioDemodWorker] = None
        self.adsb_worker: Optional[ADSBWorker] = None
        self.audio_sink: Optional[QAudioSink] = None
        self.audio_io: Optional[QIODevice] = None
        self._last_trigger_ts: float = 0.0
        self._last_gui_frame_ts: float = 0.0
        self._iq_silent: bool = False

        self._restart_timer = QTimer(self)
        self._restart_timer.setSingleShot(True)
        self._restart_timer.setInterval(350)
        self._restart_timer.timeout.connect(self._apply_live_restart)
        self._initializing = True

        self._initial_cfg = (initial_config or RFConfig()).sanitized()

        self._build_menu()
        self._build_ui()
        self._apply_config_to_ui(self._initial_cfg)
        self._refresh_devices(silent=True)

        if self._initial_cfg.mode in ("sweep", "iq", "sim"):
            idx = self.mode_combo.findData(self._initial_cfg.mode)
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)
                self.freq_stack.setCurrentIndex(1 if self._initial_cfg.mode == "iq" else 0)
        if self._initial_cfg.serial:
            for i in range(self.device_combo.count()):
                if self.device_combo.itemData(i) == self._initial_cfg.serial:
                    self.device_combo.blockSignals(True)
                    self.device_combo.setCurrentIndex(i)
                    self.device_combo.blockSignals(False)
                    break

        self._initializing = False
        self._sync_command_preview()
        self._sync_shared_snapshot()

        if startup_script and startup_script.exists():
            self.script_widget.load_file(startup_script)
            self.tabs.setCurrentWidget(self.workspace_tab)
            self._set_workspace_layout("h")
            if auto_run_script:
                QTimer.singleShot(350, lambda: self._start_script(
                    self.script_widget.editor.toPlainText(),
                    str(startup_script),
                ))

        if auto_start:
            QTimer.singleShot(150, self.start_acquisition)

    def _build_menu(self) -> None:
        mb = self.menuBar()

        file_menu = mb.addMenu("Dosya")
        act_csv = QAction("Spektrum CSV Kaydet...", self)
        act_csv.triggered.connect(self._export_csv_dialog)
        act_json = QAction("Spektrum JSON Kaydet...", self)
        act_json.triggered.connect(self._export_json_dialog)
        act_png = QAction("Ekran Görüntüsü Kaydet (PNG)...", self)
        act_png.triggered.connect(self._export_png_dialog)
        act_exit = QAction("Çıkış", self)
        act_exit.triggered.connect(self.close)
        file_menu.addAction(act_csv)
        file_menu.addAction(act_json)
        file_menu.addAction(act_png)
        file_menu.addSeparator()
        file_menu.addAction(act_exit)

        rf_menu = mb.addMenu("HackRF")
        act_scan = QAction("Cihazları Tara (hackrf_info)", self)
        act_scan.triggered.connect(lambda: self._refresh_devices(silent=False))
        act_start = QAction("Taramayı Başlat", self)
        act_start.triggered.connect(self.start_acquisition)
        act_stop = QAction("Taramayı Durdur", self)
        act_stop.triggered.connect(self.stop_acquisition)
        act_iq = QAction("Ham I/Q Kaydet (RX)...", self)
        act_iq.triggered.connect(self._open_iq_capture_dialog)
        rf_menu.addAction(act_scan)
        rf_menu.addAction(act_start)
        rf_menu.addAction(act_stop)
        rf_menu.addSeparator()
        rf_menu.addAction(act_iq)

        help_menu = mb.addMenu("Yardım")
        act_about = QAction("Hakkında", self)
        act_about.triggered.connect(self._show_about)
        help_menu.addAction(act_about)

    def _build_ui(self) -> None:
        central = QWidget()
        main_layout = QHBoxLayout(central)
        main_layout.setContentsMargins(6, 6, 6, 6)
        main_layout.setSpacing(6)

        self.tabs = QTabWidget()
        self.spectrum_widget = SpectrumWidget()
        self.adsb_widget = ADSBWidget()
        self.adsb_widget.back_to_spectrum_requested.connect(self._exit_adsb_mode)
        self.adsb_widget.reference_changed.connect(self._on_adsb_ref_changed)
        self.adsb_widget.sim_toggled.connect(lambda _c: self._enter_adsb_mode() if self.left_stack.currentWidget() is self.adsb_widget else None)
        self.left_stack = QStackedWidget()
        self.left_stack.addWidget(self.spectrum_widget)
        self.left_stack.addWidget(self.adsb_widget)
        self.script_widget = ScriptWidget(self.scripts_dir)
        self.foxhunting_widget = FoxhuntingWidget()
        self.terminal_widget = TerminalWidget()

        self.workspace_tab = QWidget()
        ws_layout = QVBoxLayout(self.workspace_tab)
        ws_layout.setContentsMargins(4, 4, 4, 4)
        ws_layout.setSpacing(4)

        ws_bar = QHBoxLayout()
        ws_bar.setSpacing(5)
        self.toggle_panel_btn = QPushButton("◧ Paneli Gizle")
        self.toggle_panel_btn.setCheckable(True)
        self.toggle_panel_btn.setChecked(True)
        self.toggle_panel_btn.setFixedHeight(26)
        self.toggle_panel_btn.toggled.connect(self._toggle_side_panel)
        ws_bar.addWidget(self.toggle_panel_btn)

        ws_bar.addSpacing(8)
        self.layout_btn = QPushButton("Düzen: Yan Yana")
        self.layout_btn.setFixedHeight(26)
        layout_menu = QMenu(self.layout_btn)
        self._layout_actions = {}
        for label, mode in (
            ("Yan Yana", "h"),
            ("Üst / Alt", "v"),
            ("Sadece Spektrum", "spec"),
            ("Sadece Script", "script"),
        ):
            act = layout_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(mode == "h")
            act.triggered.connect(lambda _=False, m=mode: self._set_workspace_layout(m))
            self._layout_actions[mode] = (act, label)
        self.layout_btn.setMenu(layout_menu)
        ws_bar.addWidget(self.layout_btn)
        ws_bar.addStretch(1)
        self.toggle_freqs_btn = QPushButton("◨ Aktif Frekanslar")
        self.toggle_freqs_btn.setCheckable(True)
        self.toggle_freqs_btn.setChecked(True)
        self.toggle_freqs_btn.setFixedHeight(26)
        self.toggle_freqs_btn.toggled.connect(self._toggle_freqs_panel)
        ws_bar.addWidget(self.toggle_freqs_btn)
        ws_layout.addLayout(ws_bar)

        self.workspace_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.workspace_splitter.addWidget(self.left_stack)
        self.workspace_splitter.addWidget(self.script_widget)
        self.workspace_splitter.setStretchFactor(0, 3)
        self.workspace_splitter.setStretchFactor(1, 2)
        self.workspace_splitter.setSizes([640, 440])
        ws_layout.addWidget(self.workspace_splitter, 1)

        self.tabs.addTab(self.workspace_tab, "Spektrum && Script")
        self.tabs.addTab(self.foxhunting_widget, "🦊 Foxhunting")
        self.tabs.addTab(self.terminal_widget, "Terminal && Teşhis")
        self.tabs.setMinimumWidth(640)

        self.control_scroll = QScrollArea()
        self.control_scroll.setWidgetResizable(True)
        self.control_scroll.setFixedWidth(286)
        self.control_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel = self._build_control_panel()
        self.control_scroll.setWidget(panel)
        self.active_freqs_widget = ActiveFreqsWidget()
        self.active_freqs_widget.mark_requested.connect(self._mark_frequency)
        self.active_freqs_widget.focus_band_requested.connect(self._focus_band_on_frequency)
        self.active_freqs_widget.focus_iq_requested.connect(self._focus_iq_on_frequency)
        self.active_freqs_widget.capture_iq_requested.connect(
            lambda f: self._open_iq_capture_dialog(center_override=f)
        )
        self.active_freqs_widget.foxhunt_requested.connect(self._send_to_foxhunting)
        self.active_freqs_widget.frequency_selected.connect(self._on_active_freq_selected)
        self.active_freqs_widget.listen_toggled.connect(self._on_listen_toggled)
        self.active_freqs_widget.demod_mode_changed.connect(self._on_demod_mode_changed)
        self.active_freqs_widget.volume_changed.connect(self._on_audio_volume_changed)

        main_layout.addWidget(self.control_scroll)
        main_layout.addWidget(self.tabs, 1)
        main_layout.addWidget(self.active_freqs_widget)

        self.setCentralWidget(central)

        self.conn_badge = QLabel("Hazır")
        self.conn_badge.setObjectName("badgeOff")
        self.statusBar().addPermanentWidget(self.conn_badge)
        self.statusBar().showMessage("HackRF kontrol edildiğinde simülasyon veya canlı mod seçebilirsiniz.")

        self.script_widget.run_script_requested.connect(self._start_script)
        self.script_widget.stop_script_requested.connect(self._stop_script)

    def _build_control_panel(self) -> QWidget:
        panel = QWidget()
        panel.setMaximumWidth(270)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(2, 0, 8, 4)
        layout.setSpacing(6)

        conn_box = QGroupBox("Bağlantı && Mod")
        cf = QVBoxLayout(conn_box)
        cf.setSpacing(6)

        self.device_combo = QComboBox()
        self.device_combo.addItem("Otomatik / Cihaz Yok", None)
        self.device_combo.currentIndexChanged.connect(self._on_setting_changed)
        cf.addWidget(QLabel("HackRF Cihazı:"))
        cf.addWidget(self.device_combo)

        self.scan_btn = QPushButton("Cihazları Tara (hackrf_info)")
        self.scan_btn.clicked.connect(lambda: self._refresh_devices(silent=False))
        cf.addWidget(self.scan_btn)

        cf.addWidget(QLabel("Çalışma Modu:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("HackRF Sweep (Geniş Bant)", "sweep")
        self.mode_combo.addItem("HackRF IQ FFT (Dar Bant)", "iq")
        self.mode_combo.addItem("Simülasyon (Test Sinyali)", "sim")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        cf.addWidget(self.mode_combo)

        btn_row = QHBoxLayout()
        self.start_btn = QPushButton("▶ Başlat")
        self.start_btn.setObjectName("primaryBtn")
        self.start_btn.clicked.connect(self.start_acquisition)
        self.stop_btn = QPushButton("■ Durdur")
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_acquisition)
        btn_row.addWidget(self.start_btn)
        btn_row.addWidget(self.stop_btn)
        cf.addLayout(btn_row)
        layout.addWidget(conn_box)

        freq_box = QGroupBox("Frekans Ayarları")
        ff = QVBoxLayout(freq_box)
        ff.setSpacing(6)

        self.freq_stack = QStackedWidget()

        sweep_page = QWidget()
        sf = QFormLayout(sweep_page)
        sf.setContentsMargins(0, 0, 0, 0)
        sf.setSpacing(5)
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(1.0, 5999.0)
        self.start_spin.setDecimals(2)
        self.start_spin.setSuffix(" MHz")
        self.start_spin.setKeyboardTracking(False)
        self.start_spin.setValue(87.5)
        self.start_spin.valueChanged.connect(self._on_start_freq_changed)

        self.stop_spin = QDoubleSpinBox()
        self.stop_spin.setRange(2.0, 6000.0)
        self.stop_spin.setDecimals(2)
        self.stop_spin.setSuffix(" MHz")
        self.stop_spin.setKeyboardTracking(False)
        self.stop_spin.setValue(108.0)
        self.stop_spin.valueChanged.connect(self._on_stop_freq_changed)

        self.bin_combo = QComboBox()
        for label, hz in [
            ("25 kHz", 25_000),
            ("50 kHz", 50_000),
            ("100 kHz", 100_000),
            ("250 kHz", 250_000),
            ("500 kHz", 500_000),
            ("1 MHz", 1_000_000),
            ("2 MHz", 2_000_000),
            ("5 MHz", 5_000_000),
        ]:
            self.bin_combo.addItem(label, hz)
        self.bin_combo.setCurrentIndex(2)
        self.bin_combo.currentIndexChanged.connect(self._on_setting_changed)

        sf.addRow("Başlangıç:", self.start_spin)
        sf.addRow("Bitiş:", self.stop_spin)
        sf.addRow("Çözünürlük:", self.bin_combo)
        self.freq_stack.addWidget(sweep_page)

        iq_page = QWidget()
        iqf = QFormLayout(iq_page)
        iqf.setContentsMargins(0, 0, 0, 0)
        iqf.setSpacing(5)
        self.center_spin = QDoubleSpinBox()
        self.center_spin.setRange(1.0, 6000.0)
        self.center_spin.setDecimals(3)
        self.center_spin.setSuffix(" MHz")
        self.center_spin.setKeyboardTracking(False)
        self.center_spin.setValue(100.0)
        self.center_spin.valueChanged.connect(self._on_setting_changed)

        self.sr_combo = QComboBox()
        for val in (2.0, 4.0, 8.0, 10.0, 12.5, 16.0, 20.0):
            self.sr_combo.addItem(f"{val:g} MSPS", val)
        self.sr_combo.currentIndexChanged.connect(self._on_setting_changed)

        self.fft_combo = QComboBox()
        for n in (512, 1024, 2048, 4096, 8192):
            self.fft_combo.addItem(str(n), n)
        self.fft_combo.setCurrentIndex(2)
        self.fft_combo.currentIndexChanged.connect(self._on_setting_changed)

        self.win_combo = QComboBox()
        for label, key in [("Hann", "hann"), ("Blackman", "blackman"), ("Hamming", "hamming"), ("Rect", "rect")]:
            self.win_combo.addItem(label, key)
        self.win_combo.currentIndexChanged.connect(self._on_setting_changed)

        iqf.addRow("Merkez:", self.center_spin)
        iqf.addRow("Örnekleme:", self.sr_combo)
        iqf.addRow("FFT Boyutu:", self.fft_combo)
        iqf.addRow("Pencere:", self.win_combo)
        self.freq_stack.addWidget(iq_page)

        ff.addWidget(self.freq_stack)

        preset_lbl = QLabel("Hızlı Bantlar (Kategorili):")
        preset_lbl.setStyleSheet("color: #93a4b7; font-size: 11px;")
        ff.addWidget(preset_lbl)
        pg_grid = QGridLayout()
        pg_grid.setSpacing(4)
        for i, (cat_name, items) in enumerate(BAND_CATEGORIES):
            b = QPushButton(cat_name)
            b.setObjectName("presetBtn")
            menu = QMenu(b)
            for item_name, lo, hi, bw, demod, marker_f in items:
                act = menu.addAction(f"{item_name}  ({lo:g}–{hi:g} MHz)")
                act.triggered.connect(
                    lambda _=False, a=lo, z=hi, w=bw, d=demod, m=marker_f, lbl=item_name: self._apply_band_preset(
                        a, z, w, demod_mode=d, marker_mhz=m, label=lbl
                    )
                )
            b.setMenu(menu)
            pg_grid.addWidget(b, i // 2, i % 2)
        ff.addLayout(pg_grid)
        layout.addWidget(freq_box)

        gain_box = QGroupBox("Kazanç (RX)")
        gf = QFormLayout(gain_box)
        gf.setSpacing(6)

        lna_row = QHBoxLayout()
        self.lna_slider = QSlider(Qt.Orientation.Horizontal)
        self.lna_slider.setRange(0, 5)
        self.lna_slider.setValue(3)
        self.lna_val = QLabel("24 dB")
        self.lna_val.setFixedWidth(42)
        self.lna_slider.valueChanged.connect(self._on_gain_changed)
        lna_row.addWidget(self.lna_slider, 1)
        lna_row.addWidget(self.lna_val)
        gf.addRow("LNA:", lna_row)

        vga_row = QHBoxLayout()
        self.vga_slider = QSlider(Qt.Orientation.Horizontal)
        self.vga_slider.setRange(0, 31)
        self.vga_slider.setValue(12)
        self.vga_val = QLabel("24 dB")
        self.vga_val.setFixedWidth(42)
        self.vga_slider.valueChanged.connect(self._on_gain_changed)
        vga_row.addWidget(self.vga_slider, 1)
        vga_row.addWidget(self.vga_val)
        gf.addRow("VGA:", vga_row)

        self.amp_chk = QCheckBox("RF Amp (+14 dB)")
        self.amp_chk.toggled.connect(self._on_setting_changed)
        gf.addRow("", self.amp_chk)
        layout.addWidget(gain_box)

        dsp_box = QGroupBox("İzler && Pik Tespiti")
        df = QVBoxLayout(dsp_box)
        df.setSpacing(4)

        self.chk_live = QCheckBox("Canlı İz (Mavi)")
        self.chk_live.setChecked(True)
        self.chk_max = QCheckBox("Max Hold (Sarı)")
        self.chk_max.setChecked(True)
        self.chk_min = QCheckBox("Min Hold (Gri)")
        self.chk_avg = QCheckBox("Ortalama (Yeşil)")
        self.chk_peaks = QCheckBox("Otomatik Pik Etiketi")
        self.chk_peaks.setChecked(True)

        for chk in (self.chk_live, self.chk_max, self.chk_min, self.chk_avg, self.chk_peaks):
            chk.toggled.connect(self._apply_trace_options)
            df.addWidget(chk)

        thr_row = QHBoxLayout()
        thr_row.addWidget(QLabel("Pik Eşiği:"))
        self.peak_thr_spin = QSpinBox()
        self.peak_thr_spin.setRange(-120, 0)
        self.peak_thr_spin.setValue(-62)
        self.peak_thr_spin.setSuffix(" dB")
        self.peak_thr_spin.valueChanged.connect(self._apply_trace_options)
        thr_row.addWidget(self.peak_thr_spin)
        df.addLayout(thr_row)

        sm_row = QHBoxLayout()
        sm_row.addWidget(QLabel("Yumuşatma:"))
        self.smooth_slider = QSlider(Qt.Orientation.Horizontal)
        self.smooth_slider.setRange(1, 9)
        self.smooth_slider.setValue(1)
        self.smooth_val = QLabel("1")
        self.smooth_val.setFixedWidth(18)
        self.smooth_slider.valueChanged.connect(self._apply_trace_options)
        sm_row.addWidget(self.smooth_slider, 1)
        sm_row.addWidget(self.smooth_val)
        df.addLayout(sm_row)

        reset_hold_btn = QPushButton("Max/Min Hold Sıfırla")
        reset_hold_btn.clicked.connect(self.spectrum_widget.reset_holds)
        df.addWidget(reset_hold_btn)
        layout.addWidget(dsp_box)

        trig_box = QGroupBox("Otomatik Tetikleme")
        tf = QVBoxLayout(trig_box)
        tf.setSpacing(4)

        self.chk_trigger = QCheckBox("Eşik Geçilince Kaydet")
        self.chk_trigger.setToolTip(
            "Pik (veya Bant A-B açıksa bant içi pik) eşiği geçtiğinde otomatik kayıt alır"
        )
        self.chk_trigger.toggled.connect(self._on_trigger_toggled)
        tf.addWidget(self.chk_trigger)

        t_thr_row = QHBoxLayout()
        t_thr_row.addWidget(QLabel("Eşik:"))
        self.trig_thr_spin = QSpinBox()
        self.trig_thr_spin.setRange(-120, 60)
        self.trig_thr_spin.setValue(-55)
        self.trig_thr_spin.setSuffix(" dB")
        t_thr_row.addWidget(self.trig_thr_spin)
        tf.addLayout(t_thr_row)

        t_act_row = QHBoxLayout()
        t_act_row.addWidget(QLabel("Eylem:"))
        self.trig_action_combo = QComboBox()
        self.trig_action_combo.addItem("CSV Kaydet", "csv")
        self.trig_action_combo.addItem("Ham I/Q (2 sn)", "iq")
        t_act_row.addWidget(self.trig_action_combo, 1)
        tf.addLayout(t_act_row)

        t_cd_row = QHBoxLayout()
        t_cd_row.addWidget(QLabel("Bekleme:"))
        self.trig_cooldown_spin = QSpinBox()
        self.trig_cooldown_spin.setRange(2, 300)
        self.trig_cooldown_spin.setValue(10)
        self.trig_cooldown_spin.setSuffix(" sn")
        t_cd_row.addWidget(self.trig_cooldown_spin)
        tf.addLayout(t_cd_row)

        self.trig_status_lbl = QLabel("Durum: Pasif")
        self.trig_status_lbl.setStyleSheet("color: #93a4b7; font-size: 11px;")
        self.trig_status_lbl.setWordWrap(True)
        tf.addWidget(self.trig_status_lbl)
        layout.addWidget(trig_box)

        exp_box = QGroupBox("Kayıt && Dışa Aktar")
        ef = QVBoxLayout(exp_box)
        ef.setSpacing(5)
        b_csv = QPushButton("Spektrum CSV Kaydet")
        b_csv.clicked.connect(self._export_csv_dialog)
        b_png = QPushButton("Grafik PNG Kaydet")
        b_png.clicked.connect(self._export_png_dialog)
        b_iq = QPushButton("Ham I/Q Kaydet (RX)...")
        b_iq.clicked.connect(self._open_iq_capture_dialog)
        ef.addWidget(b_csv)
        ef.addWidget(b_png)
        ef.addWidget(b_iq)
        layout.addWidget(exp_box)

        layout.addStretch(1)
        return panel

    def _toggle_side_panel(self, visible: bool) -> None:
        self.control_scroll.setVisible(visible)
        self.toggle_panel_btn.setText("◧ Paneli Gizle" if visible else "◧ Paneli Göster")

    def _send_to_foxhunting(self, freq_mhz: float) -> None:
        self.foxhunting_widget.set_target_frequency(freq_mhz)
        self.tabs.setCurrentWidget(self.foxhunting_widget)
        self.statusBar().showMessage(f"Foxhunting hedefi ayarlandı: {freq_mhz:.3f} MHz")

    def _on_active_freq_selected(self, freq_mhz: Optional[float]) -> None:
        if self.audio_worker is None or not self.audio_worker.isRunning():
            self.spectrum_widget.set_tuned_frequency(freq_mhz, listening=False)

    def _on_listen_toggled(self, start: bool, freq_mhz: float, demod_mode: str) -> None:
        if not start:
            self._stop_audio_playback()
            self.statusBar().showMessage("Ses dinleme durduruldu.")
            return

        self._stop_audio_playback()
        cfg = self.current_config()

        if self.acq_worker is not None and self.acq_worker.isRunning():
            self.stop_acquisition()
            self.terminal_widget.append_log("info", "Ses dinleme için aktif tarama durduruldu.")

        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            self.terminal_widget.append_log("warn", "Ses çıkış cihazı bulunamadı.")
        else:
            fmt = QAudioFormat()
            fmt.setSampleRate(AudioDemodWorker.AUDIO_RATE)
            fmt.setChannelCount(1)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            self.audio_sink = QAudioSink(dev, fmt, self)
            self.audio_sink.setBufferSize(AudioDemodWorker.AUDIO_RATE * 2 // 2)
            self.audio_sink.setVolume(float(self.active_freqs_widget.vol_slider.value()) / 100.0)
            self.audio_io = self.audio_sink.start()

        worker = AudioDemodWorker(cfg, freq_mhz=freq_mhz, demod_mode=demod_mode, parent=self)
        worker.pcm_ready.connect(self._on_audio_pcm_ready)
        worker.frame_ready.connect(self._on_audio_frame_ready)
        worker.log_message.connect(self.terminal_widget.append_log)
        worker.finished_with_error.connect(self._on_audio_error)
        worker.finished.connect(self._on_audio_finished)
        self.audio_worker = worker
        worker.start()

        self.spectrum_widget.set_tuned_frequency(freq_mhz, listening=True)
        self.active_freqs_widget.set_listening_state(True)
        self.statusBar().showMessage(f"Canlı ses dinleniyor: {freq_mhz:.3f} MHz ({demod_mode})")

    def _on_audio_frame_ready(self, frame: SpectrumFrame) -> None:
        self.shared_state.set_frame(frame)
        self.spectrum_widget.update_frame(frame)
        self.foxhunting_widget.update_spectrum(frame.freqs_mhz, frame.powers_db)

    def _on_audio_pcm_ready(self, pcm: bytes) -> None:
        if self.audio_io is not None and self.audio_sink is not None and pcm:
            if self.audio_sink.bytesFree() >= len(pcm):
                self.audio_io.write(pcm)

    def _on_demod_mode_changed(self, mode: str) -> None:
        if self.audio_worker is not None and self.audio_worker.isRunning():
            self.audio_worker.set_demod_mode(mode)
            self.statusBar().showMessage(f"Demodülasyon modu: {mode}")

    def _on_audio_volume_changed(self, volume: float) -> None:
        if self.audio_sink is not None:
            self.audio_sink.setVolume(volume)

    def _on_audio_error(self, msg: str) -> None:
        self.statusBar().showMessage(msg)
        QMessageBox.warning(self, "Ses Dinleme Hatası", msg)

    def _on_audio_finished(self) -> None:
        if self.sender() is not self.audio_worker:
            return
        self._stop_audio_playback()

    def _stop_audio_playback(self) -> None:
        if self.audio_worker is not None:
            self.audio_worker.stop()
            self.audio_worker.wait(600)
            self.audio_worker = None
        if self.audio_sink is not None:
            self.audio_sink.reset()
            self.audio_sink.stop()
            self.audio_sink.deleteLater()
            self.audio_sink = None
        self.audio_io = None
        self.active_freqs_widget.set_listening_state(False)
        self.spectrum_widget.set_tuned_frequency(self.active_freqs_widget._selected_freq, listening=False)

    def _toggle_freqs_panel(self, visible: bool) -> None:
        self.active_freqs_widget.setVisible(visible)
        self.toggle_freqs_btn.setText("◨ Aktif Frekanslar" if visible else "◨ Frekansları Göster")

    def _mark_frequency(self, freq_mhz: float) -> None:
        self.spectrum_widget.add_marker(freq_mhz, label=f"{freq_mhz:.3f} MHz")
        self.statusBar().showMessage(f"İşaretçi eklendi: {freq_mhz:.3f} MHz")

    def _focus_band_on_frequency(self, freq_mhz: float) -> None:
        freqs = self.spectrum_widget.tracker.freqs_mhz
        if freqs is not None and freqs.size > 1:
            f0, f1 = float(freqs[0]), float(freqs[-1])
            half_bw = max(0.15, min(1.0, (f1 - f0) * 0.04))
            lo = max(f0, freq_mhz - half_bw)
            hi = min(f1, freq_mhz + half_bw)
        else:
            lo = max(1.0, freq_mhz - 0.5)
            hi = min(6000.0, freq_mhz + 0.5)
        if not self.spectrum_widget.region_chk.isChecked():
            self.spectrum_widget.region_chk.setChecked(True)
        self.spectrum_widget.band_region.setRegion((lo, hi))
        self.spectrum_widget.set_tuned_frequency(freq_mhz, listening=False)
        self.statusBar().showMessage(f"Bant A-B odaklandı: {freq_mhz:.3f} MHz ({lo:.2f}–{hi:.2f} MHz)")

    def _focus_iq_on_frequency(self, freq_mhz: float) -> None:
        was_running = self.acq_worker is not None and self.acq_worker.isRunning()
        self._restart_timer.stop()
        self.center_spin.blockSignals(True)
        self.center_spin.setValue(max(1.0, min(6000.0, freq_mhz)))
        self.center_spin.blockSignals(False)

        if self.devices:
            idx = self.mode_combo.findData("iq")
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
            self.statusBar().showMessage(f"IQ FFT odaklandı: {freq_mhz:.3f} MHz")
        else:
            lo = max(1.0, freq_mhz - 1.0)
            hi = min(6000.0, freq_mhz + 1.0)
            self.start_spin.blockSignals(True)
            self.stop_spin.blockSignals(True)
            self.start_spin.setValue(lo)
            self.stop_spin.setValue(hi)
            self.start_spin.blockSignals(False)
            self.stop_spin.blockSignals(False)
            self.statusBar().showMessage(f"Simülasyon dar bant odaklandı: {lo:.2f}–{hi:.2f} MHz")

        self._sync_command_preview()
        self.spectrum_widget.set_tuned_frequency(freq_mhz, listening=False)
        if was_running:
            self.restart_acquisition()
        else:
            self.start_acquisition()

    def _set_workspace_layout(self, mode: str) -> None:
        for key, (act, label) in self._layout_actions.items():
            act.setChecked(key == mode)
            if key == mode:
                self.layout_btn.setText(f"Düzen: {label}")

        if mode == "h":
            self.workspace_splitter.setOrientation(Qt.Orientation.Horizontal)
            self.left_stack.setVisible(True)
            self.script_widget.setVisible(True)
            total = max(self.workspace_splitter.width(), 1000)
            self.workspace_splitter.setSizes([int(total * 0.58), int(total * 0.42)])
        elif mode == "v":
            self.workspace_splitter.setOrientation(Qt.Orientation.Vertical)
            self.left_stack.setVisible(True)
            self.script_widget.setVisible(True)
            total = max(self.workspace_splitter.height(), 700)
            self.workspace_splitter.setSizes([int(total * 0.58), int(total * 0.42)])
        elif mode == "spec":
            self.left_stack.setVisible(True)
            self.script_widget.setVisible(False)
        elif mode == "script":
            self.left_stack.setVisible(False)
            self.script_widget.setVisible(True)

    def current_config(self) -> RFConfig:
        mode = self.mode_combo.currentData() or "sim"
        serial = self.device_combo.currentData()
        return RFConfig(
            mode=mode,
            serial=serial,
            start_mhz=self.start_spin.value(),
            stop_mhz=self.stop_spin.value(),
            bin_width_hz=int(self.bin_combo.currentData() or 100_000),
            center_mhz=self.center_spin.value(),
            sample_rate_mhz=float(self.sr_combo.currentData() or 2.0),
            fft_size=int(self.fft_combo.currentData() or 2048),
            fft_window=str(self.win_combo.currentData() or "hann"),
            lna_gain=self.lna_slider.value() * 8,
            vga_gain=self.vga_slider.value() * 2,
            amp_enabled=self.amp_chk.isChecked(),
        ).sanitized()

    def _apply_config_to_ui(self, cfg: RFConfig) -> None:
        self.start_spin.setValue(cfg.start_mhz)
        self.stop_spin.setValue(cfg.stop_mhz)
        idx = self.bin_combo.findData(cfg.bin_width_hz)
        if idx >= 0:
            self.bin_combo.setCurrentIndex(idx)
        self.center_spin.setValue(cfg.center_mhz)
        sidx = self.sr_combo.findData(cfg.sample_rate_mhz)
        if sidx >= 0:
            self.sr_combo.setCurrentIndex(sidx)
        fidx = self.fft_combo.findData(cfg.fft_size)
        if fidx >= 0:
            self.fft_combo.setCurrentIndex(fidx)
        widx = self.win_combo.findData(cfg.fft_window)
        if widx >= 0:
            self.win_combo.setCurrentIndex(widx)
        self.lna_slider.setValue(cfg.lna_gain // 8)
        self.vga_slider.setValue(cfg.vga_gain // 2)
        self.amp_chk.setChecked(cfg.amp_enabled)
        midx = self.mode_combo.findData(cfg.mode)
        if midx >= 0:
            self.mode_combo.setCurrentIndex(midx)
        self._on_gain_changed()
        self._on_mode_changed()

    def _sync_shared_snapshot(self) -> None:
        cfg = self.current_config()
        running = self.acq_worker is not None and self.acq_worker.isRunning()
        snap = RuntimeSnapshot(
            connected=len(self.devices) > 0,
            running=running,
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
            devices=list(self.devices),
        )
        self.shared_state.update_snapshot(snap)

    def _sync_command_preview(self) -> None:
        cfg = self.current_config()
        if cfg.mode == "sweep":
            self.terminal_widget.set_command(format_command(build_sweep_command(cfg)))
        elif cfg.mode == "iq":
            self.terminal_widget.set_command(format_command(build_iq_command(cfg, output_path="-")))
        else:
            self.terminal_widget.set_command("# Simülasyon Modu (gerçek HackRF olmadan test verisi)")
        self._sync_shared_snapshot()

    def _on_start_freq_changed(self, value: float) -> None:
        if value >= self.stop_spin.value() - 0.5:
            self.stop_spin.blockSignals(True)
            self.stop_spin.setValue(min(6000.0, value + 1.0))
            self.stop_spin.blockSignals(False)
        self._on_setting_changed()

    def _on_stop_freq_changed(self, value: float) -> None:
        if value <= self.start_spin.value() + 0.5:
            self.start_spin.blockSignals(True)
            self.start_spin.setValue(max(1.0, value - 1.0))
            self.start_spin.blockSignals(False)
        self._on_setting_changed()

    def _on_setting_changed(self) -> None:
        self._sync_command_preview()
        if not self._initializing and self.acq_worker is not None and self.acq_worker.isRunning():
            self._restart_timer.start()

    def _apply_live_restart(self) -> None:
        if self.acq_worker is not None and self.acq_worker.isRunning():
            self.restart_acquisition()

    def _on_mode_changed(self) -> None:
        mode = self.mode_combo.currentData()
        self.freq_stack.setCurrentIndex(1 if mode == "iq" else 0)
        self._on_setting_changed()

    def _on_gain_changed(self) -> None:
        self.lna_val.setText(f"{self.lna_slider.value() * 8} dB")
        self.vga_val.setText(f"{self.vga_slider.value() * 2} dB")
        self._on_setting_changed()

    def _apply_band_preset(
        self,
        lo: float,
        hi: float,
        bin_hz: int,
        demod_mode: Optional[str] = None,
        marker_mhz: Optional[float] = None,
        label: str = "",
    ) -> None:
        was_running = self.acq_worker is not None and self.acq_worker.isRunning()
        self._restart_timer.stop()
        if self.mode_combo.currentData() == "iq":
            self.center_spin.blockSignals(True)
            self.center_spin.setValue((lo + hi) / 2.0)
            self.center_spin.blockSignals(False)
        else:
            self.start_spin.blockSignals(True)
            self.stop_spin.blockSignals(True)
            self.bin_combo.blockSignals(True)
            self.start_spin.setValue(lo)
            self.stop_spin.setValue(hi)
            best_i = min(
                range(self.bin_combo.count()),
                key=lambda i: abs(int(self.bin_combo.itemData(i)) - bin_hz),
            )
            self.bin_combo.setCurrentIndex(best_i)
            self.start_spin.blockSignals(False)
            self.stop_spin.blockSignals(False)
            self.bin_combo.blockSignals(False)
        if demod_mode:
            d_idx = self.active_freqs_widget.demod_combo.findText(demod_mode)
            if d_idx >= 0:
                self.active_freqs_widget.demod_combo.setCurrentIndex(d_idx)
        if marker_mhz is not None:
            self.spectrum_widget.clear_markers()
            self.spectrum_widget.add_marker(marker_mhz, label=f"{marker_mhz:g} MHz ({label})")
        if label:
            self.statusBar().showMessage(f"Bant seçildi: {label} ({lo:g}–{hi:g} MHz)")
        self._sync_command_preview()
        if "ADS-B" in label or (abs(lo - 1088.0) < 0.1 and abs(hi - 1092.0) < 0.1):
            self._enter_adsb_mode()
            return
        if self.left_stack.currentWidget() is self.adsb_widget:
            self._exit_adsb_mode()
        if was_running:
            self.restart_acquisition()

    def _enter_adsb_mode(self) -> None:
        self.stop_acquisition()
        self._stop_adsb_worker()
        self.tabs.setCurrentWidget(self.workspace_tab)
        self.left_stack.setCurrentWidget(self.adsb_widget)
        self.adsb_widget.clear_aircraft()
        self.adsb_widget.set_packet_count(0)

        cfg = self.current_config()
        if self.adsb_widget.sim_chk.isChecked():
            cfg = RFConfig(mode="sim")
        worker = ADSBWorker(
            cfg,
            ref_lat=self.adsb_widget.lat_spin.value(),
            ref_lon=self.adsb_widget.lon_spin.value(),
            parent=self,
        )
        worker.aircraft_updated.connect(self.adsb_widget.update_aircraft)
        worker.packet_count_changed.connect(self.adsb_widget.set_packet_count)
        worker.log_message.connect(self.terminal_widget.append_log)
        worker.command_changed.connect(self.terminal_widget.set_command)
        worker.finished_with_error.connect(lambda m: self.statusBar().showMessage(m))
        self.adsb_worker = worker
        worker.start()

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._set_badge("sim" if cfg.mode == "sim" else "ok", "ADS-B 1090 MHz")
        self.statusBar().showMessage("ADS-B 1090 MHz uçuş haritası aktif.")

    def _exit_adsb_mode(self) -> None:
        self._stop_adsb_worker()
        self.left_stack.setCurrentWidget(self.spectrum_widget)
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(self.acq_worker is not None and self.acq_worker.isRunning())
        if self.devices:
            self._set_badge("ok", f"HackRF Bağlı ({len(self.devices)})")
        else:
            self._set_badge("off", "Hazır")

    def _stop_adsb_worker(self) -> None:
        worker = self.adsb_worker
        self.adsb_worker = None
        if worker is not None:
            try:
                worker.aircraft_updated.disconnect(self.adsb_widget.update_aircraft)
            except (RuntimeError, TypeError):
                pass
            if worker.isRunning():
                worker.stop()
                if not worker.wait(700):
                    worker.terminate()
                    worker.wait(200)

    def _on_adsb_ref_changed(self, lat: float, lon: float) -> None:
        if self.adsb_worker is not None and self.adsb_worker.isRunning():
            self.adsb_worker.set_reference(lat, lon)

    def _apply_trace_options(self) -> None:
        k = self.smooth_slider.value()
        self.smooth_val.setText(str(k))
        self.spectrum_widget.set_trace_options(
            show_live=self.chk_live.isChecked(),
            show_max=self.chk_max.isChecked(),
            show_min=self.chk_min.isChecked(),
            show_avg=self.chk_avg.isChecked(),
            auto_peaks=self.chk_peaks.isChecked(),
            peak_threshold_db=float(self.peak_thr_spin.value()),
            smoothing_kernel=k,
        )

    def _refresh_devices(self, silent: bool = False) -> None:
        devices, raw, err = probe_hackrf_devices()
        self.devices = devices
        self.device_combo.blockSignals(True)
        self.device_combo.clear()
        if devices:
            for dev in devices:
                self.device_combo.addItem(dev.display_name, dev.serial or None)
            self.terminal_widget.append_log("sys", f"{len(devices)} HackRF cihazı bulundu.")
            if raw:
                for line in raw.splitlines():
                    self.terminal_widget.append_log("stdout", line)
            self._set_badge("ok", f"HackRF Bağlı ({len(devices)})")
            self.statusBar().showMessage(f"Bağlı cihaz: {devices[0].display_name}")
        else:
            self.device_combo.addItem("Cihaz Yok (Simülasyon)", None)
            if err:
                self.terminal_widget.append_log("warn", err)
            if raw:
                for line in raw.splitlines():
                    self.terminal_widget.append_log("stdout", line)
            if self.mode_combo.currentData() != "sim" and self._initial_cfg.mode == "sim":
                self.mode_combo.setCurrentIndex(self.mode_combo.findData("sim"))
            self._set_badge("sim", "Simülasyon / Cihaz Yok")
            if not silent and err:
                QMessageBox.information(self, "HackRF Tarama", err)
        self.device_combo.blockSignals(False)
        self._sync_shared_snapshot()

    def _set_badge(self, kind: str, text: str) -> None:
        obj = {"ok": "badgeOk", "sim": "badgeSim"}.get(kind, "badgeOff")
        self.conn_badge.setObjectName(obj)
        self.conn_badge.setText(text)
        self.conn_badge.style().unpolish(self.conn_badge)
        self.conn_badge.style().polish(self.conn_badge)

    def start_acquisition(self) -> None:
        if self.left_stack.currentWidget() is self.adsb_widget:
            self._exit_adsb_mode()
        if self.acq_worker is not None and self.acq_worker.isRunning():
            return
        if self.iq_worker is not None and self.iq_worker.isRunning():
            self.terminal_widget.append_log("warn", "Aktif IQ kaydı bitene kadar tarama başlatılamaz.")
            return
        self._restart_timer.stop()
        cfg = self.current_config()
        if cfg.mode in ("sweep", "iq") and not self.devices:
            self.terminal_widget.append_log(
                "warn",
                "Bağlı HackRF görünmüyor; gerçek donanım yoksa 'Simülasyon' modunu seçebilirsiniz.",
            )

        worker = AcquisitionWorker(cfg, parent=self)
        worker.frame_ready.connect(self._on_frame_ready)
        worker.log_message.connect(self.terminal_widget.append_log)
        worker.command_changed.connect(self.terminal_widget.set_command)
        worker.status_changed.connect(self.statusBar().showMessage)
        worker.finished_with_error.connect(self._on_acq_error)
        worker.finished.connect(self._on_acq_finished)
        self.acq_worker = worker
        worker.start()

        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        if cfg.mode == "sim":
            self._set_badge("sim", "Simülasyon Aktif")
        else:
            self._set_badge("ok", f"Aktif ({cfg.mode.upper()})")
        self._sync_shared_snapshot()

    def stop_acquisition(self) -> None:
        self._restart_timer.stop()
        self.foxhunting_widget.stop_audio()
        self._stop_audio_playback()
        self._stop_adsb_worker()
        worker = self.acq_worker
        self.acq_worker = None
        if worker is not None:
            try:
                worker.frame_ready.disconnect(self._on_frame_ready)
                worker.finished.disconnect(self._on_acq_finished)
                worker.finished_with_error.disconnect(self._on_acq_error)
            except (RuntimeError, TypeError):
                pass
            if worker.isRunning():
                worker.stop()
                if not worker.wait(700):
                    worker.terminate()
                    worker.wait(200)
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        if self.devices:
            self._set_badge("ok", f"HackRF Bağlı ({len(self.devices)})")
        else:
            self._set_badge("off", "Durduruldu")
        self._sync_shared_snapshot()

    def restart_acquisition(self) -> None:
        self.stop_acquisition()
        self.start_acquisition()

    def _on_frame_ready(self, frame: SpectrumFrame) -> None:
        self.shared_state.set_frame(frame)
        now = time.monotonic()
        if now - self._last_gui_frame_ts < 0.045:
            return
        self._last_gui_frame_ts = now
        if self.tabs.currentWidget() is self.workspace_tab:
            self.spectrum_widget.update_frame(frame)
            disp_f = self.spectrum_widget.tracker.freqs_mhz
            disp_p = self.spectrum_widget.tracker.live_db
            if disp_f is not None and disp_p is not None:
                band = (
                    self.spectrum_widget.band_region.getRegion()
                    if self.spectrum_widget.region_chk.isChecked()
                    else None
                )
                self.active_freqs_widget.update_spectrum(
                    disp_f,
                    disp_p,
                    threshold_db=float(self.peak_thr_spin.value()),
                    band_bounds=band,
                )
                self.foxhunting_widget.update_spectrum(disp_f, disp_p)
        else:
            self.foxhunting_widget.update_spectrum(frame.freqs_mhz, frame.powers_db)
        if self.chk_trigger.isChecked():
            self._check_auto_trigger()

    def _on_trigger_toggled(self, checked: bool) -> None:
        self.trig_status_lbl.setText("Durum: İzleniyor..." if checked else "Durum: Pasif")

    def _check_auto_trigger(self) -> None:
        freqs = self.spectrum_widget.tracker.freqs_mhz
        powers = self.spectrum_widget.tracker.live_db
        if freqs is None or powers is None or powers.size == 0:
            return

        now = time.monotonic()
        if now - self._last_trigger_ts < float(self.trig_cooldown_spin.value()):
            return

        if self.spectrum_widget.region_chk.isChecked():
            lo, hi = self.spectrum_widget.band_region.getRegion()
            if lo > hi:
                lo, hi = hi, lo
            mask = (freqs >= lo) & (freqs <= hi)
            if not np.any(mask):
                return
            sub_f = freqs[mask]
            sub_p = powers[mask]
        else:
            sub_f = freqs
            sub_p = powers

        idx = int(np.argmax(sub_p))
        peak_db = float(sub_p[idx])
        peak_mhz = float(sub_f[idx])
        thr = float(self.trig_thr_spin.value())
        if peak_db < thr:
            return

        self._last_trigger_ts = now
        captures_dir = self.scripts_dir.parent / "captures"
        captures_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        action = self.trig_action_combo.currentData()
        cfg = self.current_config()

        if action == "iq" and cfg.mode != "sim" and self.iq_worker is None:
            out_iq = captures_dir / f"trig_{stamp}_{peak_mhz:.3f}MHz.iq"
            cap_cfg = RFConfig(
                mode="iq",
                serial=cfg.serial,
                center_mhz=peak_mhz,
                sample_rate_mhz=cfg.sample_rate_mhz,
                lna_gain=cfg.lna_gain,
                vga_gain=cfg.vga_gain,
                amp_enabled=cfg.amp_enabled,
            )
            if self.acq_worker is not None and self.acq_worker.isRunning():
                self.stop_acquisition()
            self._iq_silent = True
            worker = IQCaptureWorker(cap_cfg, out_iq, duration_s=2.0, parent=self)
            worker.finished_capture.connect(self._on_iq_capture_finished)
            self.iq_worker = worker
            worker.start()
            msg = f"Tetik ({peak_mhz:.3f} MHz, {peak_db:.1f} dB) -> IQ kaydı: {out_iq.name}"
        else:
            out_csv = captures_dir / f"trig_{stamp}_{peak_mhz:.3f}MHz.csv"
            export_spectrum_csv(out_csv, freqs, powers, self.spectrum_widget.tracker.max_hold_db)
            msg = f"Tetik ({peak_mhz:.3f} MHz, {peak_db:.1f} dB) -> CSV: {out_csv.name}"

        self.trig_status_lbl.setText(f"Son: {datetime.now().strftime('%H:%M:%S')} | {peak_mhz:.3f} MHz ({peak_db:.1f} dB)")
        self.terminal_widget.append_log("sys", msg)
        self.statusBar().showMessage(msg)

    def _on_acq_error(self, msg: str) -> None:
        if self.sender() is not self.acq_worker:
            return
        self.statusBar().showMessage(msg)
        self._set_badge("off", "Bağlantı Hatası")

    def _on_acq_finished(self) -> None:
        if self.sender() is not self.acq_worker:
            return
        self.acq_worker = None
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self._sync_shared_snapshot()

    def _start_script(self, code: str, file_path: str) -> None:
        if self.script_worker is not None and self.script_worker.isRunning():
            self.script_widget.append_log("warn", "Zaten çalışan bir script var.")
            return
        self._sync_shared_snapshot()
        self.script_worker = ScriptWorker(
            code=code,
            shared_state=self.shared_state,
            script_path=file_path or None,
            parent=self,
        )
        self.script_worker.log_message.connect(self.script_widget.append_log)
        self.script_worker.rf_command.connect(self._handle_script_command)
        self.script_worker.run_finished.connect(self._on_script_finished)
        self.script_widget.set_running(True, "Çalışıyor...")
        self.script_worker.start()

    def _stop_script(self) -> None:
        if self.script_worker is not None and self.script_worker.isRunning():
            self.script_worker.stop()
            self.script_widget.append_log("warn", "Durdurma sinyali gönderildi...")

    def _on_script_finished(self, _ok: bool, summary: str) -> None:
        if self.sender() is not self.script_worker:
            return
        self.script_widget.set_running(False, summary)

    def _handle_script_command(self, name: str, payload: dict) -> None:
        was_running = self.acq_worker is not None and self.acq_worker.isRunning()
        self._restart_timer.stop()
        if name == "set_range":
            self.start_spin.blockSignals(True)
            self.stop_spin.blockSignals(True)
            self.bin_combo.blockSignals(True)
            lo = float(payload["start_mhz"])
            hi = float(payload["stop_mhz"])
            if hi <= lo + 0.5:
                hi = lo + 0.5
            self.start_spin.setValue(max(1.0, min(5999.0, lo)))
            self.stop_spin.setValue(max(2.0, min(6000.0, hi)))
            if "bin_width_hz" in payload:
                bw = int(payload["bin_width_hz"])
                best_i = min(
                    range(self.bin_combo.count()),
                    key=lambda i: abs(int(self.bin_combo.itemData(i)) - bw),
                )
                self.bin_combo.setCurrentIndex(best_i)
            self.start_spin.blockSignals(False)
            self.stop_spin.blockSignals(False)
            self.bin_combo.blockSignals(False)
            self._sync_command_preview()
            if was_running:
                self.restart_acquisition()
        elif name == "set_center":
            self.center_spin.blockSignals(True)
            self.sr_combo.blockSignals(True)
            self.center_spin.setValue(float(payload["center_mhz"]))
            sr = float(payload.get("sample_rate_mhz", 2.0))
            best_i = min(
                range(self.sr_combo.count()),
                key=lambda i: abs(float(self.sr_combo.itemData(i)) - sr),
            )
            self.sr_combo.setCurrentIndex(best_i)
            self.center_spin.blockSignals(False)
            self.sr_combo.blockSignals(False)
            self._sync_command_preview()
            if was_running:
                self.restart_acquisition()
        elif name == "set_gain":
            self.lna_slider.blockSignals(True)
            self.vga_slider.blockSignals(True)
            self.amp_chk.blockSignals(True)
            if "lna_gain" in payload:
                self.lna_slider.setValue(max(0, min(5, int(payload["lna_gain"]) // 8)))
            if "vga_gain" in payload:
                self.vga_slider.setValue(max(0, min(31, int(payload["vga_gain"]) // 2)))
            if "amp_enabled" in payload:
                self.amp_chk.setChecked(bool(payload["amp_enabled"]))
            self.lna_slider.blockSignals(False)
            self.vga_slider.blockSignals(False)
            self.amp_chk.blockSignals(False)
            self.lna_val.setText(f"{self.lna_slider.value() * 8} dB")
            self.vga_val.setText(f"{self.vga_slider.value() * 2} dB")
            self._sync_command_preview()
            if was_running:
                self.restart_acquisition()
        elif name == "set_mode":
            idx = self.mode_combo.findData(payload.get("mode"))
            if idx >= 0:
                self.mode_combo.blockSignals(True)
                self.mode_combo.setCurrentIndex(idx)
                self.mode_combo.blockSignals(False)
                self.freq_stack.setCurrentIndex(1 if payload.get("mode") == "iq" else 0)
            self._sync_command_preview()
            if was_running:
                self.restart_acquisition()
        elif name == "start":
            self.start_acquisition()
        elif name == "stop":
            self.stop_acquisition()
        elif name == "add_marker":
            self.spectrum_widget.add_marker(
                float(payload["freq_mhz"]),
                str(payload.get("label", "")),
                str(payload.get("color", "#ffd166")),
            )
        elif name == "clear_markers":
            self.spectrum_widget.clear_markers()

    def _export_csv_dialog(self) -> None:
        freqs = self.spectrum_widget.tracker.freqs_mhz
        powers = self.spectrum_widget.tracker.live_db
        if freqs is None or powers is None:
            QMessageBox.information(self, "Veri Yok", "Kaydedilecek spektrum verisi bulunamadı.")
            return
        default = str(Path.home() / f"spektrum_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Spektrum CSV Kaydet", default, "CSV (*.csv)")
        if path:
            out = export_spectrum_csv(path, freqs, powers, self.spectrum_widget.tracker.max_hold_db)
            self.terminal_widget.append_log("sys", f"CSV kaydedildi: {out}")

    def _export_json_dialog(self) -> None:
        freqs = self.spectrum_widget.tracker.freqs_mhz
        powers = self.spectrum_widget.tracker.live_db
        if freqs is None or powers is None:
            QMessageBox.information(self, "Veri Yok", "Kaydedilecek spektrum verisi bulunamadı.")
            return
        default = str(Path.home() / f"spektrum_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
        path, _ = QFileDialog.getSaveFileName(self, "Spektrum JSON Kaydet", default, "JSON (*.json)")
        if path:
            cfg = self.current_config()
            out = export_spectrum_json(
                path,
                freqs,
                powers,
                metadata={"mode": cfg.mode, "lna_gain": cfg.lna_gain, "vga_gain": cfg.vga_gain},
            )
            self.terminal_widget.append_log("sys", f"JSON kaydedildi: {out}")

    def _export_png_dialog(self) -> None:
        default = str(Path.home() / f"spektrum_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png")
        path, _ = QFileDialog.getSaveFileName(self, "Ekran Görüntüsü Kaydet", default, "PNG (*.png)")
        if path:
            out = self.spectrum_widget.save_screenshot(path)
            self.terminal_widget.append_log("sys", f"Ekran görüntüsü kaydedildi: {out}")

    def _open_iq_capture_dialog(self, _checked: bool = False, center_override: Optional[float] = None) -> None:
        if self.iq_worker is not None and self.iq_worker.isRunning():
            QMessageBox.information(self, "IQ Kaydı", "Zaten devam eden bir IQ kaydı var.")
            return
        cfg = self.current_config()
        init_center = center_override if center_override is not None else cfg.center_mhz
        dlg = IQCaptureDialog(init_center, cfg.sample_rate_mhz, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        default = str(Path.home() / f"iq_{dlg.freq_spin.value():.2f}MHz.iq")
        file_path, _ = QFileDialog.getSaveFileName(self, "IQ Dosyası Kaydet", default, "IQ Dosyası (*.iq *.cs8);;Tüm (*)")
        if not file_path:
            return

        if self.acq_worker is not None and self.acq_worker.isRunning():
            self.stop_acquisition()

        cap_cfg = RFConfig(
            mode="iq",
            serial=cfg.serial,
            center_mhz=dlg.freq_spin.value(),
            sample_rate_mhz=float(dlg.sr_combo.currentData()),
            lna_gain=cfg.lna_gain,
            vga_gain=cfg.vga_gain,
            amp_enabled=cfg.amp_enabled,
        )
        duration = dlg.dur_spin.value()
        self.terminal_widget.append_log(
            "info",
            f"IQ kaydı başlatılıyor: {cap_cfg.center_mhz:.3f} MHz, {cap_cfg.sample_rate_mhz:g} MSPS, {duration:.1f} sn -> {file_path}",
        )
        self.statusBar().showMessage(f"IQ kaydı devam ediyor ({duration:.1f} sn)...")
        self.start_btn.setEnabled(False)
        self._set_badge("ok", "IQ Kaydediliyor...")

        self._iq_silent = False
        worker = IQCaptureWorker(cap_cfg, file_path, duration_s=duration, parent=self)
        worker.finished_capture.connect(self._on_iq_capture_finished)
        self.iq_worker = worker
        worker.start()

    def _on_iq_capture_finished(self, ok: bool, msg: str) -> None:
        silent = self._iq_silent
        self._iq_silent = False
        self.iq_worker = None
        self.start_btn.setEnabled(True)
        self.terminal_widget.append_log("sys" if ok else "error", msg)
        self.statusBar().showMessage(msg)
        if self.devices:
            self._set_badge("ok", f"HackRF Bağlı ({len(self.devices)})")
        else:
            self._set_badge("off", "Hazır")
        if not silent:
            if ok:
                QMessageBox.information(self, "IQ Kaydı Tamamlandı", msg)
            else:
                QMessageBox.warning(self, "IQ Kaydı Hatası", msg)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            "RF Tool v1.0 Hakkında",
            "<h3>RF Tool v1.0 — HackRF Spektrum Analizörü & Script Stüdyosu</h3>"
            "<p>Windows ve Linux ortamlarında HackRF (<code>hackrf_info</code>, "
            "<code>hackrf_sweep</code>, <code>hackrf_transfer</code>) bağlantısı kurup "
            "canlı spektrum + waterfall analizi ve Python otomasyon scriptleri çalıştırmak "
            "için geliştirilmiş masaüstü aracıdır.</p>"
            "<p><b>Not:</b> Yalnızca alım (RX), spektrum izleme ve analiz amaçlıdır.</p>",
        )

    def closeEvent(self, event) -> None:
        self._restart_timer.stop()
        self._stop_script()
        if self.script_worker is not None and self.script_worker.isRunning():
            self.script_worker.wait(1500)
        if self.iq_worker is not None and self.iq_worker.isRunning():
            self.iq_worker.stop()
            self.iq_worker.wait(2000)
        self._stop_audio_playback()
        self._stop_adsb_worker()
        self.foxhunting_widget.stop_audio()
        self.stop_acquisition()
        super().closeEvent(event)
