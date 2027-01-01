"""A disposable approval surface for one exact Live action. GUI thread only."""
from math import ceil
from time import monotonic

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from core import lyra_desktop as desktop, lyra_transport as api
from core.lyra_voice_actions import APPROVAL_TTL, Request
from gui.theme import C


def describe(request, access=None):
    if type(request) is not Request or not request.valid():
        raise api.Problem("Unsupported voice action.")
    if request.kind in ("project", "draft"):
        if access is None:
            raise api.Problem("Link a project in Hades Code first.")
        root = access.verify()
        if request.kind == "draft":
            return f"Copy to Hades Code draft · {root}\n{request.query}\nNo send or edit."
        return f"Scan locally · {root}" + (f"\nFind ‘{request.query}’" if request.query else "")
    if request.kind == "undo_move":
        if access is None:
            raise api.Problem("No window move to undo.")
        return access.label
    if request.kind in ("move","place"):
        from core.lyra_spaces import resolve
        app = resolve(request,access)
        verb = "Open or move" if request.kind == "place" else "Move"
        source = f" from workspace {request.origin}" if request.origin else ""
        return f"{verb} {app.name}{source} to workspace {request.workspace} · {desktop.launch_path(app)}"
    if request.kind == "launches":
        targets = [f"{app.name} · {desktop.launch_path(app)}" for app in request.apps]
        return "Open all · no arguments · start in home\n" + "\n".join(targets)
    if request.kind == "launch":
        path = desktop.launch_path(request.app)
        return f"Open {request.app.name} · {path}\nNo arguments · start in home"
    if request.kind == "status":
        return "Show local CPU, temperature, RAM and GPU readings"
    return f"Set this call’s voice volume to {request.percent}% · system unchanged"


class ActionReview(QWidget):
    """No shared Yes button. An older click cannot authorize a new proposal."""
    def __init__(self, call, request, description, access=None):
        home = call.window
        super().__init__(home._cmd_panel)
        self.call = call
        self.access = access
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
        if result != "approved once":
            self.call.window.local_actions.update_state(f"Voice action · {result}.")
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
        if (not call.can_review() or not self.isVisible() or not home.isVisible()
                or home.isMinimized() or monotonic() >= self.deadline
                or home.pending or call.grant.digest != api.reviewed()):
            self.dismiss("unavailable or expired")
            return
        request = self.request
        try:
            if request.kind=="undo_move":
                if self.access is not home.spaces.windows.undo_token:
                    self.dismiss("last move changed")
                    return
            elif request.kind=="move" and request.app is None:
                self.access = self.access.confirmed(home._recent_app)
            elif self.access is not None:
                from core.hades_workspace import stored
                if stored() != self.access or home._assistant_name != "HADES":
                    self.dismiss("project access changed")
                    return
            if request.kind == "draft" and home._input.text():
                self.dismiss("composer occupied")
                return
            if describe(request, self.access) != self.description:
                self.dismiss("target changed")
                return
        except (OSError, ValueError, RuntimeError, api.Problem):
            self.dismiss("target unavailable")
            return
        if not self.dismiss("approved once"):
            return
        call.approved += 1
        home.local_actions.update_state("Approved once · "+request.kind+".")
        if request.kind in ("move","place","undo_move"):
            home._place(request, self.access, call)
        elif request.kind in ("launch", "launches"):
            home._launch_apps(request.apps if request.kind == "launches" else (request.app,))
        elif request.kind == "project":
            home._scan_project(self.access, request.query, call=call)
        elif request.kind == "draft":
            home._draft_link = self.access
            home._input.setText("/code " + request.query)
            home._log.append_log("SYS: Draft ready. End Live and press Enter to review in Hades Code.")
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
