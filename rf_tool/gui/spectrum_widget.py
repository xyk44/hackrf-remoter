"""Etkileşimli Spektrum Analizörü ve Waterfall (Şelale) görünümü."""

from __future__ import annotations

import time
from collections import deque
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt, QRectF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from backend.dsp import (
    TraceTracker,
    estimate_noise_floor,
    find_peaks,
    measure_band,
    resample_to_width,
    smooth_trace,
)
from backend.models import Marker, SpectrumFrame
from .colormaps import COLORMAPS, get_colormap


class SpectrumWidget(QWidget):
    """Gerçek zamanlı spektrum grafiği + senkronize waterfall spektrogramı."""

    WF_WIDTH = 512
    WF_HISTORY = 160

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        pg.setConfigOptions(antialias=True, background="#0d1218", foreground="#cbd5e1")

        self.tracker = TraceTracker(ema_alpha=0.2)
        self._wf_data = np.full((self.WF_HISTORY, self.WF_WIDTH), -100.0, dtype=np.float32)
        self._wf_freq_range: Optional[tuple] = None
        self._frame_times: deque[float] = deque(maxlen=30)

        # Görüntüleme seçenekleri
        self.show_live = True
        self.show_max = True
        self.show_min = False
        self.show_avg = False
        self.auto_peaks = True
        self.peak_threshold_db = -62.0
        self.smoothing_kernel = 1

        # Script işaretçileri
        self._marker_items: List[pg.InfiniteLine] = []
        self._marker_labels: List[pg.TextItem] = []
        self._peak_labels: List[pg.TextItem] = []
        self._markers: List[Marker] = []

        self._build_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 4)
        root.setSpacing(5)

        # Üst mini araç çubuğu (iki kompakt satır - dar bölünmüş pencerede taşmaz)
        bar = QHBoxLayout()
        bar.setSpacing(6)

        bar.addWidget(QLabel("Harita:"))
        self.cmap_combo = QComboBox()
        self.cmap_combo.addItems(list(COLORMAPS.keys()))
        self.cmap_combo.currentTextChanged.connect(self._apply_colormap)
        bar.addWidget(self.cmap_combo)

        bar.addWidget(QLabel("Min:"))
        self.min_db_slider = QSlider(Qt.Orientation.Horizontal)
        self.min_db_slider.setRange(-130, -20)
        self.min_db_slider.setValue(-105)
        self.min_db_slider.setFixedWidth(68)
        self.min_db_val = QLabel("-105")
        self.min_db_val.setFixedWidth(36)
        self.min_db_slider.valueChanged.connect(self._on_levels_changed)
        bar.addWidget(self.min_db_slider)
        bar.addWidget(self.min_db_val)

        bar.addWidget(QLabel("Max:"))
        self.max_db_slider = QSlider(Qt.Orientation.Horizontal)
        self.max_db_slider.setRange(-80, 10)
        self.max_db_slider.setValue(-25)
        self.max_db_slider.setFixedWidth(68)
        self.max_db_val = QLabel("-25")
        self.max_db_val.setFixedWidth(32)
        self.max_db_slider.valueChanged.connect(self._on_levels_changed)
        bar.addWidget(self.max_db_slider)
        bar.addWidget(self.max_db_val)

        bar.addStretch(1)
        self.autoscale_btn = QPushButton("Oto dB")
        self.autoscale_btn.setToolTip("Dikey ekseni ve şelale renk aralığını canlı sinyale göre ayarla")
        self.autoscale_btn.clicked.connect(self.auto_scale_db)
        bar.addWidget(self.autoscale_btn)
        self.clear_markers_btn = QPushButton("İşaretçileri Sil")
        self.clear_markers_btn.setToolTip("Script tarafından eklenen işaretçileri temizler")
        self.clear_markers_btn.clicked.connect(self.clear_markers)
        bar.addWidget(self.clear_markers_btn)
        root.addLayout(bar)

        bar2 = QHBoxLayout()
        bar2.setSpacing(8)
        self.region_chk = QCheckBox("Bant Bölgesi (A-B)")
        self.region_chk.toggled.connect(self._toggle_band_region)
        bar2.addWidget(self.region_chk)

        self.cursor_label = QLabel("İmleç: — MHz | — dB")
        self.cursor_label.setObjectName("statValue")
        bar2.addStretch(1)
        bar2.addWidget(self.cursor_label)
        root.addLayout(bar2)

        # Dikey splitter: Üstte Spektrum, Altta Waterfall
        self.splitter = QSplitter(Qt.Orientation.Vertical)

        # --- Spektrum Grafiği ---
        self.spec_plot = pg.PlotWidget()
        self.spec_plot.showGrid(x=True, y=True, alpha=0.22)
        self.spec_plot.setLabel("left", "Güç", units="dB")
        self.spec_plot.setLabel("bottom", "Frekans", units="MHz")
        self.spec_plot.setYRange(-115, -15)
        self.spec_plot.setMouseEnabled(x=True, y=True)
        self.spec_plot.getPlotItem().setMenuEnabled(False)

        # Eğriler
        self.max_curve = self.spec_plot.plot(pen=pg.mkPen("#f59e0b", width=1.1), name="Max Hold")
        self.min_curve = self.spec_plot.plot(pen=pg.mkPen("#64748b", width=1.0, style=Qt.PenStyle.DashLine), name="Min Hold")
        self.avg_curve = self.spec_plot.plot(pen=pg.mkPen("#22c55e", width=1.5), name="Ortalama")
        self.live_curve = self.spec_plot.plot(
            pen=pg.mkPen("#38bdf8", width=1.6),
            fillLevel=-140.0,
            fillBrush=pg.mkBrush(56, 189, 248, 35),
            name="Canlı",
        )
        self.peak_scatter = pg.ScatterPlotItem(
            size=9,
            symbol="t",
            pen=pg.mkPen("#fef08a", width=1),
            brush=pg.mkBrush("#facc15"),
        )
        self.spec_plot.addItem(self.peak_scatter)

        # Crosshair çizgileri
        self.vline = pg.InfiniteLine(angle=90, movable=False, pen=pg.mkPen("#475569", width=1, style=Qt.PenStyle.DotLine))
        self.hline = pg.InfiniteLine(angle=0, movable=False, pen=pg.mkPen("#475569", width=1, style=Qt.PenStyle.DotLine))
        self.spec_plot.addItem(self.vline, ignoreBounds=True)
        self.spec_plot.addItem(self.hline, ignoreBounds=True)

        # Seçilebilir bant bölgesi (Marker A / B)
        self.band_region = pg.LinearRegionItem(
            values=(92.0, 98.0),
            brush=pg.mkBrush(14, 165, 233, 30),
            pen=pg.mkPen("#38bdf8", width=1.2),
        )
        self.band_region.setVisible(False)
        self.band_region.sigRegionChanged.connect(self._update_stats_bar)
        self.spec_plot.addItem(self.band_region)

        # --- Waterfall Grafiği ---
        self.wf_plot = pg.PlotWidget()
        self.wf_plot.setLabel("left", "Zaman", units="satır")
        self.wf_plot.setLabel("bottom", "Frekans", units="MHz")
        self.wf_plot.getPlotItem().setMenuEnabled(False)
        self.wf_plot.setMouseEnabled(x=True, y=False)
        self.wf_plot.setXLink(self.spec_plot)

        self.wf_img = pg.ImageItem(axisOrder="row-major")
        self.wf_plot.addItem(self.wf_img)
        self.wf_plot.setYRange(0, self.WF_HISTORY, padding=0.0)
        self._apply_colormap(self.cmap_combo.currentText())

        self.splitter.addWidget(self.spec_plot)
        self.splitter.addWidget(self.wf_plot)
        self.splitter.setSizes([420, 220])
        root.addWidget(self.splitter, 1)

        # Alt istatistik şeridi (2x2 kompakt ızgara - dar bölünmüş pencerede taşmaz)
        stats_grid = QGridLayout()
        stats_grid.setSpacing(4)
        self.stat_peak = QLabel("Pik: — MHz | — dB")
        self.stat_peak.setObjectName("statValue")
        self.stat_floor = QLabel("Gürültü: — dB")
        self.stat_floor.setObjectName("statValue")
        self.stat_band = QLabel("Bant A-B: Kapalı")
        self.stat_band.setObjectName("statValue")
        self.stat_band.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stat_rate = QLabel("Hız: 0.0 kare/sn")
        self.stat_rate.setObjectName("statValue")

        stats_grid.addWidget(self.stat_peak, 0, 0)
        stats_grid.addWidget(self.stat_floor, 0, 1)
        stats_grid.addWidget(self.stat_band, 1, 0)
        stats_grid.addWidget(self.stat_rate, 1, 1)
        stats_grid.setColumnStretch(0, 2)
        stats_grid.setColumnStretch(1, 1)
        root.addLayout(stats_grid)

        # Fare hareketi takibi
        self._mouse_proxy = pg.SignalProxy(
            self.spec_plot.scene().sigMouseMoved,
            rateLimit=40,
            slot=self._on_mouse_moved,
        )

    def _apply_colormap(self, name: str) -> None:
        self.wf_img.setLookupTable(get_colormap(name))
        self._on_levels_changed()

    def _on_levels_changed(self) -> None:
        lo = self.min_db_slider.value()
        hi = self.max_db_slider.value()
        if hi <= lo + 5:
            hi = lo + 5
            if self.max_db_slider.value() != hi:
                self.max_db_slider.blockSignals(True)
                self.max_db_slider.setValue(hi)
                self.max_db_slider.blockSignals(False)
        self.min_db_val.setText(str(lo))
        self.max_db_val.setText(str(hi))
        self.wf_img.setLevels((lo, hi))
        self.spec_plot.setYRange(lo - 5, hi + 10, padding=0.0)
        y_top = float(hi) + 4.0
        for marker, lbl in zip(self._markers, self._marker_labels):
            lbl.setPos(marker.freq_mhz, y_top)

    def auto_scale_db(self) -> None:
        """Canlı spektrum verisine göre Min/Max dB sürgülerini otomatik ayarlar."""
        powers = self.tracker.live_db
        if powers is None or powers.size == 0:
            return
        floor = float(np.percentile(powers, 10))
        peak = float(np.max(powers))
        lo = int(max(-130, min(-25, round(floor - 6.0))))
        hi = int(max(lo + 10, min(10, round(peak + 8.0))))
        self.min_db_slider.blockSignals(True)
        self.max_db_slider.blockSignals(True)
        self.min_db_slider.setValue(lo)
        self.max_db_slider.setValue(hi)
        self.min_db_slider.blockSignals(False)
        self.max_db_slider.blockSignals(False)
        self._on_levels_changed()

    def _toggle_band_region(self, checked: bool) -> None:
        self.band_region.setVisible(checked)
        if checked and self.tracker.freqs_mhz is not None and self.tracker.freqs_mhz.size > 1:
            f0 = float(self.tracker.freqs_mhz[0])
            f1 = float(self.tracker.freqs_mhz[-1])
            span = f1 - f0
            self.band_region.setRegion((f0 + span * 0.35, f0 + span * 0.65))
        self._update_stats_bar()

    def _on_mouse_moved(self, evt) -> None:
        pos = evt[0]
        if not self.spec_plot.sceneBoundingRect().contains(pos):
            return
        pt = self.spec_plot.getPlotItem().vb.mapSceneToView(pos)
        self.vline.setPos(pt.x())
        self.hline.setPos(pt.y())
        self.cursor_label.setText(f"İmleç: {pt.x():.3f} MHz | {pt.y():.1f} dB")

    def reset_holds(self) -> None:
        self.tracker.reset_holds()

    def clear_display(self) -> None:
        self.tracker.clear()
        self._wf_data.fill(float(self.min_db_slider.value()))
        self._wf_freq_range = None
        self.live_curve.clear()
        self.max_curve.clear()
        self.min_curve.clear()
        self.avg_curve.clear()
        self.peak_scatter.clear()
        self._clear_peak_labels()

    def _clear_peak_labels(self) -> None:
        for item in self._peak_labels:
            self.spec_plot.removeItem(item)
        self._peak_labels.clear()

    def add_marker(self, freq_mhz: float, label: str = "", color: str = "#ffd166") -> None:
        marker = Marker(freq_mhz=freq_mhz, label=label, color=color, source="script")
        self._markers.append(marker)
        line = pg.InfiniteLine(
            pos=freq_mhz,
            angle=90,
            movable=False,
            pen=pg.mkPen(color, width=1.4, style=Qt.PenStyle.DashDotLine),
        )
        self.spec_plot.addItem(line)
        self._marker_items.append(line)

        text = label or f"{freq_mhz:.3f} MHz"
        y_top = float(self.max_db_slider.value()) + 4.0
        lbl = pg.TextItem(text=text, color=color, anchor=(0.5, 1.0))
        lbl.setPos(freq_mhz, y_top)
        self.spec_plot.addItem(lbl)
        self._marker_labels.append(lbl)

    def clear_markers(self) -> None:
        for line in self._marker_items:
            self.spec_plot.removeItem(line)
        for lbl in self._marker_labels:
            self.spec_plot.removeItem(lbl)
        self._marker_items.clear()
        self._marker_labels.clear()
        self._markers.clear()

    def set_trace_options(
        self,
        show_live: bool,
        show_max: bool,
        show_min: bool,
        show_avg: bool,
        auto_peaks: bool,
        peak_threshold_db: float,
        smoothing_kernel: int,
    ) -> None:
        self.show_live = show_live
        self.show_max = show_max
        self.show_min = show_min
        self.show_avg = show_avg
        self.auto_peaks = auto_peaks
        self.peak_threshold_db = peak_threshold_db
        self.smoothing_kernel = smoothing_kernel

        self.live_curve.setVisible(show_live)
        self.max_curve.setVisible(show_max)
        self.min_curve.setVisible(show_min)
        self.avg_curve.setVisible(show_avg)
        if not auto_peaks:
            self.peak_scatter.clear()
            self._clear_peak_labels()

    def update_frame(self, frame: SpectrumFrame) -> None:
        freqs = frame.freqs_mhz
        powers = smooth_trace(frame.powers_db, self.smoothing_kernel)
        if freqs.size < 2 or powers.size != freqs.size:
            return

        now = time.monotonic()
        self._frame_times.append(now)

        f0, f1 = float(freqs[0]), float(freqs[-1])
        range_changed = (
            self._wf_freq_range is None
            or abs(self._wf_freq_range[0] - f0) > 0.05
            or abs(self._wf_freq_range[1] - f1) > 0.05
        )
        if range_changed:
            self._wf_freq_range = (f0, f1)
            self._wf_data.fill(float(self.min_db_slider.value()))
            self.spec_plot.setXRange(f0, f1, padding=0.01)
            if self.region_chk.isChecked():
                rlo, rhi = self.band_region.getRegion()
                if rhi < f0 or rlo > f1:
                    span = f1 - f0
                    self.band_region.setRegion((f0 + span * 0.35, f0 + span * 0.65))

        self.tracker.update(freqs, powers)

        if self.show_live and self.tracker.live_db is not None:
            self.live_curve.setData(self.tracker.freqs_mhz, self.tracker.live_db)
        if self.show_max and self.tracker.max_hold_db is not None:
            self.max_curve.setData(self.tracker.freqs_mhz, self.tracker.max_hold_db)
        if self.show_min and self.tracker.min_hold_db is not None:
            self.min_curve.setData(self.tracker.freqs_mhz, self.tracker.min_hold_db)
        if self.show_avg and self.tracker.avg_db is not None:
            self.avg_curve.setData(self.tracker.freqs_mhz, self.tracker.avg_db)

        # Waterfall güncelleme (yeni satırı en alta veya en üste kaydır)
        row = resample_to_width(powers, self.WF_WIDTH)
        self._wf_data[1:, :] = self._wf_data[:-1, :]
        self._wf_data[0, :] = row
        self.wf_img.setImage(
            self._wf_data,
            autoLevels=False,
            levels=(self.min_db_slider.value(), max(self.max_db_slider.value(), self.min_db_slider.value() + 5)),
        )
        self.wf_img.setRect(QRectF(f0, 0.0, max(f1 - f0, 1e-3), float(self.WF_HISTORY)))

        # Otomatik tepe noktaları
        self._clear_peak_labels()
        if self.auto_peaks:
            min_sep = max(0.05, (f1 - f0) * 0.02)
            peaks = find_peaks(freqs, powers, threshold_db=self.peak_threshold_db, max_peaks=6, min_sep_mhz=min_sep)
            if peaks:
                self.peak_scatter.setData(
                    x=[p.freq_mhz for p in peaks],
                    y=[p.power_db for p in peaks],
                )
                for p in peaks[:4]:
                    lbl = pg.TextItem(
                        text=f"{p.freq_mhz:.2f} MHz\n{p.power_db:.1f} dB",
                        color="#fef08a",
                        anchor=(0.5, 1.15),
                    )
                    lbl.setPos(p.freq_mhz, p.power_db)
                    self.spec_plot.addItem(lbl)
                    self._peak_labels.append(lbl)
            else:
                self.peak_scatter.clear()

        self._update_stats_bar()

    def _update_stats_bar(self) -> None:
        freqs = self.tracker.freqs_mhz
        powers = self.tracker.live_db
        if freqs is None or powers is None or powers.size == 0:
            return

        peak_idx = int(np.argmax(powers))
        peak_f = float(freqs[peak_idx])
        peak_p = float(powers[peak_idx])
        floor = estimate_noise_floor(powers)
        self.stat_peak.setText(f"Pik: {peak_f:.3f} MHz | {peak_p:.1f} dB")
        self.stat_floor.setText(f"Gürültü: {floor:.1f} dB")

        if self.region_chk.isChecked():
            lo, hi = self.band_region.getRegion()
            stats = measure_band(freqs, powers, lo, hi)
            if stats:
                self.stat_band.setText(
                    f"Bant {stats.low_mhz:.2f}–{stats.high_mhz:.2f} MHz (Δ {stats.high_mhz - stats.low_mhz:.2f}): "
                    f"Ort {stats.avg_db:.1f} dB | SNR {stats.snr_db:.1f} dB | Doluluk %{stats.occupied_ratio * 100:.0f}"
                )
            else:
                self.stat_band.setText("Bant A-B: Veri yok")
        else:
            self.stat_band.setText("Bant A-B: Kapalı")

        if len(self._frame_times) >= 2:
            dt = self._frame_times[-1] - self._frame_times[0]
            fps = (len(self._frame_times) - 1) / max(dt, 1e-3)
            self.stat_rate.setText(f"Hız: {fps:.1f} kare/sn")

    def save_screenshot(self, path: str | Path) -> Path:
        """Spektrum + waterfall widget görünümünü PNG olarak kaydeder."""
        out = Path(path).expanduser()
        out.parent.mkdir(parents=True, exist_ok=True)
        pixmap = self.splitter.grab()
        pixmap.save(str(out), "PNG")
        return out
