"""The instrument (Star'Ex LR + the selected camera): saved geometry and wavelength solution.

One file per camera in %APPDATA%\\StarExtractor (core/cameras.py): instrument_starex_lr.json for the ASI585MM Pro
(unchanged since before camera profiles), instrument_starex_lr_asi533mm_pro.json for the ASI533MM Pro. Switching the
camera never touches the other camera's file. The ASI585MM dispersion is seeded with the verified BASS solution of
Gam Cas_00004.fits (docs/BASS_CALIBRATION.md §5): nm, 0-based pixel. A camera without a seed starts with no
solution, and Wavelength starts from the blind Balmer search.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import cameras
from .settings import app_dir, write_json_atomic

PROFILE_FILE = "instrument_starex_lr.json"  # the ASI585MM Pro (cameras.ASI585MM_PRO.profile_file)
SEED_DISPERSION = {
    "coeffs_nm": [348.381371973896, 0.120309271523351, 6.05776509593276e-08],
    "order": 2,
    "date": "2026-11-16",
    "source": "BASS Project 0.1.9.9, Gam Cas_00004.fits",
}


@dataclass
class InstrumentProfile:
    name: str = "Star'Ex LR + ASI585MM"
    flip_x: bool = False
    flip_y: bool = False
    tilt_deg: float | None = None
    tilt_date: str = ""
    slant_deg: float | None = None  # optional slant correction (docs/GEOMETRY_SLANT.md)
    slant_date: str = ""
    dispersion: dict[str, Any] = field(default_factory=lambda: dict(SEED_DISPERSION))
    fwhm_a: float | None = None  # measured by Wavelength; Export offers R as AAV_ITRP
    resolving_power: float | None = None
    # default rows from the spectrum row, saved from Extract: {"spec": [a, b], "sky_a": [..], "sky_b": [..]}
    bands: dict[str, Any] = field(default_factory=dict)
    crop_a: tuple[float, float] = (3900.0, 7700.0)  # Response: saved when edited, the start of new sessions
    norm_a: tuple[float, float] = (5500.0, 5600.0)
    # older files may also hold spectrum_row / smile_*: ignored on load (never read; smile is not in v1)
    path: Path | None = field(default=None, repr=False, compare=False)

    camera_id: str = field(default="", repr=False, compare=False)  # not saved: the file name says it

    @classmethod
    def for_camera(cls, camera_id: str | None = None) -> InstrumentProfile:
        """A camera's defaults (before its file is read): no seeded solution for a camera without one."""
        cam = cameras.get(camera_id) if camera_id else cameras.current()
        prof = cls() if cam.seed_dispersion else cls(name=cam.instrument_name, dispersion={})
        prof.camera_id = cam.id
        return prof

    @classmethod
    def load(cls, path: Path | None = None, camera_id: str | None = None) -> InstrumentProfile:
        """The profile of `camera_id` (default: the selected camera) from its own file, or from `path`."""
        cam = cameras.get(camera_id) if camera_id else cameras.current()
        p = path or app_dir() / cam.profile_file
        prof = cls.for_camera(cam.id)
        if p.exists():
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                for k, v in raw.items():
                    if k in cls.__dataclass_fields__ and k != "path":
                        setattr(prof, k, tuple(v) if k in ("crop_a", "norm_a") else v)
            except (OSError, ValueError):
                pass  # unreadable profile: fall back to the seed values
        prof.path = p
        return prof

    def save(self) -> None:
        data = asdict(self)
        data.pop("path", None)
        data.pop("camera_id", None)
        cam = cameras.get(self.camera_id) if self.camera_id else cameras.current()
        write_json_atomic(self.path or app_dir() / cam.profile_file, data)

    @property
    def has_geometry(self) -> bool:
        return self.tilt_deg is not None

    @property
    def has_dispersion(self) -> bool:
        return bool((self.dispersion or {}).get("coeffs_nm"))
