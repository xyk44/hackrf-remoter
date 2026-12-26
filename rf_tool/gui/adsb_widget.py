from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


class ADSBWidget(QWidget):
    back_to_spectrum_requested = Signal()
    reference_changed = Signal(float, float)
    sim_toggled = Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._aircraft_cache: Dict[str, dict] = {}
        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 4)
        root.setSpacing(6)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        title = QLabel("ADS-B 1090 MHz Uçuş Bilgileri")
        title.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 13px;")
        bar.addWidget(title)

        self.count_lbl = QLabel("0 Uçak")
        self.count_lbl.setObjectName("badgeOk")
        bar.addWidget(self.count_lbl)

        self.pkt_lbl = QLabel("Paket: 0")
        self.pkt_lbl.setStyleSheet("color: #93a4b7; font-size: 11px;")
        bar.addWidget(self.pkt_lbl)

        self.sim_chk = QCheckBox("Simülasyon")
        self.sim_chk.setToolTip("Örnek uçuşlarla tabloyu test et")
        self.sim_chk.toggled.connect(self.sim_toggled.emit)
        bar.addWidget(self.sim_chk)

        bar.addWidget(QLabel("Enlem:"))
        self.lat_spin = QDoubleSpinBox()
        self.lat_spin.setRange(-85.0, 85.0)
        self.lat_spin.setDecimals(4)
        self.lat_spin.setValue(41.0100)
        self.lat_spin.valueChanged.connect(self._on_ref_changed)
        bar.addWidget(self.lat_spin)

        bar.addWidget(QLabel("Boylam:"))
        self.lon_spin = QDoubleSpinBox()
        self.lon_spin.setRange(-180.0, 180.0)
        self.lon_spin.setDecimals(4)
        self.lon_spin.setValue(28.9800)
        self.lon_spin.valueChanged.connect(self._on_ref_changed)
        bar.addWidget(self.lon_spin)

        bar.addStretch(1)
        self.back_btn = QPushButton("Spektrum'a Dön")
        self.back_btn.clicked.connect(self.back_to_spectrum_requested.emit)
        bar.addWidget(self.back_btn)
        root.addLayout(bar)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels([
            "ICAO", "Çağrı", "İrtifa (ft)", "Hız (kt)", "Yön (°)", "Enlem", "Boylam", "Son Görülme"
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        hdr = self.table.horizontalHeader()
        for col in range(8):
            hdr.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        root.addWidget(self.table, 1)

    def set_packet_count(self, count: int) -> None:
        self.pkt_lbl.setText(f"Paket: {count}")

    def _on_ref_changed(self) -> None:
        self.reference_changed.emit(self.lat_spin.value(), self.lon_spin.value())

    def update_aircraft(self, aircraft_list: List[dict]) -> None:
        self._aircraft_cache = {a["icao"]: a for a in aircraft_list}
        self.count_lbl.setText(f"{len(aircraft_list)} Uçak")

        self.table.blockSignals(True)
        self.table.setRowCount(len(aircraft_list))
        for row, a in enumerate(aircraft_list):
            ts = datetime.fromtimestamp(a["last_seen"]).strftime("%H:%M:%S") if a.get("last_seen") else "—"
            vals = [
                a["icao"],
                a.get("callsign", "—"),
                str(a["altitude_ft"]) if a.get("altitude_ft") is not None else "—",
                str(a["speed_kt"]) if a.get("speed_kt") is not None else "—",
                f"{a['heading_deg']}°" if a.get("heading_deg") is not None else "—",
                f"{a['lat']:.4f}" if a.get("lat") is not None else "—",
                f"{a['lon']:.4f}" if a.get("lon") is not None else "—",
                ts,
            ]
            for col, text in enumerate(vals):
                it = QTableWidgetItem(text)
                if col in (2, 3, 4, 5, 6, 7):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.table.setItem(row, col, it)
        self.table.blockSignals(False)

    def clear_aircraft(self) -> None:
        self._aircraft_cache.clear()
        self.table.setRowCount(0)
        self.count_lbl.setText("0 Uçak")
