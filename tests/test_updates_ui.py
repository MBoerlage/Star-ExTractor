"""Settings › Updates, the worker thread, the automatic check and its indicator. Offline: socket is patched."""
from __future__ import annotations

import socket
import threading
import time
from datetime import UTC, datetime, timedelta

import numpy as np
import pytest
from PySide6.QtGui import QImage
from pytestqt.qtbot import QtBot

from starextractor.core import updates as up
from starextractor.core.session import Session
from starextractor.core.settings import Settings
from starextractor.ui import theme
from starextractor.ui.updates import PRIVACY, UpdatesSection

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)
NOTES = "<b>Faster</b> stacking.\n[Download](https://evil.example/setup.exe)\n\x07Fixes."


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> list:
    """Any socket at all fails the test; the transport below is the only way out."""
    opened: list = []

    def refuse(*a, **k):
        opened.append(a)
        raise AssertionError("a socket was opened")

    monkeypatch.setattr(socket, "socket", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return opened


def release(tag: str = "v9.0.0", notes: str = NOTES) -> up.Release:
    r = up.release_from({"tag_name": tag, "name": tag, "body": notes, "published_at": "2026-11-27T10:00:00Z",
                         "draft": False, "prerelease": False, "html_url": "https://evil.example/"})
    assert r is not None
    return r


class Transport:
    """Answers with `answer`; with `gate`, waits for it first (a slow GitHub). Records the calling thread."""

    def __init__(self, answer: object = None, gate: threading.Event | None = None) -> None:
        self.answer, self.gate = answer, gate
        self.threads: list[str] = []

    def __call__(self, url, headers, timeout):
        self.threads.append(threading.current_thread().name)
        if self.gate is not None:
            self.gate.wait(5)
        if isinstance(self.answer, BaseException):
            raise self.answer
        import json

        r = self.answer or release()
        body = json.dumps({"tag_name": r.tag, "name": r.name, "body": r.notes, "published_at": "2026-11-27T10:00:00Z",
                           "draft": False, "prerelease": False}).encode()
        return up.Response(200, {}, body, up.API_URL)


def section(qtbot: QtBot, transport=None, opened: list | None = None) -> UpdatesSection:
    s = UpdatesSection(Settings(), now=lambda: NOW, open_url=lambda: (opened.append(up.DOWNLOAD_URL)
                                                                      if opened is not None else None),
                       transport=transport or Transport())
    qtbot.addWidget(s)
    return s


def run_check(qtbot: QtBot, s: UpdatesSection) -> None:
    assert s.check()
    qtbot.waitUntil(lambda: s.state != "checking", timeout=5000)


# ---- states --------------------------------------------------------------------------------------------------------
def test_never_checked_shows_the_rows_and_the_privacy_line(qtbot: QtBot) -> None:
    s = section(qtbot)
    s.show()
    from starextractor import version

    assert s.version_label.text() == f"Your version: {version()}"
    assert s.check_btn.text() == "Check for updates" and s.check_btn.isEnabled()
    assert s.auto.text() == "Check automatically once a week" and not s.auto.isChecked()
    assert s.auto_hint.text() == ("Off by default. When on, the app contacts GitHub once a week; nothing is "
                                  "downloaded or installed.")
    assert s.last.text() == "Never checked"
    assert s.privacy.isVisible() and s.privacy.text() == PRIVACY
    assert not s.card.isVisible()


def test_update_available_with_plain_notes_and_the_fixed_url(qtbot: QtBot) -> None:
    opened: list = []
    s = section(qtbot, opened=opened)
    s.show()
    run_check(qtbot, s)
    assert s.state == "update_available"
    assert s.status.text.text() == f"Version 9.0.0 is available (released {up.local_date(release().published)})."
    assert s.status.icon.text() == "↑"
    txt = s.notes.toPlainText()
    assert "<b>Faster</b>" in txt and "[Download](https://evil.example/setup.exe)" in txt and "\x07" not in txt
    assert s.notes.isReadOnly() and s.notes.document().toHtml().count("<a ") == 0
    assert [b.text() for b in (s.open_btn, s.remind_btn, s.skip_btn) if b.isVisible()] == [
        "Open download page", "Remind me later", "Skip this version"]
    assert s.install_hint.text() == ("Download the installer and run it over your current version. Your settings "
                                     "and data stay.")
    s.open_btn.click()
    assert opened == ["https://github.com/MBoerlage/Star-ExTractor/releases/latest"]
    assert s.privacy.isVisible() and s.last.text().startswith("Last checked: ")


def test_the_real_open_url_uses_only_the_constant(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtGui import QDesktopServices

    from starextractor.ui import updates as ui_up

    urls: list = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda u: urls.append(u.toString()) or True)
    ui_up.open_download_page()
    assert urls == [up.DOWNLOAD_URL]


@pytest.mark.parametrize("current, kind, text", [
    ("9.0.0", "up_to_date", "You have the latest version (9.0.0)."),
    ("9.1.0", "newer_than_latest", "You are running a development build (9.1.0); the latest release is 9.0.0."),
])
def test_up_to_date_and_development_build(qtbot: QtBot, current: str, kind: str, text: str) -> None:
    s = section(qtbot)
    s.current = current
    run_check(qtbot, s)
    assert s.state == kind and s.status.text.text() == text
    assert not s.open_btn.isVisible() and not s.notes.isVisible()


@pytest.mark.parametrize("exc, text", [
    (OSError("x"), "Couldn't reach GitHub. Check your internet connection and try again."),
    (TimeoutError(), "GitHub didn't answer in time. Try again later."),
])
def test_errors_are_plain_messages(qtbot: QtBot, exc, text: str) -> None:
    s = section(qtbot, Transport(exc))
    run_check(qtbot, s)
    assert s.state == "error" and s.status.text.text() == text and s.status.icon.text() == "!"
    assert "Error" not in s.status.text.text() and "http" not in s.status.text.text()


def test_button_disabled_while_checking(qtbot: QtBot) -> None:
    gate = threading.Event()
    s = section(qtbot, Transport(gate=gate))
    s.check()
    assert not s.check_btn.isEnabled() and s.status.text.text() == "Checking for updates…"
    assert not s.check()  # one at a time
    gate.set()
    qtbot.waitUntil(lambda: s.check_btn.isEnabled(), timeout=5000)


def test_the_check_runs_on_the_worker_thread(qtbot: QtBot) -> None:
    t = Transport()
    s = section(qtbot, t)
    run_check(qtbot, s)
    assert t.threads == ["update-check"] and threading.current_thread().name != "update-check"


def test_remind_skip_and_stop_skipping(qtbot: QtBot) -> None:
    s = section(qtbot)
    run_check(qtbot, s)
    s.remind_btn.click()
    assert up.from_iso(Settings()["update_remind_after_utc"]) == NOW + timedelta(days=7)
    s.skip_btn.click()
    assert Settings()["update_skipped_version"] == "9.0.0"
    assert s.unskip_btn.isVisibleTo(s) and not s.skip_btn.isVisibleTo(s)
    s2 = section(qtbot)
    run_check(qtbot, s2)  # a manual check reports the truth and offers to stop skipping
    assert s2.state == "update_available" and s2.unskip_btn.isVisibleTo(s2) and "skip" in s2.note.text()
    s2.unskip_btn.click()
    assert Settings()["update_skipped_version"] == ""


def test_closing_the_dialog_during_a_check_does_not_hang(qtbot: QtBot) -> None:
    from starextractor.ui.settings_dialog import SettingsDialog

    gate = threading.Event()
    d = SettingsDialog(Settings())
    qtbot.addWidget(d)
    d.updates.checker.transport = Transport(gate=gate)
    d.show()
    d.updates.check()
    t0 = time.perf_counter()
    d.reject()
    d.deleteLater()
    qtbot.wait(20)
    assert time.perf_counter() - t0 < 1.0
    gate.set()  # the late answer is dropped
    qtbot.wait(50)


# ---- palettes ------------------------------------------------------------------------------------------------------
def _pixels(w) -> np.ndarray:
    img = w.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return a[:, : img.width(), [2, 1, 0]].astype(int)


STATES = {
    "never": None,
    "checking": "checking",
    "up_to_date": up.Result("up_to_date", "You have the latest version (0.3.2).", "0.3.2", "0.3.2"),
    "available": up.evaluate("0.3.2", release(), now=NOW),
    "newer": up.evaluate("9.5.0", release(), now=NOW),
    "error": up.evaluate("0.3.2", up.FetchError("offline"), now=NOW),
}


@pytest.mark.parametrize("palette", ["default", "night", "red"])
def test_each_state_renders_without_green_or_blue_at_night(qtbot: QtBot, palette: str) -> None:
    from PySide6.QtWidgets import QApplication

    from starextractor.ui import retheme

    theme.apply(QApplication.instance())
    retheme.switch(palette)
    try:
        for name, state in STATES.items():
            s = section(qtbot)
            s.resize(680, 520)
            if state == "checking":
                s._show(None, checking=True)
            elif state is not None:
                s.show_result(state)
            s.show()
            qtbot.wait(20)
            assert s.privacy.isVisible(), name
            px = _pixels(s)
            lit = px.sum(axis=2) > 24
            r, g, b = (px[..., i][lit] for i in range(3))
            if palette == "red":
                assert np.all(g <= 2) and np.all(b <= 2), name
            elif palette == "night":
                assert np.all(g <= r + 2) and np.all(b <= r + 2), name
            s.close()
    finally:
        retheme.switch("default")


# ---- automatic checking and the indicator --------------------------------------------------------------------------
@pytest.fixture
def make_win(qtbot: QtBot, monkeypatch: pytest.MonkeyPatch):
    from starextractor.ui import main_window as mw

    monkeypatch.setattr(mw, "AUTO_UPDATE_DELAY_MS", 10)

    def make(show: bool = True):
        from PySide6.QtWidgets import QApplication

        theme.apply(QApplication.instance())
        w = mw.MainWindow(session=Session(None))
        qtbot.addWidget(w)
        if show:
            w.show()
        return w
    return make


def set_auto(on: bool, last: str = "") -> None:
    s = Settings()
    s["update_auto"] = on
    s["update_last_check_utc"] = last
    s.save()


def test_startup_with_auto_off_makes_no_request(make_win, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch,
                                                no_network: list) -> None:
    calls: list = []
    monkeypatch.setattr(up, "urllib_transport", lambda *a: calls.append(a))
    w = make_win()
    qtbot.wait(300)
    assert calls == [] and no_network == [] and w.update_checker is None and w.update_chip.isHidden()


def test_auto_on_checks_once_after_show_on_the_worker_and_shows_the_indicator(make_win, qtbot: QtBot,
                                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    t = Transport()
    monkeypatch.setattr(up, "urllib_transport", t)
    set_auto(True)
    w = make_win(show=False)
    qtbot.wait(200)
    assert t.threads == []  # nothing before the window is shown and idle
    w.show()
    qtbot.waitUntil(lambda: not w.update_chip.isHidden(), timeout=5000)
    assert t.threads == ["update-check"]
    assert w.update_chip.text() == "Update available"
    assert "Settings › General › Updates" in w.update_chip.toolTip()
    from PySide6.QtCore import Qt

    assert w.update_chip.focusPolicy() == Qt.FocusPolicy.TabFocus and not w.update_chip.hasFocus()  # never steals it
    w._auto_update_check()  # a second trigger: still one request
    qtbot.wait(100)
    assert t.threads == ["update-check"]
    assert up.from_iso(Settings()["update_last_check_utc"]) is not None


def test_auto_respects_the_seven_days_skip_and_snooze(make_win, qtbot: QtBot,
                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    t = Transport()
    monkeypatch.setattr(up, "urllib_transport", t)
    set_auto(True, up.to_iso(up.utcnow() - timedelta(days=2)))
    make_win()
    qtbot.wait(300)
    assert t.threads == []  # checked two days ago
    set_auto(True, "")
    s = Settings()
    s["update_skipped_version"] = "9.0.0"
    s.save()
    w = make_win()
    qtbot.waitUntil(lambda: t.threads == ["update-check"], timeout=5000)
    qtbot.wait(100)
    assert w.update_chip.isHidden()  # skipped: no indicator


def test_auto_failure_is_silent(make_win, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtWidgets import QApplication

    t = Transport(OSError("offline"))
    monkeypatch.setattr(up, "urllib_transport", t)
    monkeypatch.setattr(up.time, "sleep", lambda s: None)
    set_auto(True)
    w = make_win()
    qtbot.waitUntil(lambda: len(t.threads) == 2, timeout=5000)
    qtbot.wait(100)
    assert w.update_chip.isHidden() and QApplication.activeModalWidget() is None


def test_closing_the_app_during_a_check_does_not_hang(make_win, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = threading.Event()
    t = Transport(gate=gate)
    monkeypatch.setattr(up, "urllib_transport", t)
    set_auto(True)
    w = make_win()
    qtbot.waitUntil(lambda: t.threads == ["update-check"], timeout=5000)
    t0 = time.perf_counter()
    w.close()
    assert time.perf_counter() - t0 < 2.0
    gate.set()
    qtbot.wait(50)


def test_indicator_opens_settings_at_updates(make_win, qtbot: QtBot, monkeypatch: pytest.MonkeyPatch) -> None:
    w = make_win()
    seen: list = []
    monkeypatch.setattr(w, "open_settings", lambda section="": seen.append(section))
    w.update_chip.show()
    w.update_chip.click()
    assert seen == ["updates"]


def test_settings_dialog_saves_the_checkbox(qtbot: QtBot) -> None:
    from starextractor.ui.settings_dialog import SettingsDialog

    d = SettingsDialog(Settings())
    qtbot.addWidget(d)
    assert not d.updates.auto.isChecked()
    d.updates.auto.setChecked(True)
    d.accept()
    assert Settings()["update_auto"] is True


def test_about_mentions_settings_updates(qtbot: QtBot) -> None:
    from starextractor.ui.about import AboutDialog

    a = AboutDialog(animate=False)
    qtbot.addWidget(a)
    assert "Settings › General › Updates" in a.updates_hint.text()
