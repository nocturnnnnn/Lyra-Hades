"""Opt-in Live calls can keep running in the tray. No wake or start path."""
from PyQt6.QtCore import Qt, QObject, pyqtSlot
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon
from gui.theme import C


def _icon(live):
    pix = QPixmap(48,48)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(C.BG))
    p.setPen(QPen(QColor(C.PRI),3))
    p.drawEllipse(2,2,44,44)
    p.setPen(QPen(QColor(C.RED if live else C.TEXT_DIM),4))
    p.drawRoundedRect(20,10,8,17,4,4)
    p.drawArc(14,13,20,20,180*16,180*16)
    p.drawLine(24,33,24,39)
    if not live:
        p.drawLine(10,38,38,10)
    p.end()
    return QIcon(pix)


class Background(QObject):
    def __init__(self, home):
        super().__init__(home)
        self.home = home
        self.session = None
        self.parked = False
        self.tray = QSystemTrayIcon(home)
        self.menu = QMenu(home)
        self.show = self.menu.addAction("Show dashboard")
        self.interrupt = self.menu.addAction("Interrupt reply")
        self.quieter = self.menu.addAction("Quieter · this call")
        self.louder = self.menu.addAction("Louder · this call")
        self.stop = self.menu.addAction("End Live · mic off")
        self.show.triggered.connect(self.restore)
        self.interrupt.triggered.connect(self.interrupt_current)
        self.quieter.triggered.connect(self.volume_down)
        self.louder.triggered.connect(self.volume_up)
        self.stop.triggered.connect(self.end)
        self.menu.addSeparator()
        self.status = self.menu.addAction("Microphone off")
        self.status.setEnabled(False)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self.activate)
        self.button = home.local_actions.background
        self.button.clicked.connect(self.park)

    @staticmethod
    def available():
        return (QApplication.platformName() in ("wayland", "xcb")
                and QSystemTrayIcon.isSystemTrayAvailable())

    def start(self, call):
        if not call.manual or not self.available() or call.reconnected or not call.grant:
            return
        self.session = call
        self.tray.setIcon(_icon(True))
        self.tray.setToolTip(self.home._assistant_name+" · LIVE · microphone on")
        self.stop.setEnabled(True)
        self.interrupt.setEnabled(True)
        self.quieter.setEnabled(True)
        self.louder.setEnabled(True)
        self.result("LIVE · mic on")
        self.tray.show()
        self.button.show()

    def result(self, text):
        if self.session and self.session is self.home.call:
            self.status.setText(f"Mic on · {self.home.voice_volume}% · {text}")
            self.tray.setToolTip(f"{self.home._assistant_name} · Live · microphone on\n{text}")

    @pyqtSlot()
    def interrupt_current(self):
        if self.session and self.session is self.home.call:
            self.session.interrupt()

    @pyqtSlot()
    def volume_down(self):
        self.adjust(-10)

    @pyqtSlot()
    def volume_up(self):
        self.adjust(10)

    def adjust(self, step):
        if self.session and self.session is self.home.call:
            self.home._voice_control.for_call(max(0, min(100, self.home.voice_volume + step)))
            self.result("Playback level changed for this call")

    def active(self, call):
        return (self.session is call and self.home.call is call and call.capturing
                and self.tray.isVisible() and self.available())

    @pyqtSlot()
    def park(self):
        if self.session and self.active(self.session):
            self.parked = True
            self.home.hide()

    def activate(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.restore()

    def shown(self):
        self.parked = False
        if not self.session:
            self.tray.hide()

    def shutdown(self):
        self.parked = False
        self.session = None
        self.tray.hide()

    @pyqtSlot()
    def restore(self):
        home = self.home
        self.parked = False
        home.showNormal() if home.isMinimized() else home.show()
        home.raise_()
        home.activateWindow()
        if self.session is None:
            self.tray.hide()

    @pyqtSlot()
    def end(self):
        if self.session is not None and self.session is self.home.call:
            self.session.end("You ended the call from the tray.")

    def finish(self, call):
        if self.session is not call:
            return
        self.session = None
        self.button.hide()
        self.stop.setEnabled(False)
        self.interrupt.setEnabled(False)
        self.quieter.setEnabled(False)
        self.louder.setEnabled(False)
        self.status.setText("Microphone off")
        if self.parked or self.home.isMinimized():
            self.tray.setIcon(_icon(False))
            self.tray.setToolTip(self.home._assistant_name+" · call ended · microphone off")
            if not self.available() or not self.tray.isVisible():
                self.restore()
        else:
            self.tray.hide()
