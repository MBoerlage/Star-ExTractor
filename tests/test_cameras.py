"""Camera profiles (core/cameras.py), camera.py per camera, per-camera instrument files, the golden 585 values
captured on master before camera profiles existed, and the calibration-frame mismatch (docs/CAMERA_ASI533MM.md)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

from starextractor.core import balmer_search, camera, cameras, instrument
from starextractor.core.instrument import SEED_DISPERSION, InstrumentProfile
from starextractor.core.session import Session
from starextractor.core.settings import DEFAULTS, Settings, app_dir

FIX = Path(__file__).parent / "fixtures" / "asi533"


def set_camera(cid: str, **extra) -> None:
    s = Settings()
    s["camera"] = {"id": cid, **extra}
    s.save()


# ---- golden: the ASI585MM values on master (commit 23ed4ac), before camera profiles ----------------------------------
GOLD_TABLE = [[0.0, 0.594, 6.5], [50.0, 0.344, 5.5], [100.0, 0.188, 4.7], [150.0, 0.113, 4.1], [195.0, 0.063, 4.0],
              [200.0, 0.047, 1.0], [250.0, 0.022, 0.8], [300.0, 0.011, 0.7], [350.0, 0.006, 0.8], [400.0, 0.003, 0.7],
              [450.0, 0.001, 0.6]]
GOLD_FROM_TABLE = {0: (0.594, 6.5), 25: (0.469, 6.0), 99: (0.19112, 4.716), 100: (0.188, 4.7), 125: (0.1505, 4.4),
                   150: (0.113, 4.1), 199: (0.063, 4.0), 200: (0.047, 1.0), 201: (0.0465, 0.996),
                   260: (0.019799999999999998, 0.78), 333: (0.0077, 0.766), 450: (0.001, 0.6), 500: (0.001, 0.6)}
GOLD_GAIN_AND_NOISE = [
    ({"EGAINSAV": 0.06081, "RDNOISE": 3.65, "GAIN": 200}, (0.06081, 3.65, "header")),
    ({"GAIN": 200}, (0.047, 1.0, "table")), ({"GAIN": 120}, (0.158, 4.46, "table")),
    ({"GAIN": 120, "EGAINSAV": 0.2}, (0.2, 4.46, "table")), ({}, (0.594, 6.5, "table")),
    ({"EGAINSAV": 0, "RDNOISE": 2, "GAIN": 300}, (0.011, 0.7, "table"))]
GOLD_PROFILE_FILE_SHA = "7f415df53e0290b86f272bd6b30f1e9446b86d5cb513edb967ff8c9f89f7f7b0"  # a saved default profile


def test_golden_585_camera_outputs_unchanged() -> None:
    assert cameras.current().id == "asi585mm_pro"  # the default
    assert camera.HCG_GAIN == 200.0
    assert [list(r) for r in camera.table()] == GOLD_TABLE
    for g, want in GOLD_FROM_TABLE.items():
        assert camera.from_table(g) == pytest.approx(want, abs=1e-12)
    for h, want in GOLD_GAIN_AND_NOISE:
        got = camera.gain_and_noise(h)
        assert got[2] == want[2] and got[:2] == pytest.approx(want[:2], abs=1e-12)


def test_golden_585_dispersion_and_instrument_unchanged() -> None:
    assert balmer_search.DISP_RANGE == (1.0, 1.4) == cameras.current().disp_range_a_px
    assert instrument.PROFILE_FILE == "instrument_starex_lr.json"
    assert SEED_DISPERSION == {"coeffs_nm": [348.381371973896, 0.120309271523351, 6.05776509593276e-08],
                               "order": 2, "date": "2026-11-16", "source": "BASS Project 0.1.9.9, Gam Cas_00004.fits"}
    prof = InstrumentProfile.load()
    assert prof.path.name == "instrument_starex_lr.json"
    assert (prof.name, prof.flip_x, prof.flip_y, prof.tilt_deg, prof.slant_deg, prof.crop_a, prof.norm_a) == \
        ("Star'Ex LR + ASI585MM", False, False, None, None, (3900.0, 7700.0), (5500.0, 5600.0))
    assert prof.dispersion == SEED_DISPERSION and prof.has_dispersion
    prof.save()
    assert hashlib.sha256(prof.path.read_bytes()).hexdigest() == GOLD_PROFILE_FILE_SHA  # byte for byte


def test_golden_585_session_file_has_no_camera_key(tmp_path: Path) -> None:
    s = Session.create(tmp_path / "pair")
    assert s.camera_id == "asi585mm_pro"
    assert sorted(s.to_json()) == ["calibration", "inputs", "params", "schema", "status"]


# ---- profiles --------------------------------------------------------------------------------------------------------
def test_profiles_and_registry() -> None:
    assert set(cameras.REGISTRY) == {"asi585mm_pro", "asi533mm_pro"}
    p585, p533 = cameras.REGISTRY["asi585mm_pro"], cameras.REGISTRY["asi533mm_pro"]
    assert (p585.width, p585.height, p585.pixel_um, p585.adc_bits, p585.adu_scale_to_16bit, p585.hcg_gain,
            p585.fixed_dispersion_axis, p585.verified) == (3840, 2160, 2.9, 12, 16, 200.0, "x", True)
    assert (p533.width, p533.height, p533.pixel_um, p533.adc_bits, p533.adu_scale_to_16bit, p533.hcg_gain,
            p533.fixed_dispersion_axis, p533.verified) == (3008, 3008, 3.76, 14, 4, 100.0, None, False)
    assert p533.disp_range_a_px[0] < p533.expected_dispersion_a_px < p533.disp_range_a_px[1]
    assert p585.adu_scale_to_16bit == 2 ** (16 - p585.adc_bits) and p533.adu_scale_to_16bit == 2 ** (16 - 14)
    assert p533.profile_file == "instrument_starex_lr_asi533mm_pro.json"
    assert p533.instrument_name == "Star'Ex LR + ASI533MM" and not p533.seed_dispersion


def test_setting_default_and_unknown_id_falls_back() -> None:
    assert DEFAULTS["camera"] == {"id": "asi585mm_pro"}
    assert cameras.current_id() == "asi585mm_pro"
    set_camera("asi533mm_pro")
    assert cameras.current().id == "asi533mm_pro"
    set_camera("no_such_camera")
    assert cameras.current().id == "asi585mm_pro"
    assert cameras.get(None).id == cameras.get("").id == "asi585mm_pro"
    (app_dir() / "settings.json").write_text("{not json", encoding="utf-8")
    assert cameras.current().id == "asi585mm_pro"


def test_axis_setting() -> None:
    assert cameras.axis_setting() == "x"  # the 585: fixed by the sensor
    set_camera("asi533mm_pro")
    assert cameras.axis_setting() == "auto" and cameras.resolved_axis() == "x"
    set_camera("asi533mm_pro", axis={"asi533mm_pro": "y"})
    assert cameras.axis_setting() == cameras.resolved_axis() == "y"
    set_camera("asi533mm_pro", axis={"asi533mm_pro": "sideways"})
    assert cameras.axis_setting() == "auto"
    cameras.save_detection({"axis": "y", "ok": True}, "asi533mm_pro")
    assert cameras.resolved_axis() == "y"  # Auto: the last confident detection
    cameras.save_detection({"axis": "y", "ok": False}, "asi533mm_pro")
    assert cameras.resolved_axis() == "x"  # not confident: along X
    set_camera("asi585mm_pro", axis={"asi585mm_pro": "y"})
    assert cameras.resolved_axis() == "x"  # a fixed axis cannot be changed


# ---- camera.py per camera --------------------------------------------------------------------------------------------
def test_header_wins_for_both_cameras() -> None:
    for cid in cameras.REGISTRY:
        prof = cameras.get(cid)
        assert camera.gain_and_noise({"EGAINSAV": 0.07, "RDNOISE": 1.2, "GAIN": 150}, prof) == (0.07, 1.2, "header")


def test_533_table_and_hcg_boundary() -> None:
    p = cameras.ASI533MM_PRO
    rows = camera.table(p)
    assert len(rows) >= 8 and all(r[1] > 0 and r[2] > 0 for r in rows)
    assert camera.from_table(100, p) == (0.2475, 1.50)  # high conversion gain starts at 100 (ZWO chart)
    assert camera.from_table(99, p) == (0.2475, 3.15)
    assert camera.from_table(99.5, p) == (0.2475, 3.15)  # below the boundary: never toward the HCG side
    _g75, r75 = camera.from_table(75, p)
    assert r75 == pytest.approx(3.56 + (3.15 - 3.56) * 25 / 49)  # between 50 and 99: the low-gain side only
    assert camera.from_table(125, p) == pytest.approx(((0.2475 + 0.1425) / 2, (1.50 + 1.42) / 2))
    set_camera("asi533mm_pro")
    assert camera.gain_and_noise({"GAIN": 200, "EGAIN": 0.318}) == (0.08, 1.30, "table")  # N.I.N.A.: table
    # the 585 boundary is at 200: gain 150 interpolates there, not across the 533's
    assert camera.from_table(199, cameras.ASI585MM_PRO) == (0.063, 4.0)


def test_533_table_matches_the_driver_egain_in_the_samples() -> None:
    """N.I.N.A. EGAIN (camera driver, native 14-bit) in the sample headers: 1.0056 at gain 100, 0.318 at 200."""
    p = cameras.ASI533MM_PRO
    for gain, egain in ((100, 1.0056), (200, 0.318)):
        g16, _ = camera.from_table(gain, p)
        assert camera.e_per_adu_16bit(egain, p) == pytest.approx(g16, rel=0.05)


def test_x4_and_x16_conversions() -> None:
    assert camera.to_16bit(4095, cameras.ASI585MM_PRO) == 65520
    assert camera.to_16bit(16383, cameras.ASI533MM_PRO) == 65532
    assert camera.e_per_adu_16bit(0.99, cameras.ASI533MM_PRO) == pytest.approx(0.2475)
    assert camera.e_per_adu_16bit(0.752, cameras.ASI585MM_PRO) == pytest.approx(0.047)


def test_fixture_values_are_multiples_of_4() -> None:
    from starextractor.core.fitsio import read_header, read_image

    for name in ("light_rows1700_1840.fits", "bias_128.fits"):
        a = read_image(FIX / name).astype(np.int64)
        assert not np.any(a % 4) and np.any(a % 16)  # ×4 (14-bit), not ×16
        h = read_header(FIX / name)
        assert cameras.match_instrume(h["INSTRUME"]) is cameras.ASI533MM_PRO
        assert "EGAINSAV" not in h and "RDNOISE" not in h


def test_fixture_headers_hold_no_location() -> None:
    from starextractor.core.fitsio import read_header

    banned = {"SITELAT", "SITELONG", "SITEELEV", "OBSGEO-B", "OBSGEO-L", "OBSGEO-H", "LAT-OBS", "LONG-OBS",
              "OBSERVER", "RA", "DEC", "OBJCTRA", "OBJCTDEC", "CENTALT", "CENTAZ", "AIRMASS", "DATE-LOC", "TELESCOP"}
    for p in FIX.iterdir():
        keys = set(read_header(p)) if p.suffix == ".fits" else {ln[:8].strip() for ln in p.read_text().splitlines()}
        assert not keys & banned, (p.name, keys & banned)


# ---- instrument files per camera -------------------------------------------------------------------------------------
def test_instrument_files_per_camera_never_cross() -> None:
    p585 = InstrumentProfile.load()
    p585.tilt_deg, p585.flip_x = -0.67, True
    p585.save()
    before = (app_dir() / "instrument_starex_lr.json").read_bytes()
    set_camera("asi533mm_pro")
    p533 = InstrumentProfile.load()
    assert p533.path.name == "instrument_starex_lr_asi533mm_pro.json"
    assert p533.name == "Star'Ex LR + ASI533MM" and not p533.has_dispersion and p533.tilt_deg is None
    assert not p533.flip_x  # nothing of the 585 profile
    p533.tilt_deg = 0.73
    p533.dispersion = {"coeffs_nm": [410.7, 0.15707], "order": 1, "date": "2026-11-27", "source": "test"}
    p533.save()
    assert (app_dir() / "instrument_starex_lr.json").read_bytes() == before  # untouched
    set_camera("asi585mm_pro")
    back = InstrumentProfile.load()
    assert back.tilt_deg == -0.67 and back.flip_x and back.dispersion == SEED_DISPERSION
    assert (app_dir() / "instrument_starex_lr.json").read_bytes() == before
    set_camera("asi533mm_pro")
    again = InstrumentProfile.load()
    assert again.tilt_deg == 0.73 and again.dispersion["coeffs_nm"] == [410.7, 0.15707]
    assert "camera_id" not in json.loads(again.path.read_text(encoding="utf-8"))


def test_533_crop_and_norm_inside_its_coverage() -> None:
    """crop_a / norm_a are in Å (kept): the 533 covers 3008 px × 1.57 Å/px ≈ 4700 Å; on the sample night the
    detector spans 4107–8833 Å, so the crop starts 200 Å below the blue edge (Response clips to the data) and the
    normalisation band is well inside."""
    prof = InstrumentProfile.for_camera("asi533mm_pro")
    lam0, disp = 4107.0, 1.5707
    lo, hi = lam0, lam0 + disp * 3007
    assert lo <= prof.norm_a[0] < prof.norm_a[1] <= hi
    assert prof.crop_a[1] <= hi and prof.crop_a[1] - prof.crop_a[0] < hi - lo


def test_session_records_the_camera(tmp_path: Path) -> None:
    set_camera("asi533mm_pro")
    s = Session.create(tmp_path / "pair")
    assert s.camera_id == "asi533mm_pro" and s.to_json()["camera"] == "asi533mm_pro"
    assert Session.load(tmp_path / "pair").camera_id == "asi533mm_pro"
    old = tmp_path / "old"
    old.mkdir()
    (old / "session.json").write_text(json.dumps({"schema": 2}), encoding="utf-8")
    assert Session.load(old).camera_id == "asi585mm_pro"  # sessions from before camera profiles


def test_wavelength_without_a_saved_solution_uses_the_blind_search() -> None:
    """The 533 has no seed: the Balmer search alone places the lines (synthetic 533 profile, 1.56 Å/px)."""
    from starextractor import synth
    from starextractor.core import wavelength as w

    set_camera("asi533mm_pro")
    x = np.arange(synth.W533, dtype=np.float64)
    prof = synth.balmer_533(x, 3000.0) + 50.0
    cal = w.calibrate(prof, None, "refine", mode_user=False)
    assert cal.status != "failed", cal.reason
    assert cal.solution.dispersion_a(1500) == pytest.approx(synth.DISP_533, rel=0.01)
    assert float(cal.solution.angstrom(0.0)) == pytest.approx(synth.LAM0_533, abs=3.0)
    assert not cal.prior["ok"] and "No saved solution" in cal.prior["message"]
    assert cal.mode_reason == "Fit freely: no saved solution for this camera yet"


def test_wavelength_params_without_a_saved_solution() -> None:
    from starextractor.core.wavelength_stage import params_of

    set_camera("asi533mm_pro")
    p = params_of(Session(None), InstrumentProfile.load())
    assert p["saved"] == [] and "blind" in p["saved_source"]


# ---- calibration frames that do not match the lights (Part 1.5) ------------------------------------------------------
def _master(lib, kind: str, gain: float, exptime: float, temp: float = -10.0):
    from starextractor.core.masters import Master

    m = Master(id=f"{kind}{gain:g}{exptime:g}", kind=kind, exptime=exptime, gain=gain, offset=20.0, temp=temp,
               size=(3008, 3008), binning=(1, 1), nframes=9, date="2025-07-06", created="2026-11-27",
               path=f"{kind}.fits", bias_subtracted=kind == "dark")
    lib.add(m)
    return m


def test_calibration_mismatch_is_never_silent(tmp_path: Path) -> None:
    """The sample set: lights gain 200 / 8 s, darks gain 100 / 20 s, bias gain 100. The plan says so in a warning
    and uses dark − bias (pedestal match), scaled by exposure and gain; nothing is applied silently."""
    from starextractor.core.masters import LightSettings, MasterLibrary, pick_calibration

    lib = MasterLibrary(tmp_path / "masters")
    _master(lib, "dark", 100.0, 20.0)
    _master(lib, "bias", 100.0, 0.001)
    light = LightSettings(8.0, 200.0, 20.0, -10.0, (3008, 3008), (1, 1), "2025-04-27")
    plan = pick_calibration(light, lib)
    codes = {i.code: i for i in plan.issues}
    assert "pedestal_match" in codes and codes["pedestal_match"].severity == "warning"
    assert "gain 100/offset 20, lights at 200/20" in codes["pedestal_match"].text
    assert plan.mode == "pedestal" and plan.dark_scale == pytest.approx(0.4)
    assert any(state == "warn" and "pedestal match" in text and "×0.4" in text for _k, state, text in plan.lines)
    # without a bias the mismatched dark cannot be used at all: an error, never a silent subtraction
    lib2 = MasterLibrary(tmp_path / "m2")
    _master(lib2, "dark", 100.0, 20.0).bias_subtracted = False
    plan2 = pick_calibration(light, lib2)
    assert any(i.code == "pedestal_needs_bias" and i.severity == "error" for i in plan2.issues)
    # a temperature outside the tolerance is an error too
    lib3 = MasterLibrary(tmp_path / "m3")
    _master(lib3, "dark", 200.0, 8.0, temp=0.0)
    plan3 = pick_calibration(light, lib3)
    assert any(i.code == "temp_mismatch" and "0.0 °C" in i.text for i in plan3.issues)


def test_masters_match_only_lights_read_the_same_way(tmp_path: Path) -> None:
    from starextractor.core.masters import LightSettings, MasterLibrary, pick_calibration

    lib = MasterLibrary(tmp_path / "masters")
    m = _master(lib, "dark", 200.0, 8.0)
    light = LightSettings(8.0, 200.0, 20.0, -10.0, (3008, 3008), (1, 1), "2025-04-27", xyswap=True)
    assert pick_calibration(light, lib).dark is None  # a master read as stored never fits transposed lights
    m.xyswap = True
    assert pick_calibration(light, lib).dark is m
    lib.save()
    saved = json.loads(lib.index_path.read_text(encoding="utf-8"))["masters"][0]
    assert saved["xyswap"] is True
    m.xyswap = False
    lib.save()
    assert "xyswap" not in json.loads(lib.index_path.read_text(encoding="utf-8"))["masters"][0]  # 585: as before


def test_camera_switch_seen_even_with_the_same_file_time(monkeypatch) -> None:
    """CI: two saves within one clock tick give settings.json the same mtime and size (the ids have equal length)."""
    import os

    from starextractor.core import cameras

    set_camera("asi533mm_pro")
    assert cameras.current_id() == "asi533mm_pro"
    st = (app_dir() / "settings.json").stat()
    set_camera("asi585mm_pro")
    os.utime(app_dir() / "settings.json", ns=(st.st_atime_ns, st.st_mtime_ns))  # the same time as before
    assert cameras.current_id() == "asi585mm_pro"
