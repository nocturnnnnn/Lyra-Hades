"""Numbered Hyprland workspaces. No user text, paths or titles enter Lua."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import subprocess
from time import monotonic

from core import lyra_desktop as desktop
from core.lyra_transport import Problem


_NUMBERS = {word: i for words in (
    "one two three four five six seven eight nine ten eleven twelve",
    "satu dua tiga empat lima enam tujuh delapan sembilan sepuluh sebelas",
) for i, word in enumerate(words.split(), 1)}
_DEST = re.compile(
    r"(.+?) (?:on|onto|to|in|into|over to|ke|di) (?:my |the )?"
    r"(?:work ?space|desktop|ruang kerja) ?(?:(?:number|nomor) )?#?([a-z]+|[1-9][0-9]?)$")
_MOVE = re.compile(r"^(?:move|send|put|shift|transfer|pindah(?:kan|in)?|taruh|kirim) ")
_RECENT = {"it", "that", "that app", "that program", "that window", "the last app",
           "the last window", "the app you opened", "the app you just opened",
           "the app you just launched", "itu", "aplikasi itu", "jendela itu"}
_FROM = re.compile(
    r"(.+?) (?:from|dari) (?:work ?space|desktop|ruang kerja) ?#?([a-z]+|[1-9][0-9]?) "
    r"(?:to|onto|over to|ke) (?:(?:work ?space|desktop|ruang kerja) )?#?([a-z]+|[1-9][0-9]?)$")

_IMAGES = {
    "zen-browser": "/opt/zen-browser-bin/zen-bin",
    "spotify": "/opt/spotify/spotify",
    "antigravity-ide": "/opt/antigravity-ide/antigravity-ide",
    "libreoffice": "/usr/lib/libreoffice/program/soffice.bin",
}


def _number(word):
    return int(word) if word.isdecimal() else _NUMBERS.get(word)


def parse(text):
    from core.lyra_voice_actions import Request
    line = desktop.direct_command(text)
    if line in ("/undo-move", "undo last move", "undo the last move", "undo that move",
                "undo the last window move", "undo my last move", "move it back",
                "batalkan perpindahan terakhir", "kembalikan jendela tadi"):
        return Request("undo_move")
    origin = None
    route = _FROM.fullmatch(line)
    if route:
        source, start, word = route.groups()
        origin = _number(start)
        if not origin or not _MOVE.match(source):
            return None
    else:
        match = _DEST.fullmatch(line)
        if not match:
            return None
        source, word = match.groups()
    number = _number(word)
    if not number:
        return None
    move = _MOVE.match(source)
    if move:
        name = source[move.end():]
        if name in _RECENT:
            return Request("move", workspace=number, origin=origin)
        source = "open " + name
    else:
        source = re.sub(r",? (?:and (?:then )?move it|dan pindahkan)$", "", source)
    targets = desktop.launch_targets(source)
    if len(targets) == 1:
        return Request("move" if move else "place", app=targets[0], workspace=number, origin=origin)
    return None


def looks_like_request(text):
    line = desktop.direct_command(text)
    return (re.search(r"\b(?:work ?space|desktop|ruang kerja)\b", line) and line != "open desktop"
            and (_MOVE.match(line) or re.match(r"^(open|launch|start|run|buka|jalankan) ", line)))


@dataclass(frozen=True)
class Window:
    address: str
    stable: str
    pid: int
    app_class: str


@dataclass(frozen=True)
class Recent:
    app: desktop.App
    pid: int
    at: float
    window: Window | None = None

    def confirmed(self, current):
        """Accept a pin arriving during review, never a different launch."""
        if self is current:
            return current
        if (self.window is None and isinstance(current, Recent) and current.window
                and self.at == current.at and self.app is current.app
                and self.pid == current.pid == current.window.pid):
            return current
        raise Problem("The recent window changed. Name the app again.")


def resolve(request, recent):
    if not request.valid() or request.kind not in ("place", "move"):
        raise Problem("Choose one registered app and a workspace from 1 to 99.")
    if request.app is not None:
        return request.app
    if not recent or not 0 <= monotonic() - recent.at < (300 if recent.window else 12):
        raise Problem("Name the app to move. No recent launch is linked.")
    return recent.app


def _ipc(*args):
    if not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        raise Problem("Workspace actions require Hyprland.")
    try:
        return subprocess.run(["/usr/bin/hyprctl", *args], capture_output=True,
                              check=True, timeout=1).stdout
    except (OSError, subprocess.SubprocessError):
        raise Problem("Hyprland unavailable. Cannot verify the workspace.") from None


def current_workspace():
    try:
        active = json.loads(_ipc("-j", "activeworkspace")).get("id")
        if type(active) is int and 1 <= active <= 99:
            return active
    except (Problem, ValueError, AttributeError):
        pass
    return None


def _clients():
    try:
        rows = json.loads(_ipc("-j", "clients"))
        if type(rows) is list and len(rows) < 2048 and all(type(w) is dict for w in rows):
            return rows
    except (ValueError, RecursionError):
        pass
    raise Problem("Cannot read the Hyprland window list.")


def _workspace(w):
    space = w.get("workspace")
    value = space.get("id") if type(space) is dict else None
    if type(value) is not int or value <= 0:
        raise Problem("Only normal numbered workspaces are supported.")
    return value


def _matches(w, app):
    return w.get("mapped") is True and str(w.get("class")).casefold() in app.classes


def identify(w, app):
    """Pin the compositor ID, process and image. A matching window title is insufficient."""
    binary = desktop.launch_path(app)
    pid, address, stable, cls = (w.get(k) for k in ("pid", "address", "stableId", "class"))
    if not (_matches(w, app) and type(pid) is int and pid > 1
            and isinstance(address, str) and re.fullmatch("0x[0-9a-fA-F]{1,16}", address)
            and isinstance(stable, str) and re.fullmatch("[0-9a-fA-F]{1,16}", stable)
            and isinstance(cls, str) and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", cls)):
        raise Problem("The window identity is unavailable.")
    try:
        directory = Path("/proc") / str(pid)
        # Compare the running inode to the expected package file. Never
        # execute this path. Some wrappers have a separate resource folder.
        image = Path(_IMAGES[app.program]) if app.program in _IMAGES else Path(binary).resolve(strict=True)
        running = directory/"exe"
        meta = running.stat()
        if (directory.stat().st_uid != os.getuid() or running.readlink() != image
                or meta.st_uid or meta.st_mode & 0o022 or not os.path.samestat(meta, image.stat())):
            raise ValueError
    except (OSError, ValueError, RuntimeError):
        raise Problem(f"Could not verify the running {app.name} program.") from None
    return Window(address, stable, pid, cls)


def _select(app, recent=None, origin=None):
    candidates = [w for w in _clients() if _matches(w, app)]
    if origin is not None:
        candidates = [w for w in candidates if type(w.get("workspace")) is dict
                      and type(w["workspace"].get("id")) is int and w["workspace"]["id"] == origin]
    if recent:
        candidates = [w for w in candidates if w.get("pid") == recent.pid
                      and (not recent.window or w.get("stableId") == recent.window.stable)]
    if not candidates:
        return None
    if len(candidates) != 1:
        raise Problem(f"Multiple {app.name} windows. Choose one in Tasks → Workspaces.")
    w = candidates[0]
    target = identify(w, app)
    if recent and recent.window and recent.window != target:
        raise Problem("The last window changed. Nothing moved.")
    _check_movable(w)
    return target, _workspace(w)


def _check_movable(w):
    if _workspace(w) > 99:
        raise Problem("Only workspaces 1–99 support moving and undo.")
    if (w.get("grouped") != [] or w.get("pinned") is not False or w.get("hidden")
            or w.get("swallowing") not in (None, "0x0") or w.get("fullscreen")):
        raise Problem("Choose a visible, ungrouped, unpinned window outside fullscreen.")


def _move(target, original, destination):
    # Select and check again in the compositor, not via a focused-window dispatcher.
    if type(destination) is not int or not 1 <= destination <= 99:
        raise Problem("Choose a workspace from 1 to 99.")
    if not (type(target) is Window and type(target.pid) is int and target.pid > 1
            and type(original) is int and original > 0
            and re.fullmatch("0x[0-9a-fA-F]{1,16}",target.address)
            and re.fullmatch("[0-9a-fA-F]{1,16}",target.stable)
            and re.fullmatch(r"[a-zA-Z0-9._-]{1,80}",target.app_class)):
        raise Problem("Invalid window reference.")
    script = (
        f'local w=hl.get_window("address:{target.address}"); '
        f'if w and w.mapped and w.stable_id=="{target.stable}" and w.pid=={target.pid} '
        f'and w.class=="{target.app_class}" and w.workspace and w.workspace.id=={original} '
        'and not w.pinned and not w.hidden and not w.group and not w.swallowing '
        'and (not w.fullscreen or w.fullscreen==0) then '
        f'hl.dispatch(hl.dsp.window.move({{window=w,workspace={destination},follow=false}})) end'
    )
    if _ipc("eval", script).strip() != b"ok":
        raise Problem("Hyprland rejected placement. Check the window.")


def place(request, recent, stop, launch, allowed, *, remember_move=None, new_only=False):
    """Run on a worker. Open once if requested. Never substitute the focused window."""
    app = resolve(request, recent)
    desktop.launch_path(app)
    last = recent if request.app is None else None
    found = _select(app, last, request.origin)
    if request.origin:
        if not found:
            raise Problem(f"No matching {app.name} window on workspace {request.origin}.")
        last = Recent(app, found[0].pid, monotonic(), found[0])
    if found and new_only:
        raise Problem("The app has opened since the list was refreshed. Select its window.")
    started = False
    if not found and request.kind == "place":
        if not allowed() or stop.is_set():
            raise Problem("Workspace request cancelled before launch.")
        pid = launch(app)
        last = Recent(app, pid, monotonic())
        started = True
    if not found and last and not last.window:
        for delay in (.12, .22, .35, .55, .8, 1., 1.4, 1.7, 2., 2.):
            if stop.wait(delay):
                raise Problem("Stopped waiting for the window.")
            found = _select(app, last)
            if found:
                break
    if not found:
        if started:
            raise Problem(f"{app.name} started but no matching window could be verified.")
        raise Problem(f"No matching {app.name} window. Say “open” to launch it.")
    pinned, message = move_verified(app, found, last, request.workspace, stop, allowed)
    if remember_move and found[1] != request.workspace:
        remember_move(app, found[0], found[1], request.workspace)
    return pinned, message


def move_verified(app, found, last, dest, stop, allowed):
    """Recheck selection, move the exact window without following, confirm by ID."""
    target, source = found
    if type(dest) is not int or not 1 <= dest <= 99:
        raise Problem("Choose a workspace from 1 to 99.")
    pinned = Recent(app, target.pid, monotonic(), target)
    if source == dest:
        return pinned, f"{app.name} verified on workspace {dest}."
    if _select(app, last) != found or not allowed() or stop.is_set():
        raise Problem("Window or session changed. Placement stopped.")
    _move(target, source, dest)
    for delay in (.05, .12, .25, .45):
        if stop.wait(delay):
            break
        if _select(app, pinned) == (target, dest):
            return pinned, f"{app.name} moved to workspace {dest}."
    raise Problem(f"Could not verify {app.name} on workspace {dest}.")
