"""Per-persona Live output gain. The microphone and system mixer are independent."""
from PyQt6.QtCore import QSignalBlocker, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QSlider, QWidget

from core.personas import HADES, LYRA
from gui.style import px_font
from gui.theme import C
from memory import config_manager as config


class VoiceVolume(QWidget):
    save_failed = pyqtSignal()

    def __init__(self, name, parent):
        super().__init__(parent)
        saved = config.load_api_keys().get("voice_volumes")
        self._levels = {}
        for role in (LYRA, HADES):
            value = saved.get(role.name) if isinstance(saved, dict) else None
            self._levels[role.name] = value if type(value) is int and 0 <= value <= 100 else 55

        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        label = QLabel("VOICE VOLUME")
        label.setFont(px_font(11, spacing=.6))
        label.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        row.addWidget(label)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setMinimumHeight(24)
        self.slider.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.slider.setStyleSheet(
            f"QSlider::groove:horizontal {{ background: {C.BORDER_B}; height: 4px; border-radius: 2px; }}"
            f"QSlider::sub-page:horizontal {{ background: {C.PRI}; border-radius: 2px; }}"
            f"QSlider::handle:horizontal {{ background: {C.PRI}; width: 14px; margin: -5px 0; border-radius: 7px; }}"
            f"QSlider::handle:horizontal:focus, QSlider::handle:horizontal:hover {{ background: {C.WHITE}; }}")
        label.setBuddy(self.slider)
        row.addWidget(self.slider, 1)
        self.percent = QLabel()
        self.percent.setFont(px_font(12, mono=True))
        self.percent.setFixedWidth(self.percent.fontMetrics().horizontalAdvance("100%") + 2)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.percent.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        row.addWidget(self.percent)

        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.timeout.connect(self.flush)
        self._dirty = False
        self._temporary = False
        self.select(name)
        self.slider.valueChanged.connect(self._changed)

    def level_for(self, name):
        return self._levels[name]

    def select(self, name):
        role = config.live_persona(name)
        self._name = role.name
        self.value = self._levels[self._name]
        with QSignalBlocker(self.slider):
            self.slider.setValue(self.value)
        self.percent.setText(f"{self.value}%")
        self.slider.setAccessibleName(f"{role.name.title()} Live voice volume, percent")
        self.slider.setToolTip(f"{role.name.title()} · {role.voice} playback only. At 0% the microphone stays unchanged.")

    def for_call(self, value):
        """Only change the live mixer, never the persistent profile."""
        with QSignalBlocker(self.slider):
            self.slider.setValue(value)
        self._temporary = True
        self.value = value
        self.percent.setText(f"{value}%")
        self.slider.setToolTip("Temporary Live volume. Moving this slider saves a new preference.")

    def end_call(self):
        if self._temporary:
            self._temporary = False
            self.select(self._name)

    def _changed(self, value):
        self._temporary = False
        self.slider.setToolTip("Live voice volume. This slider saves a preference.")
        self.value = self._levels[self._name] = value
        self.percent.setText(f"{value}%")
        self._dirty = True
        self._save.start(300)

    def flush(self):
        self._save.stop()
        if self._dirty:
            try:
                config.update_config(voice_volumes=dict(self._levels))
            except OSError:
                self.save_failed.emit()
            else:
                self._dirty = False
