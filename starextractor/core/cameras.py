"""Camera profiles: what the app assumes about the sensor (no Qt).

The ASI585MM Pro values are the constants the app used before profiles existed (HCG 200, data/asi585mm_pro.csv,
Balmer search 1.0–1.4 Å/px, 12-bit ×16, 3840×2160) and must never change. The ASI533MM Pro is experimental until it
has been verified on real frames (docs/CAMERA_ASI533MM.md).

The selected camera is the app setting "camera" → {"id": …} (settings.json, never a session or plan file). An unknown
id falls back to the ASI585MM Pro.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent.parent / "data"
DEFAULT_ID = "asi585mm_pro"
AXIS_CHOICES = ("auto", "x", "y")


@dataclass(frozen=True)
class CameraProfile:
    id: str
    display_name: str  # "ZWO ASI585MM Pro"
    short_name: str  # "ASI585MM": buttons and notices
    width: int  # typical full frame, px
    height: int
    pixel_um: float
    adc_bits: int
    adu_scale_to_16bit: int  # stored value = native ADU × this (2 ** (16 − adc_bits))
    gain_table_file: str  # in starextractor/data
    hcg_gain: float | None  # high conversion gain starts here; never interpolate across it
    disp_range_a_px: tuple[float, float]  # blind Balmer search range, Å/px
    expected_dispersion_a_px: float  # Star'Ex LR on this pixel size
    fixed_dispersion_axis: str | None  # "x" when the sensor shape fixes it, else None (Settings › Equipment)
    verified: bool
    notes: str
    profile_file: str  # instrument profile (geometry, wavelength solution) in the settings folder
    instrument_name: str
    seed_dispersion: bool  # True: the verified BASS solution seeds a new instrument profile
    instrume: tuple[str, ...] = ()  # INSTRUME values that name this camera (normalised, see norm_instrume)

    @property
    def table_path(self) -> Path:
        return DATA / self.gain_table_file

    @property
    def sensor_text(self) -> str:
        return f"{self.width} × {self.height} px, {self.pixel_um:g} µm pixels"

    @property
    def adc_text(self) -> str:
        return f"{self.adc_bits}-bit, stored ×{self.adu_scale_to_16bit} in 16-bit FITS"


ASI585MM_PRO = CameraProfile(
    id="asi585mm_pro", display_name="ZWO ASI585MM Pro", short_name="ASI585MM", width=3840, height=2160,
    pixel_um=2.9, adc_bits=12, adu_scale_to_16bit=16, gain_table_file="asi585mm_pro.csv", hcg_gain=200.0,
    disp_range_a_px=(1.0, 1.4), expected_dispersion_a_px=1.2, fixed_dispersion_axis="x", verified=True,
    notes="Star'Ex LR reference camera; every default of the app was set on it.",
    profile_file="instrument_starex_lr.json", instrument_name="Star'Ex LR + ASI585MM", seed_dispersion=True,
    instrume=("zwo asi585mm pro", "asi585mm pro", "zwoasi585mmpro"),
)

# 3.76 µm pixels: 1.2 Å/px × 3.76 / 2.9 = 1.56 Å/px expected; the real sample lights (one night, an A-type star,
# docs/CAMERA_ASI533MM.md) gave 1.571 Å/px from Hγ Hβ Hα, confirmed by the telluric O2 B and A bands. The range
# 1.3–1.9 Å/px (−17 % / +21 % around 1.57, like the 585's ±17 %) holds that night with margin; a wider one
# (1.0–2.5) made the same profile ambiguous, so it stays this narrow until more nights are measured.
ASI533MM_PRO = CameraProfile(
    id="asi533mm_pro", display_name="ZWO ASI533MM Pro", short_name="ASI533MM", width=3008, height=3008,
    pixel_um=3.76, adc_bits=14, adu_scale_to_16bit=4, gain_table_file="asi533mm_pro.csv", hcg_gain=100.0,
    disp_range_a_px=(1.3, 1.9), expected_dispersion_a_px=1.56, fixed_dispersion_axis=None, verified=False,
    notes="Experimental: not yet verified on real 533 frames with Star'Ex. HCG at gain 100 (ZWO manual chart).",
    profile_file="instrument_starex_lr_asi533mm_pro.json", instrument_name="Star'Ex LR + ASI533MM",
    seed_dispersion=False, instrume=("zwo asi533mm pro", "asi533mm pro", "zwoasi533mmpro"),
)

REGISTRY: dict[str, CameraProfile] = {p.id: p for p in (ASI585MM_PRO, ASI533MM_PRO)}


def get(camera_id: str | None) -> CameraProfile:
    """The profile for `camera_id`; an unknown or empty id is the ASI585MM Pro."""
    return REGISTRY.get(str(camera_id or ""), REGISTRY[DEFAULT_ID])


# ---- the app setting (read from settings.json, cached on the file's identity, modification time and size) ----------
_cache: dict[str, Any] = {"key": None, "data": {}}


def forget() -> None:
    """Settings.save() calls this: two saves within one clock tick can leave the same mtime and size (asi533mm_pro
    and asi585mm_pro have the same length), so the cache must not rely on the file alone."""
    _cache.update(key=None, data={})


def _settings_file() -> Path:
    from .settings import app_dir

    return app_dir() / "settings.json"


def _camera_settings() -> dict[str, Any]:
    p = _settings_file()
    try:
        st = p.stat()
        key = (str(p), st.st_ino, st.st_mtime_ns, st.st_size)  # an atomic save is a new file: a new st_ino
    except OSError:
        return {}
    if _cache["key"] != key:
        try:
            raw = json.loads(p.read_text(encoding="utf-8")).get("camera") or {}
        except (OSError, ValueError, AttributeError):
            raw = {}
        _cache.update(key=key, data=raw if isinstance(raw, dict) else {})
    return dict(_cache["data"])


def current_id(settings: Any = None) -> str:
    cam = (settings["camera"] if settings is not None else _camera_settings()) or {}
    cid = cam.get("id") if isinstance(cam, dict) else None
    return cid if cid in REGISTRY else DEFAULT_ID


def current(settings: Any = None) -> CameraProfile:
    """The selected camera (Settings › Equipment). `settings` is a core.settings.Settings; without it the saved
    settings file is read."""
    return get(current_id(settings))


def axis_setting(settings: Any = None, camera_id: str | None = None) -> str:
    """"auto" | "x" | "y" for a camera without a fixed axis; the fixed axis otherwise."""
    prof = get(camera_id or current_id(settings))
    if prof.fixed_dispersion_axis:
        return prof.fixed_dispersion_axis
    cam = (settings["camera"] if settings is not None else _camera_settings()) or {}
    v = ((cam.get("axis") or {}).get(prof.id) if isinstance(cam.get("axis"), dict) else None) or "auto"
    return v if v in AXIS_CHOICES else "auto"


DETECTION_FILE = "axis_detection.json"  # Auto's last result per camera (its own file: written from a worker)


def last_detection(settings: Any = None, camera_id: str | None = None) -> dict[str, Any]:
    """The last Auto detection for the camera: {"axis", "confidence", "position", "ok", "file"} or {}."""
    from .settings import app_dir

    prof = get(camera_id or current_id(settings))
    try:
        det = json.loads((app_dir() / DETECTION_FILE).read_text(encoding="utf-8")).get(prof.id)
    except (OSError, ValueError, AttributeError):
        return {}
    return dict(det) if isinstance(det, dict) else {}


def resolved_axis(settings: Any = None, camera_id: str | None = None) -> str:
    """The axis raw frames are read with: the fixed axis, the chosen one, or Auto's last confident detection
    (else "x")."""
    choice = axis_setting(settings, camera_id)
    if choice in ("x", "y"):
        return choice
    det = last_detection(settings, camera_id)
    return det.get("axis") if det.get("ok") and det.get("axis") in ("x", "y") else "x"


def save_detection(det: dict[str, Any], camera_id: str | None = None) -> None:
    """Store Auto's result for the camera (the "Last frame" readout and the axis of later raw frames)."""
    from .settings import app_dir, write_json_atomic

    p = app_dir() / DETECTION_FILE
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    data[camera_id or current_id()] = det
    write_json_atomic(p, data)


# ---- INSTRUME ------------------------------------------------------------------------------------------------------
def norm_instrume(value: Any) -> str:
    """Lower case, single spaces, no punctuation around: 'ZWO  ASI533MM Pro ' → 'zwo asi533mm pro'."""
    return re.sub(r"\s+", " ", re.sub(r"[_\-]+", " ", str(value or ""))).strip().lower()


def match_instrume(value: Any) -> CameraProfile | None:
    """The known camera a frame's INSTRUME names, or None (empty or unknown)."""
    v = norm_instrume(value)
    if not v:
        return None
    compact = v.replace(" ", "")
    for prof in REGISTRY.values():
        if v in prof.instrume or compact in prof.instrume:
            return prof
    return None
