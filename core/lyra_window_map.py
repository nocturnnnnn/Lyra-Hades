"""Local window picker. Only explicit, current selections can move; no launch or close."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from core import lyra_desktop as desktop, lyra_spaces as spaces
from core.lyra_transport import Problem


def _number(value):
    return type(value) is int and 1 <= value <= 99


@dataclass(frozen=True, eq=False)
class Entry:
    """The ordinal is for display only. Never resolve a selection by position."""
    app: desktop.App
    window: spaces.Window = field(repr=False)
    workspace: int | None
    ordinal: int
    active: bool
    reason: str

    @property
    def movable(self):
        return not self.reason and _number(self.workspace)

    @property
    def label(self):
        where = f"workspace {self.workspace}" if self.workspace else "special workspace"
        return f"{self.app.name} #{self.ordinal} · {where}" + (" · active" if self.active else "")


@dataclass(frozen=True, eq=False)
class _Move:
    app: desktop.App
    window: spaces.Window = field(repr=False)
    origin: int
    destination: int

    @property
    def label(self):
        return f"Undo {self.app.name} · workspace {self.destination} → {self.origin}"


def _scan():
    # Discard all raw compositor rows here. Never display class strings or window titles.
    classes = {cls: app for app in desktop.REGISTERED for cls in app.classes}
    verified = {}
    for row in spaces._clients():
        cls = row.get("class")
        app = classes.get(cls.casefold()) if type(cls) is str else None
        if app is None or not spaces._matches(row, app):
            continue
        try:
            window = spaces.identify(row, app)
        except Problem:
            continue  # An app class alone does not establish who owns this window.
        if window.stable in verified:
            raise Problem("Duplicate window identity. Refresh before moving a window.")
        workspace, reason = None, ""
        try:
            workspace = spaces._workspace(row)
            if not _number(workspace):
                raise Problem("Only workspaces 1–99 support moving and undo.")
            spaces._check_movable(row)
        except Problem as exc:
            reason = str(exc)
        focus = row.get("focusHistoryID")
        active = type(focus) is int and focus == 0
        verified[window.stable] = (app, window, workspace, active, reason)
    counts = {}
    for stable in sorted(verified):
        app, window, workspace, active, reason = verified[stable]
        counts[app] = counts.get(app, 0) + 1
        yield Entry(app, window, workspace, counts[app], active, reason)


_LATEST = object()


class WindowMap:
    """One in-memory undo slot per dashboard. Inventory, move and undo run on workers."""

    def __init__(self):
        self._rows = ()
        self._last = None
        self._busy = Lock()
        self._state = Lock()

    @contextmanager
    def _operation(self):
        if not self._busy.acquire(blocking=False):
            raise Problem("A window operation is already in progress.")
        try:
            yield
        finally:
            self._busy.release()

    def inventory(self):
        with self._operation():
            with self._state:
                self._rows = ()
                previous = self._last
            rows = tuple(sorted(_scan(), key=lambda r: (r.app.name, r.ordinal)))
            with self._state:
                if previous is not self._last:
                    raise Problem("Window placement changed. Refresh the list.")
                if previous and not any(
                    row.movable and row.app is previous.app and row.window == previous.window
                    and row.workspace == previous.destination for row in rows
                ):
                    self._last = None
                self._rows = rows
            return rows

    @property
    def undo_token(self):
        """Capture this with the displayed label and pass as expected= to undo."""
        return self._last

    @property
    def undo_label(self):
        last = self._last
        return last.label if last else ""

    def remember_move(self, app, window, origin, destination):
        """Called only after successful compositor readback, including from spaces.place."""
        if origin == destination:
            return
        with self._state:
            self._rows = ()
            self._last = None
            if (any(app is known for known in desktop.REGISTERED)
                    and type(window) is spaces.Window and _number(origin) and _number(destination)):
                self._last = _Move(app, window, origin, destination)

    def move(self, entry, destination, stop, allowed):
        with self._operation():
            if type(entry) is not Entry or entry not in self._rows or not entry.movable:
                raise Problem("Select a movable window from the current list.")
            if not _number(destination) or destination == entry.workspace:
                raise Problem("Choose a different workspace from 1 to 99.")
            app, target, source = entry.app, entry.window, entry.workspace
            pin = spaces.Recent(app, target.pid, monotonic(), target)
            try:
                result = spaces.move_verified(
                    app, (target, source), pin, destination, stop,
                    lambda: allowed() and entry in self._rows)
            finally:
                # A rejected preflight or uncertain readback also expires the selection.
                with self._state:
                    self._rows = ()
            self.remember_move(app, target, source, destination)
            return result

    def undo(self, stop, allowed, *, expected=_LATEST):
        with self._operation():
            last = self._last
            if not last or (expected is not _LATEST and expected is not last):
                raise Problem("That move is no longer available to undo.")
            if stop.is_set() or not allowed():
                raise Problem("Undo cancelled.")
            pin = spaces.Recent(last.app, last.window.pid, monotonic(), last.window)
            try:
                return spaces.move_verified(
                    last.app, (last.window, last.destination), pin, last.origin, stop,
                    lambda: allowed() and self._last is last)
            finally:
                # Never retry an uncertain dispatch or discard a newer verified move.
                with self._state:
                    if self._last is last:
                        self._last = None
                        self._rows = ()
