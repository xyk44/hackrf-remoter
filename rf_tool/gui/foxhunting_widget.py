from __future__ import annotations

import csv
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QIODevice, Qt, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.dsp import estimate_noise_floor


def _db_to_s_meter(db: float) -> str:
    if db <= -73.0:
        s_val = int(round(max(1.0, min(9.0, 9.0 + (db + 73.0) / 5.5))))
        return f"S{s_val}"
    over = int(round(db + 73.0))
    return f"S9+{over} dB"


class FoxhuntingWidget(QWidget):

    HISTORY_LEN = 180
    AUDIO_RATE = 48_000

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._times: deque[float] = deque(maxlen=self.HISTORY_LEN)
        self._rssi_hist: deque[float] = deque(maxlen=self.HISTORY_LEN)
        self._t0 = time.monotonic()

        self._last_rssi: Optional[float] = None
        self._last_snr: Optional[float] = None
        self._peak_rssi: Optional[float] = None

        self._audio_sink: Optional[QAudioSink] = None
        self._audio_io: Optional[QIODevice] = None
        self._beep_timer = QTimer(self)
        self._beep_timer.timeout.connect(self._on_beep_tick)
        self._last_beep_ts: float = 0.0
        self._last_ui_ts: float = 0.0

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        top_box = QGroupBox("Hedef Frekans && Akustik Geiger Takibi")
        top_layout = QHBoxLayout(top_box)
        top_layout.setSpacing(8)

        top_layout.addWidget(QLabel("Hedef (MHz):"))
        self.target_spin = QDoubleSpinBox()
        self.target_spin.setRange(1.0, 6000.0)
        self.target_spin.setDecimals(3)
        self.target_spin.setValue(433.920)
        self.target_spin.setSingleStep(0.025)
        self.target_spin.valueChanged.connect(lambda _v: self.reset_peak())
        top_layout.addWidget(self.target_spin)

        top_layout.addWidget(QLabel("Kanal (±kHz):"))
        self.bw_spin = QSpinBox()
        self.bw_spin.setRange(10, 2000)
        self.bw_spin.setValue(100)
        self.bw_spin.setSuffix(" kHz")
        top_layout.addWidget(self.bw_spin)

        top_layout.addWidget(QLabel("Squelch:"))
        self.squelch_spin = QSpinBox()
        self.squelch_spin.setRange(-120, 40)
        self.squelch_spin.setValue(-80)
        self.squelch_spin.setSuffix(" dB")
        self.squelch_spin.valueChanged.connect(self._update_squelch_line)
        top_layout.addWidget(self.squelch_spin)

        self.beep_chk = QCheckBox("🔊 Akustik Bip")
        self.beep_chk.setToolTip("Sinyal güçlendikçe hızlanan ve tizleşen Geiger bip sesi üretir")
        self.beep_chk.toggled.connect(self._toggle_beep)
        top_layout.addWidget(self.beep_chk)

        top_layout.addStretch(1)
        self.reset_btn = QPushButton("Tepeyi Sıfırla")
        self.reset_btn.clicked.connect(self.reset_peak)
        top_layout.addWidget(self.reset_btn)
        root.addWidget(top_box)

        meter_box = QGroupBox("Anlık Sinyal Gücü (RSSI)")
        meter_grid = QGridLayout(meter_box)
        meter_grid.setSpacing(6)

        self.rssi_big_lbl = QLabel("— dB")
        self.rssi_big_lbl.setStyleSheet("color: #38bdf8; font-size: 26px; font-weight: 800;")
        self.smeter_lbl = QLabel("S0")
        self.smeter_lbl.setStyleSheet("color: #4ade80; font-size: 22px; font-weight: 700;")
        self.peak_lbl = QLabel("Tepe: — dB")
        self.peak_lbl.setStyleSheet("color: #facc15; font-size: 14px; font-weight: 600;")
        self.snr_lbl = QLabel("SNR: — dB")
        self.snr_lbl.setStyleSheet("color: #cbd5e1; font-size: 14px;")

        self.rssi_bar = QProgressBar()
        self.rssi_bar.setRange(0, 100)
        self.rssi_bar.setValue(0)
        self.rssi_bar.setTextVisible(False)
        self.rssi_bar.setFixedHeight(20)
        self.rssi_bar.setStyleSheet(
            "QProgressBar { background: #0d1218; border: 1px solid #263345; border-radius: 4px; }"
            "QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0ea5e9, stop:0.6 #22c55e, stop:1 #facc15); border-radius: 3px; }"
        )

        meter_grid.addWidget(self.rssi_big_lbl, 0, 0)
        meter_grid.addWidget(self.smeter_lbl, 0, 1)
        meter_grid.addWidget(self.peak_lbl, 0, 2)
        meter_grid.addWidget(self.snr_lbl, 0, 3)
        meter_grid.addWidget(self.rssi_bar, 1, 0, 1, 4)
        root.addWidget(meter_box)

        self.plot = pg.PlotWidget()
        self.plot.showGrid(x=True, y=True, alpha=0.22)
        self.plot.setLabel("left", "Güç", units="dB")
        self.plot.setLabel("bottom", "Zaman", units="sn")
        self.plot.setYRange(-115, -15)
        self.plot.getPlotItem().setMenuEnabled(False)

        self.rssi_curve = self.plot.plot(pen=pg.mkPen("#38bdf8", width=2.0), name="RSSI")
        self.squelch_line = pg.InfiniteLine(
            pos=-80.0,
            angle=0,
            movable=False,
            pen=pg.mkPen("#f87171", width=1.2, style=Qt.PenStyle.DashLine),
        )
        self.peak_line = pg.InfiniteLine(
            pos=-110.0,
            angle=0,
            movable=False,
            pen=pg.mkPen("#facc15", width=1.1, style=Qt.PenStyle.DotLine),
        )
        self.peak_line.setVisible(False)
        self.plot.addItem(self.squelch_line)
        self.plot.addItem(self.peak_line)
        root.addWidget(self.plot, 2)

        log_box = QGroupBox("Kerteriz && Ölçüm Noktaları")
        log_layout = QVBoxLayout(log_box)
        log_layout.setSpacing(6)

        add_row = QHBoxLayout()
        add_row.addWidget(QLabel("Açı (°):"))
        self.bearing_spin = QSpinBox()
        self.bearing_spin.setRange(0, 359)
        self.bearing_spin.setSuffix("°")
        add_row.addWidget(self.bearing_spin)

        add_row.addWidget(QLabel("Konum / Not:"))
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("Örn: Tepe noktası, Kuzey yönü...")
        add_row.addWidget(self.note_edit, 1)

        self.add_pt_btn = QPushButton("Nokta Kaydet")
        self.add_pt_btn.clicked.connect(self._add_bearing_point)
        self.export_btn = QPushButton("CSV Kaydet")
        self.export_btn.clicked.connect(self._export_bearings_csv)
        self.clear_pts_btn = QPushButton("Temizle")
        self.clear_pts_btn.clicked.connect(lambda: self.bearing_table.setRowCount(0))
        add_row.addWidget(self.add_pt_btn)
        add_row.addWidget(self.export_btn)
        add_row.addWidget(self.clear_pts_btn)
        log_layout.addLayout(add_row)

        self.bearing_table = QTableWidget(0, 5)
        self.bearing_table.setHorizontalHeaderLabels(["Saat", "Hedef (MHz)", "Açı", "RSSI (dB)", "Not"])
        self.bearing_table.verticalHeader().setVisible(False)
        hdr = self.bearing_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.bearing_table.setMaximumHeight(160)
        log_layout.addWidget(self.bearing_table)
        root.addWidget(log_box, 1)

    def set_target_frequency(self, freq_mhz: float) -> None:
        self.target_spin.setValue(freq_mhz)
        self.reset_peak()

    def reset_peak(self) -> None:
        self._peak_rssi = None
        self.peak_lbl.setText("Tepe: — dB")
        self.peak_line.setVisible(False)
        self._times.clear()
        self._rssi_hist.clear()
        self.rssi_curve.clear()

    def _update_squelch_line(self, val: int) -> None:
        self.squelch_line.setPos(float(val))

    def update_spectrum(self, freqs_mhz: np.ndarray, powers_db: np.ndarray) -> None:
        if freqs_mhz.size < 2 or powers_db.size != freqs_mhz.size:
            return
        target = self.target_spin.value()
        half_bw_mhz = float(self.bw_spin.value()) / 1000.0

        lo = target - half_bw_mhz
        hi = target + half_bw_mhz
        mask = (freqs_mhz >= lo) & (freqs_mhz <= hi)
        if not np.any(mask):
            self.rssi_big_lbl.setText("Aralık Dışı")
            self.smeter_lbl.setText("—")
            self._last_rssi = None
            return

        rssi = float(np.max(powers_db[mask]))
        noise = estimate_noise_floor(powers_db)
        snr = rssi - noise

        self._last_rssi = rssi
        self._last_snr = snr
        if self._peak_rssi is None or rssi > self._peak_rssi:
            self._peak_rssi = rssi

        now = time.monotonic()
        if not self.isVisible() or (now - self._last_ui_ts < 0.10):
            return
        self._last_ui_ts = now

        if self._peak_rssi is not None:
            self.peak_lbl.setText(f"Tepe: {self._peak_rssi:.1f} dB")
            self.peak_line.setPos(self._peak_rssi)
            self.peak_line.setVisible(True)

        self.rssi_big_lbl.setText(f"{rssi:.1f} dB")
        self.smeter_lbl.setText(_db_to_s_meter(rssi))
        self.snr_lbl.setText(f"SNR: {snr:.1f} dB")

        pct = int(max(0.0, min(100.0, (rssi + 115.0) / 95.0 * 100.0)))
        self.rssi_bar.setValue(pct)

        t_rel = now - self._t0
        self._times.append(t_rel)
        self._rssi_hist.append(rssi)
        self.rssi_curve.setData(np.array(self._times), np.array(self._rssi_hist))

    def _toggle_beep(self, enabled: bool) -> None:
        if not enabled:
            self.stop_audio()
            return
        dev = QMediaDevices.defaultAudioOutput()
        if dev.isNull():
            self.beep_chk.setChecked(False)
            return
        fmt = QAudioFormat()
        fmt.setSampleRate(self.AUDIO_RATE)
        fmt.setChannelCount(1)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self._audio_sink = QAudioSink(dev, fmt, self)
        self._audio_sink.setBufferSize(self.AUDIO_RATE * 2 // 4)
        self._audio_sink.setVolume(0.6)
        self._audio_io = self._audio_sink.start()
        self._last_beep_ts = 0.0
        self._beep_timer.start(80)

    def _on_beep_tick(self) -> None:
        if self._audio_io is None or self._audio_sink is None or self._last_rssi is None:
            return
        sq = float(self.squelch_spin.value())
        if self._last_rssi < sq:
            return

        strength = min(1.0, max(0.0, (self._last_rssi - sq) / 45.0))
        interval_s = 0.80 - strength * 0.69
        now = time.monotonic()
        if now - self._last_beep_ts < interval_s:
            return

        tone_hz = 500.0 + strength * 1100.0
        dur_samples = int(self.AUDIO_RATE * 0.035)
        raw_len = dur_samples * 2
        if self._audio_sink.bytesFree() < raw_len:
            return

        self._last_beep_ts = now
        t = np.arange(dur_samples, dtype=np.float64) / self.AUDIO_RATE
        env = np.hanning(dur_samples)
        pcm = np.clip(0.45 * env * np.sin(2.0 * np.pi * tone_hz * t) * 32767.0, -32767.0, 32767.0).astype(np.int16)
        self._audio_io.write(pcm.tobytes())

    def stop_audio(self) -> None:
        self._beep_timer.stop()
        if self._audio_sink is not None:
            self._audio_sink.reset()
            self._audio_sink.stop()
            self._audio_sink.deleteLater()
            self._audio_sink = None
        self._audio_io = None
        if self.beep_chk.isChecked():
            self.beep_chk.blockSignals(True)
            self.beep_chk.setChecked(False)
            self.beep_chk.blockSignals(False)

    def _add_bearing_point(self) -> None:
        row = self.bearing_table.rowCount()
        self.bearing_table.insertRow(row)
        now_str = datetime.now().strftime("%H:%M:%S")
        rssi_str = f"{self._last_rssi:.1f}" if self._last_rssi is not None else "—"
        vals = [
            now_str,
            f"{self.target_spin.value():.3f}",
            f"{self.bearing_spin.value()}°",
            rssi_str,
            self.note_edit.text().strip(),
        ]
        for col, text in enumerate(vals):
            self.bearing_table.setItem(row, col, QTableWidgetItem(text))
        self.bearing_table.scrollToBottom()

    def _export_bearings_csv(self) -> None:
        if self.bearing_table.rowCount() == 0:
            return
        default = str(Path.home() / f"foxhunt_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv")
        path, _ = QFileDialog.getSaveFileName(self, "Kerteriz CSV Kaydet", default, "CSV (*.csv);;Tüm (*)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["saat", "hedef_mhz", "aci", "rssi_db", "not"])
            for r in range(self.bearing_table.rowCount()):
                w.writerow([
                    self.bearing_table.item(r, c).text() if self.bearing_table.item(r, c) else ""
                    for c in range(5)
                ])
