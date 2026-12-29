"""A disposable approval surface for one exact Live action. GUI thread only."""
from math import ceil
from time import monotonic

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import lyra_desktop as desktop, lyra_transport as api
from core.lyra_voice_actions import APPROVAL_TTL, Request
from gui.theme import C


def describe(request):
    if type(request) is not Request or not request.valid():
        raise api.Problem("Unsupported voice action.")
    if request.kind == "launch":
        path = desktop.launch_path(request.app)
        return f"Open {request.app.name} · {path}\nNo arguments · start in home"
    if request.kind == "status":
        return "Show local CPU, temperature, RAM and GPU readings"
    return f"Set this call’s voice volume to {request.percent}% · system unchanged"


class ActionReview(QWidget):
    """No shared Yes button. An older click cannot authorize a new proposal."""
    def __init__(self, call, request, description):
        home = call.window
        super().__init__(home._cmd_panel)
        self.call = call
        self.request = request
        self.description = description
        self.deadline = monotonic() + APPROVAL_TTL
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.title = QLabel()
        self.title.setStyleSheet(f"color:{C.PRI}")
        layout.addWidget(self.title)
        target = QLabel(description)
        target.setTextFormat(Qt.TextFormat.PlainText)
        target.setWordWrap(True)
        target.setStyleSheet(f"color:{C.TEXT}")
        layout.addWidget(target)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.deny = QPushButton("Deny")
        self.approve = QPushButton("Allow once")
        self.approve.setAccessibleName("Allow once · "+description)
        for button in (self.deny, self.approve):
            button.setStyleSheet(home._BTN_DIM)
            button.setAutoDefault(False)
            button.setFixedHeight(29)
            buttons.addWidget(button)
        self.deny.clicked.connect(self.decline)
        self.approve.clicked.connect(self.accept)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.countdown)
        self.timer.start(500)
        self.countdown()
        home._cmd_panel.body.insertWidget(1, self)

    def dismiss(self, result):
        if self.call.review is not self:
            return False
        self.call.review = None
        self.timer.stop()
        self.hide()
        self.deleteLater()
        self.call.window._log.append_log(f"SYS: Voice · {self.request.kind} · {result}")
        return True

    def decline(self):
        self.dismiss("declined")

    def countdown(self):
        remaining = ceil(self.deadline - monotonic())
        if remaining <= 0:
            self.dismiss("expired")
        else:
            self.title.setText(f"LOCAL ACTION   /   {remaining}s")

    def accept(self):
        call = self.call
        if call.review is not self:
            return
        home = call.window
        call.check()
        if (not call.can_review() or not self.isVisible() or monotonic() >= self.deadline
                or home.pending or home.desktop_job or call.grant.digest != api.reviewed()):
            self.dismiss("unavailable or expired")
            return
        request = self.request
        try:
            if describe(request) != self.description:
                self.dismiss("target changed")
                return
        except (OSError, api.Problem):
            self.dismiss("target unavailable")
            return
        if not self.dismiss("approved once"):
            return
        if request.kind == "launch":
            home._launch_app(request.app)
        elif request.kind == "volume":
            home._voice_control.for_call(request.percent)
            home._log.append_log(f"SYS: Live volume · {home.voice_volume}% for this call.")
        elif request.kind == "status":
            from gui.metrics import _metrics
            data = _metrics.snapshot()
            temp = f"{data['tmp']:.0f} °C" if data["tmp"] >= 0 else "unavailable"
            home._show_content("Local system status",
                               f"CPU · {data['cpu']:.0f}%   /   {temp}\n"
                               f"RAM · {data['mem']:.0f}% in use\n\n{data['gpu_details']}")
            home._log.append_log("SYS: System status displayed locally.")
