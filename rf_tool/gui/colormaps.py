"""Waterfall spektrogramı için renk haritaları (256x3 uint8 LUT)."""

from __future__ import annotations

from typing import Dict, List

import numpy as np


def _build_lut(stops: List[tuple]) -> np.ndarray:
    positions = np.array([s[0] for s in stops], dtype=np.float32)
    colors = np.array([s[1] for s in stops], dtype=np.float32)
    x = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    lut = np.empty((256, 3), dtype=np.uint8)
    for ch in range(3):
        lut[:, ch] = np.clip(np.interp(x, positions, colors[:, ch]), 0, 255).astype(np.uint8)
    return lut


COLORMAPS: Dict[str, np.ndarray] = {
    "Turbo": _build_lut([
        (0.00, (12, 16, 48)),
        (0.18, (28, 76, 172)),
        (0.38, (24, 175, 200)),
        (0.55, (72, 224, 108)),
        (0.74, (244, 212, 42)),
        (0.89, (238, 92, 24)),
        (1.00, (132, 18, 22)),
    ]),
    "Inferno": _build_lut([
        (0.00, (6, 4, 18)),
        (0.22, (66, 10, 104)),
        (0.45, (147, 38, 103)),
        (0.68, (221, 81, 58)),
        (0.86, (252, 165, 10)),
        (1.00, (252, 255, 164)),
    ]),
    "Viridis": _build_lut([
        (0.00, (32, 10, 62)),
        (0.25, (59, 82, 139)),
        (0.50, (33, 145, 140)),
        (0.75, (94, 201, 98)),
        (1.00, (253, 231, 37)),
    ]),
    "Plasma": _build_lut([
        (0.00, (13, 8, 135)),
        (0.25, (126, 3, 168)),
        (0.50, (204, 71, 120)),
        (0.75, (248, 149, 64)),
        (1.00, (240, 249, 33)),
    ]),
    "Gri Tonlama": _build_lut([
        (0.00, (8, 10, 14)),
        (1.00, (245, 248, 252)),
    ]),
}


def get_colormap(name: str) -> np.ndarray:
    """Seçilen ada göre 256x3 uint8 RGB LUT döndürür."""
    return COLORMAPS.get(name, COLORMAPS["Turbo"])
