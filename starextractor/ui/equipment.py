"""Settings › Equipment: the camera (core/cameras.py), its profile, and the dispersion axis of a square sensor."""
from __future__ import annotations

from typing import Any

from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from starextractor.core import cameras

HINT = ("A square sensor gives no hint, so Auto looks for the long thin stripe. Check it on your first frame. "
        "Frames are rotated on load; the files are never changed.")
FOOTER = ("Each camera keeps its own geometry and wavelength solution, so switching never overwrites the other. "
          "Changing the camera restarts the open session.")
UNVERIFIED = "Not yet verified on real 533 frames."
AXES = (("auto", "Auto"), ("x", "Along X"), ("y", "Along Y"))


def _muted(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setProperty("role", "muted")
    lbl.setWordWrap(True)
    return lbl


def badge_text(prof: cameras.CameraProfile) -> str:
    return "✓ Verified" if prof.verified else "! Experimental"


def gain_text(prof: cameras.CameraProfile) -> str:
    if prof.verified:
        return "Frame header first (SharpCap), else bundled table"
    return "Frame header first (SharpCap), else ZWO published table"


def hcg_text(prof: cameras.CameraProfile) -> str:
    if prof.hcg_gain is None:
        return "none"
    return f"gain {prof.hcg_gain:g}" + ("" if prof.verified else " (to confirm)")


def dispersion_text(prof: cameras.CameraProfile) -> str:
    lo, hi = prof.disp_range_a_px
    return f"about {prof.expected_dispersion_a_px:.2f} Å/px; blind Balmer search {lo:g} to {hi:g} Å/px"


def last_frame_text(det: dict[str, Any]) -> str:
    """The "Last frame" readout from Auto's stored detection."""
    if not det:
        return "no frame checked yet. Auto uses along X until a light arrives"
    if det.get("ok"):
        return f"along {str(det.get('axis', 'x')).upper()}, clear stripe found"
    return "no clear stripe: Auto uses along X. Choose Along X or Along Y if that is wrong"


class EquipmentTab(QWidget):
    def __init__(self, settings: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        cam = dict(settings["camera"] or {})
        self._axes: dict[str, str] = dict(cam.get("axis") or {}) if isinstance(cam.get("axis"), dict) else {}
        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        title = QLabel("Camera")
        title.setStyleSheet("font-size: 15px; font-weight: 600;")
        lay.addWidget(title)
        row = QHBoxLayout()
        self.camera = QComboBox()
        for prof in cameras.REGISTRY.values():
            self.camera.addItem(prof.display_name, prof.id)
        self.camera.setCurrentIndex(max(0, self.camera.findData(cameras.current_id(settings))))
        row.addWidget(self.camera, 1)
        self.badge = QLabel()
        row.addWidget(self.badge)
        lay.addLayout(row)
        self.unverified = _muted(UNVERIFIED)
        lay.addWidget(self.unverified)

        self.card = QFrame()
        self.card.setProperty("role", "inner")
        card_lay = QVBoxLayout(self.card)
        card_lay.setContentsMargins(14, 12, 14, 12)
        head = QLabel("Camera profile")
        head.setStyleSheet("font-weight: 600;")
        card_lay.addWidget(head)
        self.profile_form = QFormLayout()
        self.profile_form.setSpacing(6)
        card_lay.addLayout(self.profile_form)
        self.rows: dict[str, QLabel] = {}
        lay.addWidget(self.card)

        self.axis_box = QWidget()
        ax = QVBoxLayout(self.axis_box)
        ax.setContentsMargins(0, 0, 0, 0)
        ax_title = QLabel("Dispersion axis")
        ax_title.setStyleSheet("font-size: 15px; font-weight: 600;")
        ax.addWidget(ax_title)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.axis_group = QButtonGroup(self)
        self.axis_group.setExclusive(True)
        self.axis_buttons: dict[str, QPushButton] = {}
        for i, (key, text) in enumerate(AXES):
            b = QPushButton(text)
            b.setCheckable(True)
            b.setProperty("seg", "first" if i == 0 else "last" if i == len(AXES) - 1 else "mid")
            self.axis_group.addButton(b)
            self.axis_buttons[key] = b
            seg.addWidget(b)
            b.clicked.connect(lambda _c=False, k=key: self._axis_chosen(k))
        seg.addStretch(1)
        ax.addLayout(seg)
        self.last_frame = QLabel()
        self.last_frame.setWordWrap(True)
        ax.addWidget(self.last_frame)
        ax.addWidget(_muted(HINT))
        lay.addWidget(self.axis_box)

        lay.addWidget(_muted(FOOTER))
        lay.addStretch(1)
        self.camera.currentIndexChanged.connect(lambda _i: self.refresh())
        self.refresh()

    # ---- state ---------------------------------------------------------------------------------------------------
    def camera_id(self) -> str:
        return str(self.camera.currentData())

    def profile(self) -> cameras.CameraProfile:
        return cameras.get(self.camera_id())

    def axis(self) -> str:
        """The chosen axis for the selected camera ("auto" when none was chosen)."""
        v = self._axes.get(self.camera_id(), "auto")
        return v if v in cameras.AXIS_CHOICES else "auto"

    def _axis_chosen(self, key: str) -> None:
        self._axes[self.camera_id()] = key

    def values(self) -> dict[str, Any]:
        cam = {k: v for k, v in dict(self.settings["camera"] or {}).items() if k not in ("id", "axis")}
        cam["id"] = self.camera_id()
        axes = {k: v for k, v in self._axes.items() if not cameras.get(k).fixed_dispersion_axis}
        if axes:
            cam["axis"] = axes
        return {"camera": cam}

    # ---- view ----------------------------------------------------------------------------------------------------
    def _set_rows(self, rows: list[tuple[str, str]]) -> None:
        while self.profile_form.rowCount():
            self.profile_form.removeRow(0)
        self.rows = {}
        for key, text in rows:
            lbl = QLabel(text)
            lbl.setWordWrap(True)
            self.rows[key] = lbl
            self.profile_form.addRow(f"{key}:", lbl)

    def refresh(self) -> None:
        prof = self.profile()
        self.badge.setText(badge_text(prof))
        self.badge.setProperty("role", "chip-ok" if prof.verified else "chip-warn")
        self.badge.style().unpolish(self.badge)
        self.badge.style().polish(self.badge)
        self.unverified.setVisible(not prof.verified)
        if prof.fixed_dispersion_axis:  # the condensed card: no axis control
            self._set_rows([
                ("Sensor", prof.sensor_text),
                ("ADC", prof.adc_text),
                ("Dispersion axis", f"along {prof.fixed_dispersion_axis.upper()} (fixed by the sensor shape)"),
            ])
            self.axis_box.hide()
        else:
            self._set_rows([
                ("Sensor", prof.sensor_text),
                ("ADC", prof.adc_text),
                ("Gain and noise", gain_text(prof)),
                ("HCG boundary", hcg_text(prof)),
                ("Expected dispersion", dispersion_text(prof)),
            ])
            self.axis_box.show()
            self.axis_buttons[self.axis()].setChecked(True)
            self.last_frame.setText("Last frame: " + last_frame_text(cameras.last_detection(None, prof.id)))
