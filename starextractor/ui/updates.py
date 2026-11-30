"""Settings › General › Updates and the worker that asks GitHub (core/updates.py, docs/UPDATES.md).

The check runs on a daemon thread, never in the app's job pool: closing the dialog or the app during a check never
waits for it (a late answer is dropped). The only thing this module ever opens is updates.DOWNLOAD_URL, in the
browser. Release notes go into a plain-text box: never rendered, never clickable.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from starextractor.core import updates as up
from starextractor.core.settings import Settings

from .widgets.common import StatusLine

PRIVACY = ("Checking contacts GitHub (github.com). GitHub sees your IP address, as with any web request. Nothing "
           "else is sent, and nothing is downloaded.")
AUTO_HINT = "Off by default. When on, the app contacts GitHub once a week; nothing is downloaded or installed."
INSTALL_HINT = "Download the installer and run it over your current version. Your settings and data stay."
CHECKING = "Checking for updates…"
# result kind → (StatusLine state, symbol): text and a symbol, never colour only
LOOK = {"checking": ("info", "…"), "up_to_date": ("ok", "✓"), "update_available": ("warn", "↑"),
        "newer_than_latest": ("info", "i"), "error": ("err", "!")}


def current_version() -> str:
    from starextractor import version

    return version()


def open_download_page() -> bool:
    """The fixed releases page in the default browser; never a URL from GitHub's answer."""
    return QDesktopServices.openUrl(QUrl(up.DOWNLOAD_URL))


class UpdateChecker(QObject):
    """One check at a time on a daemon thread; `done(Release | FetchError)` arrives on the GUI thread."""

    done = Signal(object)

    def __init__(self, transport: up.Transport | None = None) -> None:
        super().__init__()  # no parent: the thread keeps it alive; a closed dialog just stops listening
        self.transport = transport
        self.thread: threading.Thread | None = None

    @property
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self) -> bool:
        if self.busy:
            return False
        self.thread = threading.Thread(target=self._run, name="update-check", daemon=True)
        self.thread.start()
        return True

    def _run(self) -> None:
        result = up.fetch(self.transport)
        try:
            self.done.emit(result)
        except RuntimeError:  # the app is shutting down
            pass


def _muted(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "muted")
    lbl.setWordWrap(True)
    return lbl


class UpdatesSection(QWidget):
    """Your version, Check for updates, the weekly checkbox, Last checked, the privacy line and the result card."""

    def __init__(self, settings: Settings, parent: QWidget | None = None,
                 now: Callable[[], datetime] = up.utcnow, open_url: Callable[[], object] = open_download_page,
                 transport: up.Transport | None = None) -> None:
        super().__init__(parent)
        self.settings, self.now, self.open_url = settings, now, open_url
        self.current = current_version()
        self.result: up.Result | None = None
        self.state = "idle"
        self.checker = UpdateChecker(transport)
        self.checker.done.connect(self._on_done)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.version_label = QLabel(f"Your version: {self.current}")
        self.version_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row = QHBoxLayout()
        row.addWidget(self.version_label)
        row.addStretch(1)
        self.check_btn = QPushButton("Check for updates")
        self.check_btn.setAccessibleDescription(PRIVACY)
        self.check_btn.clicked.connect(self.check)
        row.addWidget(self.check_btn)
        lay.addLayout(row)
        self.privacy = _muted(PRIVACY)
        lay.addWidget(self.privacy)

        self.auto = QCheckBox("Check automatically once a week")
        self.auto.setChecked(bool(settings["update_auto"]))
        self.auto.setAccessibleDescription(AUTO_HINT)
        lay.addWidget(self.auto)
        self.auto_hint = _muted(AUTO_HINT)
        lay.addWidget(self.auto_hint)
        self.last = _muted(up.last_checked_text(settings))
        lay.addWidget(self.last)

        self.card = QFrame()
        self.card.setObjectName("updateCard")
        self.card.setProperty("role", "card")
        self.card.setFrameShape(QFrame.Shape.StyledPanel)
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)
        self.status = StatusLine("off", "")
        cl.addWidget(self.status)
        self.note = _muted("")
        cl.addWidget(self.note)
        self.notes_title = QLabel("What's new")
        self.notes_title.setStyleSheet("font-weight: 600;")
        cl.addWidget(self.notes_title)
        self.notes = QPlainTextEdit()  # plain text only: no HTML, no Markdown, no links, no images
        self.notes.setReadOnly(True)
        self.notes.setAccessibleName("What's new")
        self.notes.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                           | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.notes.setTabChangesFocus(True)
        self.notes.setFixedHeight(140)
        cl.addWidget(self.notes)
        buttons = QHBoxLayout()
        self.open_btn = QPushButton("Open download page")
        self.open_btn.setProperty("role", "primary")
        self.open_btn.setToolTip(up.DOWNLOAD_URL)
        self.open_btn.clicked.connect(self.open_download)
        self.remind_btn = QPushButton("Remind me later")
        self.remind_btn.clicked.connect(self.remind_later)
        self.skip_btn = QPushButton("Skip this version")
        self.skip_btn.clicked.connect(self.skip)
        self.unskip_btn = QPushButton("Stop skipping this version")
        self.unskip_btn.clicked.connect(self.stop_skipping)
        for b in (self.open_btn, self.remind_btn, self.skip_btn, self.unskip_btn):
            buttons.addWidget(b)
        buttons.addStretch(1)
        cl.addLayout(buttons)
        self.install_hint = _muted(INSTALL_HINT)
        cl.addWidget(self.install_hint)
        lay.addWidget(self.card)
        self._show(None)

    # ---- the check -------------------------------------------------------------------------------------------------
    def check(self) -> bool:
        if self.checker.busy:
            return False
        up.record_check(self.settings, self.now())
        self.last.setText(up.last_checked_text(self.settings))
        self.state = "checking"
        self.check_btn.setEnabled(False)
        self._show(None, checking=True)
        return self.checker.start()

    def _on_done(self, release: object) -> None:
        if not isinstance(release, (up.Release, up.FetchError)):
            release = up.FetchError("unexpected")
        self.check_btn.setEnabled(True)
        self.show_result(up.evaluate_with(self.settings, self.current, release, self.now(), manual=True))

    def show_result(self, result: up.Result) -> None:
        self.result = result
        self.state = result.kind
        self._show(result)

    def _show(self, r: up.Result | None, checking: bool = False) -> None:
        kind = "checking" if checking else (r.kind if r else "")
        self.card.setVisible(bool(kind))
        if kind:
            state, symbol = LOOK.get(kind, ("info", "·"))
            self.status.set(state, CHECKING if checking else (r.text if r else ""))
            self.status.icon.setText(symbol)
        available = r is not None and r.kind == "update_available"
        self.note.setText(r.note if r and available else "")
        self.note.setVisible(bool(self.note.text()))
        notes = r.release.notes if available and r and r.release else ""
        self.notes.setPlainText(notes)
        self.notes_title.setVisible(available and bool(notes))
        self.notes.setVisible(available and bool(notes))
        for w in (self.open_btn, self.remind_btn, self.install_hint):
            w.setVisible(available)
        self.skip_btn.setVisible(available and not (r and r.skipped))
        self.unskip_btn.setVisible(available and bool(r and r.skipped))

    # ---- the card's buttons ----------------------------------------------------------------------------------------
    def open_download(self) -> None:
        self.open_url()

    def remind_later(self) -> None:
        up.remind_later(self.settings, self.now())
        until = up.from_iso(self.settings["update_remind_after_utc"])
        self._say(f"Automatic checks don't remind you before {up.local_date(until)}." if until else "")

    def skip(self) -> None:
        if self.result is None or not self.result.latest:
            return
        up.skip_version(self.settings, self.result.latest)
        self.result.skipped = True
        self._show(self.result)
        self._say(f"Automatic checks won't show version {self.result.latest} again; a newer version shows.")

    def stop_skipping(self) -> None:
        up.stop_skipping(self.settings)
        if self.result is not None:
            self.result.skipped = False
            self._show(self.result)
        self._say("Automatic checks show this version again.")

    def _say(self, text: str) -> None:
        self.note.setText(text)
        self.note.setVisible(bool(text))

    def values(self) -> dict:
        return {"update_auto": self.auto.isChecked()}
