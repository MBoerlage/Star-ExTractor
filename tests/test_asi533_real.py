"""The real ASI533MM Pro samples (docs/ASI533MM, 553 MB, not committed; skipped when absent): the stack's
dispersion axis, the pipeline as far as it goes, the measured dispersion and the calibration mismatch
(docs/CAMERA_ASI533MM.md). The folder is only read."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from starextractor.core.settings import app_dir

ROOT = Path(__file__).resolve().parents[1] / "docs" / "ASI533MM"
pytestmark = [pytest.mark.realdata,
              pytest.mark.skipif(not (ROOT / "Target_Lights").is_dir(), reason="docs/ASI533MM not present")]


@pytest.fixture(scope="module")
def reduced(tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Masters, stack, geometry, extract and wavelength on the 12 lights with the camera set to the 533."""
    import os

    from starextractor.core.extract_stage import extract_job
    from starextractor.core.extract_stage import specs_for as extract_specs
    from starextractor.core.files_stage import build_masters_job, spec_from, stack_job, tolerances
    from starextractor.core.fitsio import read_image
    from starextractor.core.frames import BIAS, DARK, LIGHT, scan
    from starextractor.core.geometry_stage import geometry_job
    from starextractor.core.geometry_stage import specs_for as geometry_specs
    from starextractor.core.instrument import InstrumentProfile
    from starextractor.core.jobs import Ctx
    from starextractor.core.masters import LightSettings, MasterLibrary, group_for_masters, pick_calibration
    from starextractor.core.pair import load_pair, read_stack
    from starextractor.core.session import Session
    from starextractor.core.wavelength_stage import specs_for as wavelength_specs
    from starextractor.core.wavelength_stage import wavelength_job

    work = tmp_path_factory.mktemp("asi533")
    old = os.environ.get("STAREXTRACTOR_HOME")
    os.environ["STAREXTRACTOR_HOME"] = str(work / "home")
    try:
        (app_dir() / "settings.json").write_text(json.dumps({"camera": {"id": "asi533mm_pro"}}), encoding="utf-8")
        lib = MasterLibrary(work / "masters")
        tol = tolerances(None)
        groups = [(k, g) for k, sub in ((BIAS, "Biases"), (DARK, "darks/20sec"))
                  for g in group_for_masters(scan(ROOT / sub, k))]
        list(build_masters_job(Ctx(), groups, lib, "median", True, tol))
        lights = scan(ROOT / "Target_Lights", LIGHT)
        plan = pick_calibration(LightSettings.from_frames(lights), lib, tol)
        session = Session.create(work / "pair")
        specs = []
        for image in ("Target", "Reference"):
            sp, problem = spec_from(image, lights, {}, {}, "Snapshot", lib, tol)
            assert sp is not None, problem
            specs.append(sp)
        run = stack_job(Ctx(), specs, lib, session.folder)
        stack = read_image(session.folder / run.outputs["Target"])
        infos = {side: read_stack(session.folder / run.outputs[image]) for image, side in
                 (("Target", "target"), ("Reference", "reference"))}
        load_pair(session, infos, {"target": "Snapshot", "reference": "Snapshot"})
        profile = InstrumentProfile.load()
        images = ["Target", "Reference"]
        out: dict = {"plan": plan, "stack": stack, "profile": profile, "nlights": len(lights)}
        for sid, specs_fn, job in (("geometry", lambda: geometry_specs(session, images, profile, lib), geometry_job),
                                   ("extract", lambda: extract_specs(session, images, profile.bands), extract_job),
                                   ("wavelength", lambda: wavelength_specs(session, images, profile),
                                    wavelength_job)):
            sp, problems = specs_fn()
            assert not problems, problems
            r = job(Ctx(), sp if sid != "wavelength" else sp[0])
            for img, o in r.outputs.items():
                session.mark_image_done(sid, img, o, r.summaries.get(img, ""))
            out[sid] = r
        out["session"] = session
        yield out
    finally:
        if old is None:
            os.environ.pop("STAREXTRACTOR_HOME", None)
        else:
            os.environ["STAREXTRACTOR_HOME"] = old


def test_samples_are_14_bit_times_4() -> None:
    from starextractor.core.fitsio import read_image

    for sub in ("Biases", "darks/20sec", "Target_Lights"):
        for p in sorted((ROOT / sub).glob("*.fits")):
            assert not np.any(read_image(p).astype(np.int64) % 4), p.name


def test_stack_axis_x_and_its_transpose_y(reduced: dict) -> None:
    from starextractor.core.orientation import detect_dispersion_axis

    assert reduced["nlights"] == 12
    d = detect_dispersion_axis(reduced["stack"])
    assert d.axis == "x" and d.confident and d.confidence > 0.9 and d.position == pytest.approx(1773, abs=5)
    t = detect_dispersion_axis(reduced["stack"].T)
    assert t.axis == "y" and t.confident and t.confidence > 0.9


def test_calibration_mismatch_is_named(reduced: dict) -> None:
    plan = reduced["plan"]
    texts = [i.text for i in plan.issues]
    assert any("gain 100/offset 20, lights at 200/20" in t for t in texts), texts
    assert plan.mode == "pedestal" and plan.dark_scale == pytest.approx(0.4)


def test_pipeline_measures_the_dispersion(reduced: dict) -> None:
    """Blind Balmer search (no saved solution for the 533): Hγ Hβ Hα at about 1.571 Å/px, near the 1.56 Å/px
    estimate; the telluric O2 A band (7605 Å) lands on the deepest dip in the red."""
    assert reduced["profile"].path.name == "instrument_starex_lr_asi533mm_pro.json"
    w = reduced["wavelength"]
    log = "\n".join(w.log)
    assert "No saved solution for this camera yet" in log
    assert "3 lines" in (w.ribbon or w.summary)
    import re

    m = re.search(r"\+ ([0-9.]+) Å/px", log)
    assert m and float(m.group(1)) == pytest.approx(1.571, abs=0.01)
    assert float(m.group(1)) == pytest.approx(1.56, rel=0.02)  # the estimate holds within 2 %


def test_geometry_and_extract_ran(reduced: dict) -> None:
    assert "Tilt" in (reduced["geometry"].ribbon or "")
    assert "2 profiles" in (reduced["extract"].ribbon or reduced["extract"].summary)
