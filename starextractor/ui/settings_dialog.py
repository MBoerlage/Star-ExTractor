"""Settings dialog: only settings that change what the app does. General: data locations, SIMBAD server, VSX
endpoint, start-up and, at the bottom, updates. Equipment: the camera and its dispersion axis (ui/equipment.py).
Master tolerances live in Acquisition > Pre Processing settings. Observer, site and the equipment text for AAVSO
live on the Export tab."""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from starextractor.core.settings import Settings, app_dir
from starextractor.core.vsx import DEFAULT_URL

DEFAULT_VSX = DEFAULT_URL


def _muted(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "muted")
    lbl.setWordWrap(True)
    return lbl



class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent: QWidget | None = None, section: str = "") -> None:
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(720)
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setSpacing(12)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        self.body = QWidget()  # the General tab; scrolls when the screen is too low for it
        lay = QVBoxLayout(self.body)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(12)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.body)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tabs.addTab(self.scroll, "General")
        from .equipment import EquipmentTab

        self.equipment = EquipmentTab(settings, self)
        self.tabs.addTab(self.equipment, "Equipment")
        form = QFormLayout()
        form.setSpacing(10)

        from .data_locations import DataLocations

        title = QLabel("Data locations")
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        lay.addWidget(title)
        self.locations = DataLocations(settings, self)
        lay.addWidget(self.locations)

        from starextractor.core import simbad

        self.simbad_server = QComboBox()
        for key, label in simbad.SERVERS.items():
            self.simbad_server.addItem(label, key)
        self.simbad_server.setCurrentIndex(max(0, self.simbad_server.findData(simbad.prefs(settings)["server"])))
        form.addRow("SIMBAD server", self.simbad_server)
        form.addRow("", _muted("Automatic asks SIMBAD in Strasbourg first and its mirror at CfA Harvard when "
                               "Strasbourg does not answer (then the Sesame name resolver). A chosen server is "
                               "asked first; the others stay as fallback. Used only when you press SIMBAD."))
        self.clear_simbad = QPushButton("Clear SIMBAD cache")
        self.clear_simbad.clicked.connect(self._clear_simbad)
        self.clear_simbad.setEnabled((app_dir() / simbad.CACHE_FILE).exists())
        form.addRow("", self.clear_simbad)

        self.vsx = QLineEdit(settings["vsx_api_url"] or DEFAULT_VSX)
        reset = QPushButton("Default")
        reset.clicked.connect(lambda: self.vsx.setText(DEFAULT_VSX))
        vrow = QHBoxLayout()
        vrow.addWidget(self.vsx, 1)
        vrow.addWidget(reset)
        form.addRow("VSX lookup address", vrow)
        form.addRow("", _muted("Unofficial AAVSO interface; {name} is replaced by the object name. "
                               "Used only when you press Check VSX name."))
        self.clear_vsx = QPushButton("Clear VSX cache")
        self.clear_vsx.clicked.connect(self._clear_vsx)
        self.clear_vsx.setEnabled((app_dir() / "vsx_cache.json").exists())
        form.addRow("", self.clear_vsx)
        from .screens.export_publish import celebrate_enabled

        self.celebrate = QCheckBox("Celebrate saves")
        self.celebrate.setChecked(celebrate_enabled(settings))
        form.addRow("Export", self.celebrate)
        form.addRow("", _muted("A short confetti burst on a tile in Export → Publish after a successful save. "
                               "Off by default when Windows is set to show fewer animations."))
        self.splash = QCheckBox("Show splash screen")
        self.splash.setChecked(bool((settings["ui"] or {}).get("splash", True)))
        form.addRow("Start-up", self.splash)
        form.addRow("", _muted("The Star ExTractor image while the app starts (dimmed in the night palettes). "
                               "Takes effect at the next start; --no-splash also turns it off for one start."))
        lay.addLayout(form)

        from .updates import UpdatesSection

        self.updates_title = QLabel("Updates")
        self.updates_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        lay.addWidget(self.updates_title)
        self.updates = UpdatesSection(settings, self)
        lay.addWidget(self.updates)
        lay.addStretch(1)

        self.error = QLabel("")
        self.error.setProperty("role", "warn")
        self.error.setWordWrap(True)
        outer.addWidget(self.error)
        folder = QPushButton("Open settings folder")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_dir()))))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(folder)
        bottom.addStretch(1)
        bottom.addWidget(buttons)
        outer.addLayout(bottom)

        self.section = section

    def showEvent(self, e) -> None:
        super().showEvent(e)
        self.fit_to_screen()  # the styled buttons are taller than the size estimated before the style applied
        if self.section == "updates":  # opened from the Update available chip
            self.tabs.setCurrentWidget(self.scroll)
            self.scroll.ensureWidgetVisible(self.updates, 0, 40)
            self.updates.check_btn.setFocus()

    def fit_to_screen(self) -> None:
        """As tall as the tallest tab, at most 90 % of the screen (General scrolls)."""
        screen = self.screen() or QApplication.primaryScreen()
        avail = screen.availableGeometry().height() if screen else 900
        chrome = self.height() - self.scroll.viewport().height()
        content = max(self.body.sizeHint().height(), self.equipment.sizeHint().height())
        want = content + max(chrome, 120)
        self.resize(max(self.width(), self.minimumWidth()), min(want, int(avail * 0.9)))

    def _clear_simbad(self) -> None:
        from starextractor.core.simbad import CACHE_FILE

        (app_dir() / CACHE_FILE).unlink(missing_ok=True)
        self.clear_simbad.setEnabled(False)

    def _clear_vsx(self) -> None:
        (app_dir() / "vsx_cache.json").unlink(missing_ok=True)
        self.clear_vsx.setEnabled(False)

    def values(self) -> dict | str:
        """New settings values, or a message saying what is wrong."""
        vsx = self.vsx.text().strip()
        if "{name}" not in vsx or not vsx.startswith(("http://", "https://")):
            return "The VSX address must start with http(s):// and contain {name}."
        return {
            **self.locations.values(),
            "vsx_api_url": "" if vsx == DEFAULT_VSX else vsx,
            "celebrate_saves": self.celebrate.isChecked(),
            "simbad": {**(self.settings["simbad"] or {}), "server": self.simbad_server.currentData()},
            "ui": {**(self.settings["ui"] or {}), "splash": self.splash.isChecked()},  # keeps the palette
            **self.equipment.values(),
            **self.updates.values(),
        }

    def camera_changed(self) -> bool:
        from starextractor.core import cameras

        return self.equipment.camera_id() != cameras.current_id(self.settings)

    def confirm_camera(self) -> bool:
        """Switching camera restarts the open session: ask first (never under a half-finished reduction)."""
        from starextractor.core import cameras

        new, old = self.equipment.profile(), cameras.current(self.settings)
        box = QMessageBox(QMessageBox.Icon.Question, "Change camera",
                          f"Change the camera from {old.short_name} to {new.short_name}?",
                          QMessageBox.StandardButton.NoButton, self)
        box.setInformativeText("This restarts the open session: the pair you are working on is closed, and you "
                               "can open it again from the pair menu. Each camera keeps its own geometry and "
                               "wavelength solution.")
        change = box.addButton(f"Use {new.short_name}", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        self.last_confirm = box
        box.exec()
        return box.clickedButton() is change

    def accept(self) -> None:
        v = self.values()
        if isinstance(v, str):
            self.error.setText(v)
            return
        if self.camera_changed() and not self.confirm_camera():
            return
        self.settings.data.update(v)
        self.settings.save()
        super().accept()
