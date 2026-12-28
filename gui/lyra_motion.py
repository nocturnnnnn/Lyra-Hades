"""Short, in-process crossfade between the two rendered HUD themes."""
from __future__ import annotations

from PyQt6.QtCore import QEasingCurve, QElapsedTimer, QEvent, Qt, QTimer
from PyQt6.QtGui import QPainter
from PyQt6.QtWidgets import QApplication, QWidget

from gui.look import LOOK


def _reduced_motion():
    hints = QApplication.styleHints()
    return (hasattr(hints, "accessibility") and
            hints.accessibility().motionPreference().name == "ReducedMotion")


class PersonaFade(QWidget):
    """Blend two cached Qt paint frames, never the screen or another window.

    The actual identity, microphone and input widgets stay live underneath.
    Only the two endpoints require a HUD render or stylesheet changes.
    """
    DURATION = 300
    MAX_PIXELS = 3_400_000

    def __init__(self, owner):
        super().__init__(owner.centralWidget())
        self.hide()
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._before = self._after = None
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._curve = QEasingCurve(QEasingCurve.Type.InOutSine)

    def _enabled(self):
        w = self.window()
        return (w.isVisible() and w.isActiveWindow() and not w.isMinimized()
                and w._muted and not getattr(w, "call", None)
                and LOOK.motion > 0 and not _reduced_motion()
                and w.hud._tmr.interval() < 250
                and w.width() * w.height() * w.devicePixelRatioF() ** 2 <= self.MAX_PIXELS)

    def switch(self, change):
        w = self.window()
        if (not self._enabled() or not w.hud.isVisible() or w._lock_screen.isVisible()
                or any(popup.isVisible() for popup in w._popups())):
            self.finish()
            change()
            return

        # On a reversal, start from the displayed blend, not the old endpoint.
        self._clock.start()
        root = self.parentWidget()
        before = self.grab() if self.isVisible() else root.grab()
        self.finish()
        change()
        if before.isNull() or not self._enabled():
            return
        after = root.grab()
        if after.isNull() or before.size() != after.size():
            return
        self._before, self._after = before, after
        self._progress = 0.
        self.setGeometry(root.rect())
        self.raise_()
        self.show()
        QApplication.instance().installEventFilter(self)
        self._timer.start(max(33, w.hud._tmr.interval()))

    def _tick(self):
        elapsed = self._clock.elapsed()
        if elapsed + self._timer.interval() // 2 >= self.DURATION or not self._enabled():
            self.finish()
            return
        self._progress = self._curve.valueForProgress(elapsed / self.DURATION)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawPixmap(0, 0, self._before)
        p.setOpacity(self._progress)
        p.drawPixmap(0, 0, self._after)
        p.end()

    def eventFilter(self, obj, event):
        # Never cover an interaction or hide a fresh Live/lock state.
        kind = event.type()
        w = self.window()
        if ((obj is w and kind in (QEvent.Type.Resize, QEvent.Type.Hide,
                                   QEvent.Type.WindowDeactivate, QEvent.Type.Close))
                or (kind == QEvent.Type.Show and obj is w._lock_screen)
                or kind == QEvent.Type.Shortcut
                or (kind in (QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress)
                    and isinstance(obj, QWidget) and obj is not w._title_lbl)):
            self.finish()
        return False

    def finish(self):
        if self._before is not None:
            QApplication.instance().removeEventFilter(self)
            self._timer.stop()
            self.hide()
            self._before = self._after = None
