"""One local controller for desktop commands, Live, and the window picker."""
from PyQt6.QtCore import QObject

from core import lyra_desktop as desktop, lyra_spaces as spaces
from core.lyra_transport import Problem
from core.lyra_voice_actions import Request
from core.lyra_window_map import WindowMap
from gui.lyra_workers import bridge


def _available_apps():
    for app in desktop.REGISTERED:
        try:
            desktop.launch_path(app)
        except Problem:
            continue
        yield app


class WorkspaceControl(QObject):
    def __init__(self, home):
        super().__init__(home)
        self.home = home
        self.windows = WindowMap()
        self.panel = self.scan = self.job = self.owner = None
        self.from_panel = False
        self.offered_undo = None

    def open(self):
        if self.panel is not None:
            self.panel.raise_()
            self.panel.activateWindow()
            return
        from gui.lyra_workspace_panel import WorkspacePanel
        panel = self.panel = WorkspacePanel(self.home)
        panel.refresh_requested.connect(self.refresh)
        panel.open_requested.connect(self._open_app)
        panel.move_requested.connect(self._move)
        panel.undo_requested.connect(self._undo)
        panel.finished.connect(self._dismissed)
        panel.show()
        if self.job:
            panel.set_busy(True, "Checking the last workspace request…")
        else:
            self.refresh()

    def _dismissed(self):
        panel, self.panel = self.panel, None
        self._stop_scan()
        self.offered_undo = None
        if self.from_panel:
            self.cancel()
        if panel:
            panel.deleteLater()

    def close_panel(self):
        if self.panel:
            self.panel.reject()

    def _stop_scan(self):
        if self.scan:
            self.scan.cancel()
            self.scan = None

    def refresh(self, message=""):
        if self.scan or self.job or not self.panel:
            return
        self.panel.set_busy(True, message or "Reading local windows…")
        windows = self.windows

        def fetch(box):
            try:
                rows = windows.inventory()
                if not box.stop.is_set():
                    box.post(rows, spaces.current_workspace(), tuple(_available_apps()), message)
            except Problem as exc:
                box.post((), None, (), str(exc))
            except Exception:
                box.post((), None, (), "Window list unavailable. Try Refresh.")

        self.scan = bridge().submit("WindowList", fetch, self._snapshot)

    def _snapshot(self, rows, current, apps, message):
        self.scan = None
        if not self.panel:
            return
        self.panel.set_snapshot(rows, current, apps)
        self.offered_undo = self.windows.undo_token
        self.panel.set_undo(bool(self.offered_undo), self.windows.undo_label)
        self.panel.set_busy(False, message or "Local windows only. Move without changing your workspace.")

    def _report(self, message):
        self.home.local_actions.update_state(message)
        self.home._log.append_log("SYS: " + message)
        if self.panel:
            self.panel.set_status(message)
        self.home.background.result(message)

    def cancel(self, call=None):
        if not self.job or (call is not None and self.owner is not call):
            return
        self.job.cancel()
        self.job = self.owner = None
        self.from_panel = False
        message = "Stopped checking placement. An app may have already opened or moved."
        self._report(message)
        self.refresh(message)

    def _open_app(self, app, destination):
        self.request(Request("place", app=app, workspace=destination), panel=True)

    def _move(self, entry, destination):
        self._submit(None, "Moving selected window…", True, entry=entry, destination=destination)

    def _undo(self):
        self.request(Request("undo_move"), self.offered_undo, panel=True)

    def request(self, request, recent=None, call=None, *, panel=False):
        if type(request) is not Request or not request.valid():
            self._report("Invalid workspace request.")
            return
        if request.kind == "undo_move":
            if recent is None or recent is not self.windows.undo_token:
                self._report("No matching window move to undo.")
                return
            self._submit(call, "Checking the previous move…", panel, undo=recent)
        elif request.kind in ("move", "place"):
            if request.app is None and (not recent or recent != self.home._recent_app):
                self._report("Name the app to move. No recent launch is linked.")
                return
            self._submit(call, f"Checking window for workspace {request.workspace}…",
                         panel, request=request, recent=recent)

    def _submit(self, call, message, panel, *, request=None, recent=None, entry=None,
                destination=None, undo=None):
        from gui.lyra_call import allowed
        from gui.lyra_desktop import launch
        home = self.home
        if (self.job or home.pending or (panel and (not self.panel or self.scan))
                or (call and not call.can_review())
                or (not call and (not home.isVisible() or home.isMinimized()))):
            self._report("Workspace controls are busy or inactive.")
            return
        self._stop_scan()
        if self.panel:
            self.panel.set_busy(True, message)
        home.local_actions.update_state(message)
        windows = self.windows

        # The worker sees only plain, local data. The bridge delivers the
        # result to a bound QObject slot and detaches it on cancellation.
        def work(box):
            try:
                if undo is not None:
                    result = windows.undo(box.stop, allowed, expected=undo)
                elif entry is not None:
                    result = windows.move(entry, destination, box.stop, allowed)
                else:
                    result = spaces.place(request, recent, box.stop, launch, allowed,
                                          remember_move=windows.remember_move, new_only=panel)
                box.post(*result)
            except Problem as exc:
                box.post(None, str(exc))
            except Exception:
                box.post(None, "Could not confirm workspace placement. Check Hyprland.")

        self.owner = call
        self.from_panel = panel
        self.job = bridge().submit("Workspace", work, self._result)

    def _result(self, pinned, message):
        self.job = self.owner = None
        self.from_panel = False
        if pinned:
            self.home._recent_app = pinned
        self._report(message)
        self.refresh(message)
