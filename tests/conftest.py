from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# The Plan screen shows times in the computer's time zone; the tests use McDonald Observatory (US Central), so the
# test run is pinned to that zone and gives the same result on any machine (GitHub's runners are on UTC).
os.environ["TZ"] = "CST6CDT"
if hasattr(time, "tzset"):
    time.tzset()
else:  # Windows: the C runtime caches the zone at its first use; re-read TZ
    import ctypes

    ctypes.cdll.ucrtbase._tzset()

EXAMPLE = ROOT / "example_spectra" / "novasrg2026"
PROJECTS = ROOT.parent / "projects"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Never read or write the real %APPDATA%\\StarExtractor during tests."""
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("STAREXTRACTOR_HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def _no_simbad_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test ever reaches SIMBAD: the real transport fails at once (tests pass their own fake transport)."""
    from starextractor.core import simbad

    def offline(*_a, **_k):
        raise ConnectionRefusedError("tests never go online")

    monkeypatch.setattr(simbad, "http_transport", offline)
    simbad.reset_memory()


# Wall-clock budgets: they measure speed, so they run alone, never next to parallel workers (tools/run_tests.py).
TIMING = {
    "test_splash.py::test_startup_budget_on_the_real_platform",
    "test_data_arch.py::test_scan_pairs_reads_logbooks_only_fast",
    "test_library.py::test_scan_speed_and_tab_open",
    "test_plan_conditions.py::test_recalculation_budget_in_the_card",
    "test_plan_moon.py::test_recalculation_still_under_budget",
    "test_publish.py::test_publish_opens_fast_and_confetti_keeps_the_frame_rate",
    "test_reference_catalogue.py::test_load_and_lookup_are_fast_and_offline",
    "test_runner.py::test_cancel_stops_job_quickly",
    "test_session.py::test_load_is_fast_and_reads_no_pixels",
    "test_targetcal.py::test_detector_finds_the_lines_rejects_the_hot_column_and_is_fast",
}


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    parallel = bool(os.environ.get("PYTEST_XDIST_WORKER"))
    no_data = not (EXAMPLE.exists() or PROJECTS.exists())
    for item in items:
        if f"{item.path.name}::{item.originalname}" in TIMING:
            item.add_marker(pytest.mark.timing)
            if parallel:
                item.add_marker(pytest.mark.skip(reason="speed budget: runs alone (pytest -m timing)"))
        if no_data and "realdata" in item.keywords:
            item.add_marker(pytest.mark.skip(reason="real sample data not present"))
