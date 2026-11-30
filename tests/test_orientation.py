"""Dispersion axis (core/orientation.py) and the one place frames are turned (core/fitsio.py)."""
from __future__ import annotations

import hashlib
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from starextractor import synth
from starextractor.core import cameras
from starextractor.core.fitsio import ORIENT_KEY, open_image, read_header, read_image, write_float32
from starextractor.core.orientation import check_light, detect_dispersion_axis, detect_file
from starextractor.core.settings import Settings

FIX = Path(__file__).parent / "fixtures" / "asi533"
SMALL = replace(synth.Cfg533(), size=1024, row=600.0)


def set_camera(cid: str, axis: str | None = None) -> None:
    s = Settings()
    s["camera"] = {"id": cid, **({"axis": {cid: axis}} if axis else {})}
    s.save()


def _fixture_square() -> np.ndarray:
    """The committed crop (rows 1700–1840 of a real light) placed back into an empty 3008 × 3008 frame."""
    crop = read_image(FIX / "light_rows1700_1840.fits")
    frame = np.full((3008, 3008), float(np.median(crop[:20])), np.float32)
    frame[1700:1841] = crop
    return frame


def test_real_fixture_along_x_and_its_transpose_along_y() -> None:
    a = _fixture_square()
    d = detect_dispersion_axis(a)
    assert d.axis == "x" and d.confident and d.position == pytest.approx(1772, abs=4)
    t = detect_dispersion_axis(a.T)
    assert t.axis == "y" and t.confident and t.position == pytest.approx(1772, abs=4)


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("case", ["plain", "hot", "star", "gradient", "faint", "tilted"])
def test_synthetic_frames(axis: str, case: str) -> None:
    c = {"plain": SMALL, "hot": replace(SMALL, hot=3000), "star": replace(SMALL, star=(250, 300, 40000.0)),
         "gradient": replace(SMALL, gradient=400.0), "faint": replace(SMALL, peak=60.0),
         "tilted": replace(SMALL, tilt_deg=0.8)}[case]
    d = detect_dispersion_axis(synth.make_533(c, axis))
    assert d.axis == axis and d.confident, (case, d)
    assert d.position == pytest.approx(c.row, abs=8)


def test_no_stripe_is_low_confidence_and_says_so() -> None:
    flat = synth.make_533(replace(SMALL, peak=0.0, hot=500, star=(300, 300, 30000.0), gradient=200.0))
    d = detect_dispersion_axis(flat)
    assert not d.confident and d.axis == "x" and np.isnan(d.position)
    assert "no clear stripe" in d.readout() and "Auto uses along X" in d.readout()
    bias = read_image(FIX / "bias_128.fits")
    assert not detect_dispersion_axis(bias).confident


def test_two_stripes_crossing_ways_is_not_confident() -> None:
    a = synth.make_533(SMALL, "x").astype(np.float32)
    a += synth.make_533(replace(SMALL, background=0.0, read_noise=0.0), "y")
    assert not detect_dispersion_axis(a).confident


def test_detection_under_100_ms_on_a_full_frame() -> None:
    a = synth.make_533(synth.Cfg533(), "y").astype(np.float32)
    detect_dispersion_axis(a)  # warm up
    best = min(_timed(a) for _ in range(3))
    assert best < 0.1, f"{best * 1000:.0f} ms"


def _timed(a: np.ndarray) -> float:
    t0 = time.perf_counter()
    detect_dispersion_axis(a)
    return time.perf_counter() - t0


# ---- the transpose on load -------------------------------------------------------------------------------------------
def _write(tmp: Path, axis: str, name: str = "light.fits", c: synth.Cfg533 = SMALL) -> Path:
    p = tmp / name
    synth.write_frame(p, synth.make_533(c, axis), synth.header_533("LIGHT", c))
    return p


def test_585_never_transposes(tmp_path: Path) -> None:
    p = _write(tmp_path, "y")
    set_camera("asi585mm_pro", "y")
    assert ORIENT_KEY not in read_header(p)
    assert np.array_equal(read_image(p), open_image(p, orient=False).read())


@pytest.mark.parametrize("choice", ["x", "y"])
def test_along_x_and_along_y_settings(tmp_path: Path, choice: str) -> None:
    p = _write(tmp_path, "y")
    set_camera("asi533mm_pro", choice)
    stored = open_image(p, orient=False).read()
    img = read_image(p)
    if choice == "y":
        assert np.array_equal(img, stored.T) and read_header(p)[ORIENT_KEY] is True
        assert detect_dispersion_axis(img).axis == "x"  # every later step sees the dispersion along X
    else:
        assert np.array_equal(img, stored) and read_header(p)[ORIENT_KEY] is False  # recorded, so never re-turned


def test_rotation_is_exact_reversible_and_never_touches_the_file(tmp_path: Path) -> None:
    c = replace(SMALL, size=512, row=300.0)
    rect = synth.make_533(c, "y")[:, :400]  # not square: shapes must follow
    p = tmp_path / "rect.fits"
    synth.write_frame(p, rect, synth.header_533("LIGHT", c))
    sha = hashlib.sha256(p.read_bytes()).hexdigest()
    mtime = p.stat().st_mtime_ns
    set_camera("asi533mm_pro", "y")
    img = open_image(p)
    assert img.shape == (400, 512) and read_header(p)["NAXIS1"] == 512 and read_header(p)["NAXIS2"] == 400
    full = img.read()
    assert np.array_equal(full.T, rect.astype(np.float32))  # exact, and transposing back gives the original
    assert np.array_equal(img.strip(100, 140), full[100:140])
    assert hashlib.sha256(p.read_bytes()).hexdigest() == sha and p.stat().st_mtime_ns == mtime


def test_written_files_carry_the_card_and_are_not_turned_twice(tmp_path: Path) -> None:
    p = _write(tmp_path, "y")
    set_camera("asi533mm_pro", "y")
    img = open_image(p)
    data = img.read()
    out = write_float32(tmp_path / "stack.fits", data, dict(img.header))
    h = read_header(out)
    assert h[ORIENT_KEY] is True and (h["NAXIS1"], h["NAXIS2"]) == (1024, 1024)
    assert np.array_equal(read_image(out), data)  # read as written: already along X


def test_frame_of_a_fixed_axis_camera_is_never_turned(tmp_path: Path) -> None:
    p = _write(tmp_path, "y")
    from astropy.io import fits

    with fits.open(p, mode="update") as h:
        h[0].header["INSTRUME"] = "ZWO ASI585MM Pro"
    set_camera("asi533mm_pro", "y")
    assert ORIENT_KEY not in read_header(p)


def test_auto_checks_a_light_and_later_frames_follow(tmp_path: Path) -> None:
    p = _write(tmp_path, "y")
    set_camera("asi533mm_pro")
    assert cameras.resolved_axis() == "x"
    det = check_light(p)
    assert det is not None and det.axis == "y" and det.confident
    assert cameras.last_detection()["file"] == "light.fits"
    assert cameras.resolved_axis() == "y"
    assert read_header(p)[ORIENT_KEY] is True  # the same light, now read along X
    # a dark of the same camera follows the lights' axis
    d = tmp_path / "dark.fits"
    synth.write_frame(d, synth.make_533(replace(SMALL, peak=0.0)), synth.header_533("DARK", SMALL))
    assert read_header(d)[ORIENT_KEY] is True
    set_camera("asi533mm_pro", "x")
    assert check_light(p) is None  # a chosen axis: nothing to detect


def test_auto_does_nothing_for_the_585(tmp_path: Path) -> None:
    p = _write(tmp_path, "y")
    assert check_light(p) is None and cameras.last_detection() == {}


def test_detect_file_reads_the_file_as_stored(tmp_path: Path) -> None:
    p = _write(tmp_path, "y")
    set_camera("asi533mm_pro", "y")
    assert detect_file(p).axis == "y"


def test_stack_of_transposed_lights_runs_and_records_it(tmp_path: Path) -> None:
    """Acquisition-style: masters and a stack from a 533 set along Y, read along X, with XYSWAP in every output."""
    from starextractor.core.files_stage import build_masters_job, spec_from, stack_job, tolerances
    from starextractor.core.frames import BIAS, DARK, LIGHT, scan
    from starextractor.core.jobs import Ctx
    from starextractor.core.masters import MasterLibrary, group_for_masters

    c = replace(SMALL, size=768, row=400.0)
    synth.write_533_set(tmp_path / "night", "y", n_light=3, n_cal=3, c=c)
    set_camera("asi533mm_pro", "y")
    lib = MasterLibrary(tmp_path / "masters")
    tol = tolerances(None)
    groups = [(k, g) for k, sub in ((BIAS, "bias"), (DARK, "darks"))
              for g in group_for_masters(scan(tmp_path / "night" / sub, k))]
    list(build_masters_job(Ctx(), groups, lib, "median", True, tol))
    assert lib.masters and all(m.xyswap for m in lib.masters)
    spec, problem = spec_from("Target", scan(tmp_path / "night" / "lights", LIGHT), {}, {}, "Synth", lib, tol)
    assert spec is not None, problem
    run = stack_job(Ctx(), [spec], lib, tmp_path / "session")
    out = tmp_path / "session" / run.outputs["Target"]
    assert read_header(out)[ORIENT_KEY] is True
    d = detect_dispersion_axis(read_image(out))
    assert d.axis == "x" and d.position == pytest.approx(401, abs=6)
    from starextractor.core.fitsio import read_header_info

    # the export keeps it (its HISTORY chain)
    assert "orientation: axis Y, frames transposed on load (XYSWAP)" in read_header_info(out).history
    from starextractor.core.pair import load_pair, read_stack
    from starextractor.core.session import Session

    session = Session.create(tmp_path / "pair")
    info = read_stack(out)
    assert info.xyswap and info.instrume == "ZWO ASI533MM Pro"
    lines = load_pair(session, {"target": info, "reference": info}, {"target": "Synth", "reference": "Synth"})
    assert session.inputs["target"]["orientation"] == "transposed"
    assert any("frames transposed on load" in ln for ln in lines)


def test_a_stack_made_along_x_is_not_turned_when_the_setting_changes(tmp_path: Path) -> None:
    p = _write(tmp_path, "x")
    set_camera("asi533mm_pro", "x")
    img = open_image(p)
    out = write_float32(tmp_path / "stack.fits", img.read(), dict(img.header))
    assert read_header(out)[ORIENT_KEY] is False
    set_camera("asi533mm_pro", "y")
    assert np.array_equal(read_image(out), img.read())  # written by the app: read as written
    assert read_header(p)[ORIENT_KEY] is True  # while a raw frame follows the new setting
