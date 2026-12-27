from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSlider,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from backend.dsp import find_peaks


@dataclass
class _FreqEntry:
    freq_mhz: float
    live_db: float
    max_db: float
    hits: int
    last_seen: float


class ActiveFreqsWidget(QWidget):

    mark_requested = Signal(float)
    focus_band_requested = Signal(float)
    focus_iq_requested = Signal(float)
    capture_iq_requested = Signal(float)
    foxhunt_requested = Signal(float)
    frequency_selected = Signal(object)
    listen_toggled = Signal(bool, float, str)
    demod_mode_changed = Signal(str)
    volume_changed = Signal(float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedWidth(262)
        self._entries: Dict[float, _FreqEntry] = {}
        self._last_ui_update: float = 0.0
        self._selected_freq: Optional[float] = None
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        hdr = QHBoxLayout()
        title = QLabel("Aktif Frekanslar")
        title.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 13px;")
        self.count_lbl = QLabel("0")
        self.count_lbl.setObjectName("badgeOff")
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(self.count_lbl)
        root.addLayout(hdr)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(4)
        self.band_only_chk = QCheckBox("Sadece Bant A-B")
        self.band_only_chk.setToolTip("Açıkken yalnızca Bant Bölgesi (A-B) içindeki aktif frekansları listeler")
        self.freeze_chk = QCheckBox("Dondur")
        self.freeze_chk.setToolTip("Seçim yaparken listenin güncellenmesini duraklatır")
        self.clear_btn = QPushButton("Temizle")
        self.clear_btn.setFixedHeight(24)
        self.clear_btn.clicked.connect(self.clear_entries)
        ctrl_row.addWidget(self.band_only_chk)
        ctrl_row.addWidget(self.freeze_chk)
        ctrl_row.addStretch(1)
        ctrl_row.addWidget(self.clear_btn)
        root.addLayout(ctrl_row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["MHz", "Canlı", "Max", "Gör"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        self.table.itemSelectionChanged.connect(self._on_selection_changed)
        self.table.cellDoubleClicked.connect(self._on_double_clicked)
        root.addWidget(self.table, 1)

        self.sel_lbl = QLabel("Seçili: — (çift tıkla: Bant A-B)")
        self.sel_lbl.setStyleSheet("color: #93a4b7; font-size: 11px;")
        self.sel_lbl.setWordWrap(True)
        root.addWidget(self.sel_lbl)

        act_grid = QGridLayout()
        act_grid.setSpacing(4)
        self.btn_mark = QPushButton("İşaretle")
        self.btn_mark.setToolTip("Seçili frekansa grafikte işaretçi ekler")
        self.btn_band = QPushButton("Bant A-B")
        self.btn_band.setToolTip("Bant Bölgesini (A-B) seçili frekans etrafına taşır")
        self.btn_iq = QPushButton("IQ Odakla")
        self.btn_iq.setToolTip("Seçili frekansa odaklanır (HackRF varsa IQ FFT, simülasyonda dar tarama)")
        self.btn_cap = QPushButton("Ham I/Q Al...")
        self.btn_cap.setToolTip("Seçili frekans için Ham I/Q kaydı başlatır")
        self.btn_foxhunt = QPushButton("🦊 Foxhunt")
        self.btn_foxhunt.setToolTip("Seçili frekansı Foxhunting (Sinyal Avı) sekmesine gönderir")

        self.btn_mark.clicked.connect(lambda: self._emit_selected(self.mark_requested))
        self.btn_band.clicked.connect(lambda: self._emit_selected(self.focus_band_requested))
        self.btn_iq.clicked.connect(lambda: self._emit_selected(self.focus_iq_requested))
        self.btn_cap.clicked.connect(lambda: self._emit_selected(self.capture_iq_requested))
        self.btn_foxhunt.clicked.connect(lambda: self._emit_selected(self.foxhunt_requested))

        act_grid.addWidget(self.btn_mark, 0, 0)
        act_grid.addWidget(self.btn_band, 0, 1)
        act_grid.addWidget(self.btn_iq, 1, 0)
        act_grid.addWidget(self.btn_cap, 1, 1)
        act_grid.addWidget(self.btn_foxhunt, 2, 0, 1, 2)
        root.addLayout(act_grid)

        audio_row = QHBoxLayout()
        audio_row.setSpacing(4)
        self.demod_combo = QComboBox()
        self.demod_combo.addItems(["NFM", "WFM", "AM"])
        self.demod_combo.setToolTip("Demodülasyon tipi (NFM: Telsiz, WFM: FM Radyo, AM: Airband/Genlik)")
        self.demod_combo.currentTextChanged.connect(self.demod_mode_changed.emit)

        self.btn_listen = QPushButton("🔊 Dinle")
        self.btn_listen.setCheckable(True)
        self.btn_listen.setToolTip("Seçili frekansı ses olarak canlı dinle")
        self.btn_listen.toggled.connect(self._on_listen_toggled)

        audio_row.addWidget(self.demod_combo)
        audio_row.addWidget(self.btn_listen, 1)
        root.addLayout(audio_row)

        vol_row = QHBoxLayout()
        vol_row.setSpacing(4)
        vol_row.addWidget(QLabel("Ses:"))
        self.vol_slider = QSlider(Qt.Orientation.Horizontal)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(70)
        self.vol_val = QLabel("%70")
        self.vol_val.setFixedWidth(34)
        self.vol_slider.valueChanged.connect(self._on_volume_changed)
        vol_row.addWidget(self.vol_slider, 1)
        vol_row.addWidget(self.vol_val)
        root.addLayout(vol_row)

        self._set_actions_enabled(False)

    def _set_actions_enabled(self, enabled: bool) -> None:
        for btn in (self.btn_mark, self.btn_band, self.btn_iq, self.btn_cap, self.btn_foxhunt):
            btn.setEnabled(enabled)
        self.btn_listen.setEnabled(enabled or self.btn_listen.isChecked())

    def _on_listen_toggled(self, checked: bool) -> None:
        if checked and self._selected_freq is None:
            self.btn_listen.blockSignals(True)
            self.btn_listen.setChecked(False)
            self.btn_listen.blockSignals(False)
            return
        self.btn_listen.setText("⏹ Sustur" if checked else "🔊 Dinle")
        freq = self._selected_freq if self._selected_freq is not None else 0.0
        self.listen_toggled.emit(checked, freq, self.demod_combo.currentText())

    def _on_volume_changed(self, value: int) -> None:
        self.vol_val.setText(f"%{value}")
        self.volume_changed.emit(float(value) / 100.0)

    def set_listening_state(self, active: bool) -> None:
        self.btn_listen.blockSignals(True)
        self.btn_listen.setChecked(active)
        self.btn_listen.setText("⏹ Sustur" if active else "🔊 Dinle")
        self.btn_listen.blockSignals(False)
        self.btn_listen.setEnabled(active or (self._selected_freq is not None))

    def _emit_selected(self, sig: Signal) -> None:
        if self._selected_freq is not None:
            sig.emit(self._selected_freq)

    def _on_selection_changed(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            self._selected_freq = None
            self.sel_lbl.setText("Seçili: — (çift tıkla: Bant A-B)")
            self._set_actions_enabled(False)
            self.frequency_selected.emit(None)
            return
        item = self.table.item(rows[0].row(), 0)
        val = item.data(Qt.ItemDataRole.UserRole) if item else None
        if val is None:
            return
        self._selected_freq = float(val)
        entry = self._entries.get(self._selected_freq)
        if entry:
            self.sel_lbl.setText(
                f"Seçili: {entry.freq_mhz:.3f} MHz (Canlı {entry.live_db:.1f} / Max {entry.max_db:.1f} dB)"
            )
        else:
            self.sel_lbl.setText(f"Seçili: {self._selected_freq:.3f} MHz")
        self._set_actions_enabled(True)
        self.frequency_selected.emit(self._selected_freq)

    def _on_double_clicked(self, row: int, _col: int) -> None:
        item = self.table.item(row, 0)
        val = item.data(Qt.ItemDataRole.UserRole) if item else None
        if val is not None:
            f = float(val)
            self.mark_requested.emit(f)
            self.focus_band_requested.emit(f)

    def clear_entries(self) -> None:
        self._entries.clear()
        self._selected_freq = None
        self.table.setRowCount(0)
        self.count_lbl.setText("0")
        self.sel_lbl.setText("Seçili: — (çift tıkla: Bant A-B)")
        self._set_actions_enabled(False)

    def update_spectrum(
        self,
        freqs_mhz: np.ndarray,
        powers_db: np.ndarray,
        threshold_db: float,
        band_bounds: Optional[tuple] = None,
    ) -> None:
        if self.freeze_chk.isChecked():
            return
        if freqs_mhz.size < 3 or powers_db.size != freqs_mhz.size:
            return

        now = time.monotonic()
        if self.band_only_chk.isChecked() and band_bounds is not None:
            lo, hi = band_bounds
            if lo > hi:
                lo, hi = hi, lo
            mask = (freqs_mhz >= lo) & (freqs_mhz <= hi)
            if not np.any(mask):
                return
            sub_f = freqs_mhz[mask]
            sub_p = powers_db[mask]
        else:
            sub_f = freqs_mhz
            sub_p = powers_db

        span = max(float(sub_f[-1] - sub_f[0]), 0.1)
        min_sep = max(0.03, span * 0.015)
        peaks = find_peaks(sub_f, sub_p, threshold_db=threshold_db, max_peaks=20, min_sep_mhz=min_sep)

        merge_tol = max(0.05, min_sep * 0.75)
        for p in peaks:
            matched_key: Optional[float] = None
            for k in self._entries:
                if abs(k - p.freq_mhz) <= merge_tol:
                    matched_key = k
                    break
            if matched_key is not None:
                e = self._entries[matched_key]
                e.live_db = p.power_db
                e.max_db = max(e.max_db, p.power_db)
                e.hits += 1
                e.last_seen = now
            else:
                key = round(p.freq_mhz, 3)
                self._entries[key] = _FreqEntry(
                    freq_mhz=p.freq_mhz,
                    live_db=p.power_db,
                    max_db=p.power_db,
                    hits=1,
                    last_seen=now,
                )

        if len(self._entries) > 150:
            weakest = sorted(self._entries.items(), key=lambda kv: (kv[1].last_seen, kv[1].max_db))
            for k, _v in weakest[: len(self._entries) - 150]:
                if k != self._selected_freq:
                    del self._entries[k]

        if now - self._last_ui_update < 0.25:
            return
        self._last_ui_update = now
        self._refresh_table()

    def _refresh_table(self) -> None:
        sorted_items: List[_FreqEntry] = sorted(
            self._entries.values(),
            key=lambda e: (e.max_db, e.hits),
            reverse=True,
        )[:40]

        prev_sel = self._selected_freq
        self.table.blockSignals(True)
        self.table.setRowCount(len(sorted_items))
        new_sel_row = -1

        for row, entry in enumerate(sorted_items):
            key = round(entry.freq_mhz, 3)
            for k, v in self._entries.items():
                if v is entry:
                    key = k
                    break

            f_item = QTableWidgetItem(f"{entry.freq_mhz:.3f}")
            f_item.setData(Qt.ItemDataRole.UserRole, key)
            l_item = QTableWidgetItem(f"{entry.live_db:.1f}")
            m_item = QTableWidgetItem(f"{entry.max_db:.1f}")
            h_item = QTableWidgetItem(str(entry.hits))

            l_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            m_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            h_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(row, 0, f_item)
            self.table.setItem(row, 1, l_item)
            self.table.setItem(row, 2, m_item)
            self.table.setItem(row, 3, h_item)

            if prev_sel is not None and abs(key - prev_sel) < 1e-4:
                new_sel_row = row

        if new_sel_row >= 0:
            self.table.selectRow(new_sel_row)
        self.table.blockSignals(False)
        self.count_lbl.setText(str(len(sorted_items)))
