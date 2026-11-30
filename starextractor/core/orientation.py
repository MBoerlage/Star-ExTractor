"""Dispersion axis of a raw frame (no Qt): along X or along Y.

The ASI585MM's sensor shape fixes the axis (the long side is the dispersion). A square sensor (ASI533MM) gives no
hint, so Settings › Equipment offers Auto / Along X / Along Y. Auto looks for the long thin stripe a slit spectrum
makes: collapsed along the dispersion, the cross-dispersion profile has one narrow high peak on a flat background;
collapsed the other way, the stripe is a few rows out of thousands and the robust statistic ignores it.

When the axis is Y the frame is transposed when it is read (core/fitsio.py, the only place), so every later step
sees the dispersion along X. The originals are never changed. Convention: after the transpose, the frame's original
row 0 is column 0, so the original top (FITS row 0, ROWORDER TOP-DOWN in N.I.N.A.) is on the left; Geometry's
flip_x / flip_y work on the transposed frame exactly as on a 585 frame (flip_x puts blue on the left).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from scipy import ndimage

BORDER_FRAC = 0.02  # rows/columns near the edges are ignored (amp glow, dead edge columns)
STEP = 8  # collapse every 8th line along the dispersion: the profile keeps every pixel across it
BAND = (0.5, 0.9)  # mean of the values between these quantiles along the dispersion: robust to hot pixels and stars
# (the top 10 %), sees a stripe over ≥ 20 % of the length, and averages out the ×4 / ×16 quantisation of raw frames
BASELINE = 301  # px: running median removing gradients from the profile
MIN_SNR = 8.0  # the stripe's peak above the profile's noise
MIN_RATIO = 3.0  # and this many times stronger than the best peak of the other profile
MAX_WIDTH_FRAC = 0.08  # a stripe is thin: half-maximum width below 8 % of the frame


@dataclass
class AxisDetection:
    axis: str  # "x" | "y": the dispersion direction in the original frame ("x" when not confident)
    confident: bool
    confidence: float  # 0–1
    position: float  # px across the dispersion in the original frame (stripe centre), nan when none
    snr_x: float  # stripe strength for "along X" (peak in the row profile)
    snr_y: float

    @property
    def ok(self) -> bool:
        return self.confident

    def readout(self) -> str:
        """The "Last frame" text in Settings › Equipment."""
        if self.confident:
            return f"along {self.axis.upper()}, clear stripe found"
        return "no clear stripe: Auto uses along X. Choose Along X or Along Y if that is wrong"

    def to_json(self) -> dict[str, Any]:
        d = asdict(self)
        d["ok"] = self.confident
        return {k: (None if isinstance(v, float) and not np.isfinite(v) else v) for k, v in d.items()}


def _profile(a: np.ndarray, across: int) -> np.ndarray:
    """Band mean (BAND) along the dispersion of every STEP-th line: one value per line across (axis `across`)."""
    sub = a[:, ::STEP] if across == 0 else a[::STEP, :].T
    n = sub.shape[1]
    k0, k1 = int(n * BAND[0]), max(int(n * BAND[0]) + 1, int(n * BAND[1]))
    part = np.partition(sub, (k0, k1 - 1), axis=1)
    return part[:, k0:k1].mean(axis=1, dtype=np.float64)


def _stripe(prof: np.ndarray) -> tuple[float, float, float]:
    """(snr, position, half-max width) of the strongest narrow peak above a running-median baseline."""
    n = len(prof)
    b = max(2, int(n * BORDER_FRAC))
    p = prof[b:n - b]
    if len(p) < 16:
        return 0.0, float("nan"), float("nan")
    resid = p - ndimage.median_filter(p, size=min(BASELINE, len(p) // 2 * 2 - 1), mode="nearest")
    noise = 1.4826 * float(np.median(np.abs(resid - np.median(resid))))
    noise = max(noise, 1e-3)
    i = int(np.argmax(resid))
    peak = float(resid[i])
    half = peak / 2.0
    lo = i
    while lo > 0 and resid[lo - 1] > half:
        lo -= 1
    hi = i
    while hi < len(resid) - 1 and resid[hi + 1] > half:
        hi += 1
    width = float(hi - lo + 1)
    w = resid[lo:hi + 1].clip(min=0)
    pos = float(np.sum(np.arange(lo, hi + 1) * w) / np.sum(w)) if np.sum(w) > 0 else float(i)
    if width > MAX_WIDTH_FRAC * n:
        return 0.0, pos + b, width  # a broad hump (gradient, glow), not a stripe
    return peak / noise, pos + b, width


def detect_dispersion_axis(image: np.ndarray) -> AxisDetection:
    """Which way the spectrum runs in `image` (rows = Y, columns = X), with a confidence and the stripe position."""
    a = np.asarray(image, dtype=np.float32)
    snr_x, pos_x, _ = _stripe(_profile(a, 0))  # rows: a peak here = a stripe along X
    snr_y, pos_y, _ = _stripe(_profile(a, 1))
    best, other = (snr_x, snr_y) if snr_x >= snr_y else (snr_y, snr_x)
    axis = "x" if snr_x >= snr_y else "y"
    confident = best >= MIN_SNR and best >= MIN_RATIO * max(other, 1.0)
    conf = float(np.clip(min(best / (2 * MIN_SNR), best / (2 * MIN_RATIO * max(other, 1.0))), 0.0, 1.0))
    if not confident:
        return AxisDetection("x", False, conf, float("nan"), snr_x, snr_y)
    return AxisDetection(axis, True, conf, pos_x if axis == "x" else pos_y, snr_x, snr_y)


def detect_file(path: str | Path) -> AxisDetection:
    """Detection on a raw file as stored (never transposed)."""
    from .fitsio import open_image

    return detect_dispersion_axis(open_image(path, orient=False).read())


def check_light(path: str | Path, frame_type: str | None = None) -> AxisDetection | None:
    """Auto for the selected camera: detect the axis on a raw light and remember it (Settings › Equipment's "Last
    frame" readout, and the axis later raw frames are read with). None when the camera's axis is fixed or chosen."""
    from . import cameras
    from .fitsio import read_header_info

    cam = cameras.current()
    if cam.fixed_dispersion_axis or cameras.axis_setting() != "auto":
        return None
    info = read_header_info(path, orient=False)
    known = cameras.match_instrume(info.cards.get("INSTRUME"))
    if known is not None and known.fixed_dispersion_axis:
        return None
    if frame_type is not None and frame_type != "light":
        return None
    det = detect_file(path)
    rec = det.to_json()
    rec["file"] = Path(path).name
    cameras.save_detection(rec, cam.id)
    return det
