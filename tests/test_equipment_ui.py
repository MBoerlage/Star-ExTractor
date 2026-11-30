"""Settings › Equipment, the camera switch, Select's camera notice and the session camera notice."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from astropy.io import fits
from PySide6.QtGui import QImage
from pytestqt.qtbot import QtBot

from starextractor.core import cameras
from starextractor.core.session import Session
from starextractor.core.settings import Settings
from starextractor.ui import theme
from starextractor.ui.main_window import MainWindow
from starextractor.ui.settings_dialog import SettingsDialog


@pytest.fixture
def win(qtbot: QtBot) -> MainWindow:
    from PySide6.QtWidgets import QApplication

    theme.apply(QApplication.instance())
    w = MainWindow(session=Session(None))
    qtbot.addWidget(w)
    w.show()
    return w


def _dialog(qtbot: QtBot, settings: Settings | None = None) -> SettingsDialog:
    d = SettingsDialog(settings or Settings())
    qtbot.addWidget(d)
    return d


def _rows(d: SettingsDialog) -> dict[str, str]:
    return {k: v.text() for k, v in d.equipment.rows.items()}


def test_585_card_is_condensed_with_no_axis_control(qtbot: QtBot) -> None:
    d = _dialog(qtbot)
    assert [d.tabs.tabText(i) for i in range(d.tabs.count())] == ["General", "Equipment"]
    eq = d.equipment
    assert [eq.camera.itemText(i) for i in range(eq.camera.count())] == ["ZWO ASI585MM Pro", "ZWO ASI533MM Pro"]
    assert eq.camera_id() == "asi585mm_pro" and eq.badge.text() == "✓ Verified"
    assert _rows(d) == {"Sensor": "3840 × 2160 px, 2.9 µm pixels", "ADC": "12-bit, stored ×16 in 16-bit FITS",
                        "Dispersion axis": "along X (fixed by the sensor shape)"}
    assert eq.axis_box.isHidden() and eq.unverified.isHidden()


def test_533_card_badge_and_axis_control(qtbot: QtBot) -> None:
    d = _dialog(qtbot)
    eq = d.equipment
    eq.camera.setCurrentIndex(eq.camera.findData("asi533mm_pro"))
    assert eq.badge.text() == "! Experimental" and eq.badge.property("role") == "chip-warn"
    assert not eq.unverified.isHidden() and eq.unverified.text() == "Not yet verified on real 533 frames."
    rows = _rows(d)
    assert rows["Sensor"] == "3008 × 3008 px, 3.76 µm pixels"
    assert rows["ADC"] == "14-bit, stored ×4 in 16-bit FITS"
    assert rows["Gain and noise"] == "Frame header first (SharpCap), else ZWO published table"
    assert rows["HCG boundary"] == "gain 100 (to confirm)"
    assert rows["Expected dispersion"] == "about 1.56 Å/px; blind Balmer search 1.3 to 1.9 Å/px"
    assert not eq.axis_box.isHidden() and eq.axis_buttons["auto"].isChecked()
    assert eq.last_frame.text().startswith("Last frame: no frame checked yet")
    eq.axis_buttons["y"].click()
    v = d.values()
    assert isinstance(v, dict) and v["camera"] == {"id": "asi533mm_pro", "axis": {"asi533mm_pro": "y"}}
    eq.camera.setCurrentIndex(eq.camera.findData("asi585mm_pro"))
    assert eq.axis_box.isHidden()  # the 585 never shows the control


def test_last_frame_readout(qtbot: QtBot) -> None:
    cameras.save_detection({"axis": "y", "ok": True, "confidence": 1.0, "file": "a.fits"}, "asi533mm_pro")
    d = _dialog(qtbot)
    d.equipment.camera.setCurrentIndex(d.equipment.camera.findData("asi533mm_pro"))
    assert d.equipment.last_frame.text() == "Last frame: along Y, clear stripe found"
    cameras.save_detection({"axis": "x", "ok": False}, "asi533mm_pro")
    d.equipment.refresh()
    assert "no clear stripe: Auto uses along X" in d.equipment.last_frame.text()


def test_switch_asks_first_and_restarts_the_session(win: MainWindow, qtbot: QtBot, tmp_path: Path,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    pair = tmp_path / "pair"
    win.load_session(Session.create(pair).folder)
    assert win.session.folder == pair and win.profile.path.name == "instrument_starex_lr.json"
    asked: list[bool] = []

    def run(answer: bool) -> None:
        d = SettingsDialog(win.settings, win)
        qtbot.addWidget(d)
        d.equipment.camera.setCurrentIndex(d.equipment.camera.findData("asi533mm_pro"))
        monkeypatch.setattr(d, "confirm_camera", lambda: asked.append(answer) or answer)
        d.accept()
        if d.result():
            win.camera_switched("asi585mm_pro")

    run(False)  # cancelled: nothing changes
    assert asked == [False] and cameras.current_id(win.settings) == "asi585mm_pro" and win.session.folder == pair
    run(True)
    assert cameras.current_id() == "asi533mm_pro"
    assert win.session.folder is None  # restarted: no half-finished reduction under another camera
    assert win.profile.path.name == "instrument_starex_lr_asi533mm_pro.json"
    assert any("Camera: ASI585MM → ASI533MM" in ln for ln in win.session.log_lines)


def test_no_question_when_the_camera_stays(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    d = _dialog(qtbot)
    monkeypatch.setattr(d, "confirm_camera", lambda: pytest.fail("asked without a change"))
    d.accept()
    assert d.result()


def test_confirmation_text(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QMessageBox

    d = _dialog(qtbot)
    d.equipment.camera.setCurrentIndex(1)
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    assert not d.confirm_camera()
    box = d.last_confirm
    assert box.text() == "Change the camera from ASI585MM to ASI533MM?"
    assert "restarts the open session" in box.informativeText()
    assert [b.text() for b in box.buttons()] == ["Use ASI533MM", "Cancel"]
    for t in (box.text(), box.informativeText()):
        assert "please" not in t.lower() and "!" not in t


@pytest.mark.parametrize("palette", ["night", "red"])
def test_equipment_tab_has_no_green_or_blue(qtbot: QtBot, palette: str) -> None:
    from starextractor.ui import retheme

    cameras.save_detection({"axis": "x", "ok": True}, "asi533mm_pro")
    retheme.switch(palette)
    try:
        for cid in ("asi533mm_pro", "asi585mm_pro"):
            d = _dialog(qtbot)
            d.tabs.setCurrentIndex(1)
            d.equipment.camera.setCurrentIndex(d.equipment.camera.findData(cid))
            d.resize(760, 640)
            d.show()
            qtbot.wait(30)
            img = d.equipment.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
            a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
            px = a[:, : img.width(), [2, 1, 0]].astype(int)
            lit = px.sum(axis=2) > 24
            r, g, b = (px[..., i][lit] for i in range(3))
            if palette == "red":
                assert np.all(g <= 2) and np.all(b <= 2), cid
            else:
                assert np.all(g <= r + 2) and np.all(b <= r + 2), cid
            d.close()
    finally:
        retheme.switch("default")


# ---- Select: the frame's INSTRUME against the setting ----------------------------------------------------------------
def _stack(path: Path, instrume: str) -> Path:
    data = np.full((120, 400), 800.0, np.float32)
    data[58:63] += 2000.0
    h = fits.Header()
    h["INSTRUME"] = instrume
    h["OBJECT"] = "Synth"
    fits.PrimaryHDU(data, h).writeto(path)
    return path


def test_select_notice_for_another_known_camera(win: MainWindow, tmp_path: Path) -> None:
    fs = win.files_screen
    assert fs.camera_notice.isHidden()
    fs.cards["target"].set_file(_stack(tmp_path / "t.fits", "ZWO  asi533mm   PRO "))  # normalised before matching
    assert not fs.camera_notice.isHidden()
    assert fs.camera_notice_text.text() == ("This frame says ZWO ASI533MM Pro, but the camera setting is ASI585MM "
                                            "Pro. Gain and wavelength estimates may be off.")
    assert (fs.camera_use.text(), fs.camera_keep.text()) == ("Use ASI533MM", "Keep ASI585MM")
    assert cameras.current_id() == "asi585mm_pro"  # never switched silently
    fs.keep_camera()
    assert fs.camera_notice.isHidden() and cameras.current_id() == "asi585mm_pro"
    fs.cards["reference"].set_file(_stack(tmp_path / "r.fits", "ZWO ASI533MM Pro"))
    assert fs.camera_notice.isHidden()  # remembered for this session
    win._attach_session(Session(None))  # another session: asked again
    fs.cards["target"].set_file(tmp_path / "t.fits")
    assert not fs.camera_notice.isHidden()


def test_select_use_switches_and_keeps_the_boxes(win: MainWindow, tmp_path: Path) -> None:
    fs = win.files_screen
    t = _stack(tmp_path / "t.fits", "ZWO ASI533MM Pro")
    fs.cards["target"].set_file(t)
    fs.camera_use.click()
    assert cameras.current_id() == "asi533mm_pro" and fs.camera_notice.isHidden()
    assert fs.cards["target"].info is not None and fs.cards["target"].info.path == t
    assert win.profile.path.name == "instrument_starex_lr_asi533mm_pro.json"


def test_select_notice_for_an_unknown_camera(win: MainWindow, tmp_path: Path) -> None:
    fs = win.files_screen
    fs.cards["target"].set_file(_stack(tmp_path / "t.fits", "QHY600M"))
    assert not fs.camera_notice.isHidden()
    assert fs.camera_notice_text.text() == ("This frame says QHY600M, a camera without its own profile here. "
                                            "The ASI585MM settings are used.")
    assert fs.camera_use.isHidden() and fs.camera_keep.isHidden()
    fs.cards["target"].set_file(_stack(tmp_path / "ok.fits", "ZWO ASI585MM Pro"))
    assert fs.camera_notice.isHidden()


def test_no_notice_without_instrume(win: MainWindow, tmp_path: Path) -> None:
    fs = win.files_screen
    fs.cards["target"].set_file(_stack(tmp_path / "t.fits", ""))
    assert fs.camera_notice.isHidden()


# ---- a session made with another camera ------------------------------------------------------------------------------
def test_opening_a_session_of_another_camera_offers_to_switch(win: MainWindow, tmp_path: Path,
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    folder = Session.create(tmp_path / "pair533", camera_id="asi533mm_pro").folder
    seen: list[str] = []
    monkeypatch.setattr(win, "ask_camera_switch", lambda text, made, cur: seen.append(text) or False)
    win.load_session(folder)
    assert seen == ["This pair was reduced with the ZWO ASI533MM Pro, but the camera setting is ASI585MM. "
                    "Gain and wavelength estimates may be off."]
    assert cameras.current_id() == "asi585mm_pro"  # kept
    monkeypatch.setattr(win, "ask_camera_switch", lambda text, made, cur: True)
    win.load_session(folder)
    assert cameras.current_id() == "asi533mm_pro" and win.session.folder == folder  # switched, session kept
    seen.clear()
    monkeypatch.setattr(win, "ask_camera_switch", lambda text, made, cur: seen.append(text) or False)
    win.load_session(folder)
    assert seen == []  # same camera now


def test_headless_never_switches(win: MainWindow, tmp_path: Path) -> None:
    folder = Session.create(tmp_path / "pair533", camera_id="asi533mm_pro").folder
    win.hide()
    win.load_session(folder)
    assert cameras.current_id() == "asi585mm_pro"
    assert any("This pair was reduced with the ZWO ASI533MM Pro" in ln for ln in win.session.log_lines)
