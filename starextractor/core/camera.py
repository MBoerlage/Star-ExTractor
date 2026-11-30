"""Camera conversion gain and read noise for SNR estimates. No Qt.

The frame header wins (SharpCap writes EGAINSAV = e-/ADU at the saved 16-bit depth, and RDNOISE in e-).
Otherwise the bundled table of the selected camera (core/cameras.py; data/asi585mm_pro.csv for the ASI585MM Pro)
is used by GAIN, interpolating only between points on the same side of that camera's HCG boundary (ASI585MM: gain
200, read noise drops from ~4 e- to ~1 e- there; ASI533MM: gain 100).
"""
from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import cameras

HCG_GAIN = 200.0  # the ASI585MM Pro (cameras.ASI585MM_PRO.hcg_gain); kept for older callers
_TABLE = cameras.ASI585MM_PRO.table_path


@lru_cache(maxsize=4)
def _read_table(path: Path) -> list[tuple[float, float, float]]:
    with open(path, encoding="utf-8") as fh:
        rows = csv.DictReader(line for line in fh if not line.startswith("#"))
        return sorted((float(r["gain"]), float(r["e_per_adu_16bit"]), float(r["read_noise_e"])) for r in rows)


def table(profile: cameras.CameraProfile | None = None) -> list[tuple[float, float, float]]:
    """(gain, e-/16-bit ADU, read noise e-) rows of the camera's table (default: the selected camera)."""
    return _read_table((profile or cameras.current()).table_path)


def from_table(gain: float, profile: cameras.CameraProfile | None = None) -> tuple[float, float]:
    """(e-/16-bit ADU, read noise e-) at `gain`, never interpolated across the camera's HCG boundary."""
    prof = profile or cameras.current()
    hcg = prof.hcg_gain if prof.hcg_gain is not None else float("inf")
    side = [p for p in table(prof) if (p[0] >= hcg) == (gain >= hcg)]
    below = [p for p in side if p[0] <= gain]
    above = [p for p in side if p[0] >= gain]
    if not below or not above:  # outside this side's range: nearest point on the same side
        p = min(side, key=lambda q: abs(q[0] - gain))
        return p[1], p[2]
    a, b = below[-1], above[0]
    if a[0] == b[0]:
        return a[1], a[2]
    t = (gain - a[0]) / (b[0] - a[0])
    return a[1] + t * (b[1] - a[1]), a[2] + t * (b[2] - a[2])


def gain_and_noise(header: dict[str, Any], profile: cameras.CameraProfile | None = None) -> tuple[float, float, str]:
    """(G e-/16-bit ADU, R e-, source 'header' | 'table')."""
    g, r = header.get("EGAINSAV"), header.get("RDNOISE")
    try:
        if g is not None and r is not None and float(g) > 0:
            return float(g), float(r), "header"
    except (TypeError, ValueError):
        pass
    gain = float(header.get("GAIN") or 0)
    G, R = from_table(gain, profile)
    if g is not None:
        try:
            G = float(g) if float(g) > 0 else G
        except (TypeError, ValueError):
            pass
    return G, R, "table"


def to_16bit(native_adu: float, profile: cameras.CameraProfile | None = None) -> float:
    """A native ADC value as stored in the 16-bit FITS (×16 for 12-bit, ×4 for 14-bit)."""
    return native_adu * (profile or cameras.current()).adu_scale_to_16bit


def e_per_adu_16bit(e_per_native_adu: float, profile: cameras.CameraProfile | None = None) -> float:
    """ZWO's e-/ADU (native ADC) as e- per stored 16-bit ADU."""
    return e_per_native_adu / (profile or cameras.current()).adu_scale_to_16bit
