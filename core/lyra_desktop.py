"""Small typed-action vocabulary and a read-only, owner-scoped home browser."""
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat

from core.lyra_transport import Problem
from memory.memory_manager import _sensitive_fact


@dataclass(frozen=True)
class App:
    name: str
    program: str
    aliases: tuple[str, ...]
    classes: tuple[str, ...]


APPS = (
    App("Zen Browser", "zen-browser",
        ("zen", "zen web browser", "browser", "web browser", "internet browser", "default browser", "default web browser",
         "browser window", "browser web", "peramban", "peramban web"),
        ("zen", "zen-browser", "zen-bin")),
    App("Kitty", "kitty",
        ("terminal", "terminal at home", "terminal emulator", "kitty terminal", "terminal window",
         "terminal for me at home", "terminal app", "terminal emulator kitty", "kitty terminal emulator", "terminal window at home"), ("kitty",)),
    App("Dolphin", "dolphin",
        ("file manager", "files", "dolphin file manager", "pengelola berkas", "pengelola file",
         "manajer berkas", "manajer file"), ("dolphin", "org.kde.dolphin")),
    App("Antigravity", "antigravity-ide",
        ("editor", "ide", "antigravity ide", "anti gravity", "code editor", "editor kode"),
        ("antigravity-ide", "antigravity")),
)
# Static IDs are independent of the actual installed programs. No filesystem
# inventory, active window information or binary names go into the Live schema.
APP_IDS = dict(zip(("browser", "terminal", "files", "editor"), APPS))
APP_IDS.update({
    "spotify": App("Spotify", "spotify", ("spotify music",), ("spotify",)),
    "discord": App("Discord", "discord", ("discord app",), ("discord",)),
    "office": App("LibreOffice", "libreoffice", ("libre office", "office suite"),
                  ("libreoffice", "libreoffice-startcenter", "soffice")),
    "steam": App("Steam", "steam", ("steam client",), ("steam",)),
})
REGISTERED = tuple(APP_IDS.values())
MAX_LAUNCHES = 3
_ALIASES = {alias: app for app in REGISTERED for alias in (app.name.lower(), app.program, *app.aliases)}
_PREFIX = re.compile(
    r"^(?:(?:hey|hi|hello|okay|ok|alright|hai|halo|hei)[,.!?]? )?(?:(?:lyra|hades|desktop)[,.!?]? )?"
    r"(?:(?:please|tolong|mohon),? )?"
    r"(?:(?:(?P<mind>would you mind)|(?:can|could|would|will) you|i (?:want|need) you to"
    r"|i(?:'d| would) like (?:you )?to|(?:bisa|boleh)(?:kah)?(?: kamu)?),? )?"
    r"(?:(?:please|tolong|bantu|coba|kindly),? )?(?:(?:just|go ahead and|actually|try to|help me|"
    r"maybe|langsung|sekalian) )?")
_SUFFIX = re.compile(
    r"(?:,? (?:for me|(?:untuk|buat) (?:saya|aku)|untukku|buatku))?"
    r"(?:,? (?:now|right now|on my (?:computer|laptop|desktop|pc)|sekarang))?"
    r"(?:,? (?:please|dong|ya))?(?:,? (?:lyra|hades))?$")
_LAUNCH = re.compile(
    r"^(?:open(?: up)?|launch|start(?: up)?|run|execute|fire up|bring up|pull up|"
    r"(?:mem)?buka(?:kan|in)?|jalan(?:kan|in)) ")
_JOIN = re.compile(r"(?:,? (?:and then|and also|and|then|dan juga|dan kemudian|dan|lalu|kemudian|sama|serta) |, )")


def spoken_text(text, limit=240):
    """Only normalize typographic apostrophes. Keep other punctuation for strict parsing."""
    if type(text) is not str or len(text) > limit:
        return ""
    text = text.replace("’", "'")
    return text if text.isascii() and text.isprintable() else ""


def direct_command(text):
    """Trim a small set of spoken courtesies, never extract an embedded command."""
    line = " ".join(spoken_text(text).lower().split()).rstrip(" .!?")
    line = re.sub(r" *, *", ", ", line)
    line = re.sub(r"^(?:um|uh|well|okay|alright),? ", "", line)
    line = re.sub(r"^(?:hey,? )?(lyra|hades)[,.!?] +", r"\1 ", line)
    line = re.sub(r"^((?:hey |hi )?(?:lyra|hades))[, ]+(?:uh|um)[, ]+", r"\1, ", line)
    prefix = _PREFIX.match(line)
    line = line[prefix.end():]
    if prefix["mind"]:
        word, space, rest = line.partition(" ")
        verb = {"opening": "open", "launching": "launch", "starting": "start",
                "running": "run", "bringing": "bring", "pulling": "pull"}.get(word, word)
        line = verb + space + rest
    line = _SUFFIX.sub("", line)
    return re.sub(r" (?:right now|on my (?:computer|laptop|desktop|pc)|directly|sekarang)$", "", line)


def launch_targets(text):
    """Resolve the whole utterance or nothing. Only the first app requires a verb."""
    parts = _JOIN.split(direct_command(text), maxsplit=MAX_LAUNCHES)
    if len(parts) > MAX_LAUNCHES:
        return ()
    targets = []
    for part in parts:
        part = re.sub(r"^(?:please|tolong) ", "", part)
        verb = _LAUNCH.match(part)
        if not verb and not targets:
            return ()
        if verb:
            part = part[verb.end():]
        name = re.sub(r"^(?:(?:me|saya|aku) )?(?:(?:the|a|an|my|sebuah) )?(?:new )?(?:aplikasi |app |application |program )?", "", part)
        name = re.sub(r"^(?:uh|um),? (?:the |a )?", "", name)
        name = re.sub(r" (?:saya|aku|for me)$", "", name)
        app = _ALIASES.get(name) or _ALIASES.get(re.sub(r" (?:app|application|program)$", "", name))
        if app is None or app in targets:
            return ()
        targets.append(app)
    return tuple(targets)


def launch_intent(text):
    """Compatibility for callers that can handle only one app."""
    apps = launch_targets(text)
    return apps[0] if len(apps) == 1 else None


def intent(text):
    """Called only on direct composer text. Never parse model or file output."""
    if type(text) is not str:
        return None
    apps = launch_targets(text)
    if apps:
        return apps[0] if len(apps) == 1 else apps
    line = direct_command(text)
    if line in ("/desktop", "/apps", "/files", "/gpu", "gpu status"):
        return "/gpu" if line == "gpu status" else line
    if not line:
        return ("unsupported" if re.match(r"(?i)^\s*(?:open|launch|run|start|execute)\b", text) else None)
    if not _LAUNCH.match(line) and not re.match(r"^(?:open|launch|start|run|execute|show|browse)\b", line):
        return None
    target = re.sub(r"^\w+\s+(?:(?:the|a|an|my) )?", "", line)
    if line.startswith(("show ", "browse ")):
        for app in REGISTERED:
            if target in (app.name.lower(), app.program, *app.aliases):
                return app
    if target in ("home", "home folder", "file", "folder", "directory", "document"):
        return "/files"
    if target in ("desktop", "apps", "applications"):
        return "/desktop"
    if target in ("gpu", "gpu status"):
        return "/gpu"
    if line.startswith(("show ", "start ")) and not re.search(
            r"[/~\\;&|$]|\b(?:terminal|browser|kitty|zen|editor|dolphin|antigravity|sudo|file|folder|app)\b", line):
        return None
    return "unsupported"


def launch_path(app):
    if not any(app is known for known in REGISTERED) or os.geteuid() != os.getuid() or not os.getuid():
        raise Problem("Use a registered app in a normal user session.")
    path = Path("/usr/bin") / app.program
    try:
        target = path.resolve(strict=True)
        meta = target.stat()
        if (not stat.S_ISREG(meta.st_mode) or not os.access(target, os.X_OK)
                or meta.st_mode & (stat.S_ISUID | stat.S_ISGID)):
            raise ValueError
        for entry in (target, *target.parents):
            info = entry.stat()
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError
    except (OSError, ValueError):
        raise Problem(f"{app.name} is missing or its installation could not be verified.") from None
    return str(path)


_TEXT = {".txt", ".md", ".rst", ".csv", ".tsv", ".xml", ".html", ".css", ".py", ".js", ".ts"}
_PRIVATE = re.compile(r"secret|credential|passwd|password|token|api[ _-]?key|auth[ _-]?key|"
                      r"(?:^|[ _-])keys?(?:[ ._-]|$)|keyring|private|cookies?|wallet|id_(rsa|ed25519|ecdsa)|recovery[ _-]?code", re.I)
_LIMIT = 96 * 1024
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


def safe_name(name):
    return (name.isprintable() and not name.startswith(".") and "/" not in name and "\\" not in name
            and name.casefold() not in {"config", "memory", "node_modules", "__pycache__", "venv"}
            and not _PRIVATE.search(name) and not _sensitive_fact(name, ""))


@contextmanager
def folder(path):
    """Open each directory relative to its checked parent, never via a followed link."""
    home = Path.home()
    uid = os.getuid()
    if not uid or uid != os.geteuid() or not path.is_relative_to(home) or home == Path("/"):
        raise Problem("Choose a folder in your own home directory.")
    parts = path.relative_to(home).parts
    if len(parts) > 24 or any(not safe_name(p) for p in parts):
        raise Problem("Private, hidden or out-of-scope path.")
    fd = os.open("/", _DIR)
    try:
        for name in home.parts[1:]:
            child = os.open(name, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
        root = os.fstat(fd)
        if root.st_uid != uid:
            raise Problem("Home ownership could not be verified.")
        for name in parts:
            child = os.open(name, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
            meta = os.fstat(fd)
            if meta.st_uid != uid or meta.st_dev != root.st_dev:
                raise Problem("Only your own home folders on the same device are available.")
        yield fd
    finally:
        os.close(fd)


def _text_file(path, meta):
    return (stat.S_ISREG(meta.st_mode) and meta.st_uid == os.getuid() and meta.st_nlink == 1
            and not meta.st_mode & 0o6111 and meta.st_size <= _LIMIT
            and path.suffix.casefold() in _TEXT and safe_name(path.name))


def entries(path):
    rows = []
    with folder(path) as fd, os.scandir(fd) as listing:
        device = os.fstat(fd).st_dev
        for index, entry in enumerate(listing):
            if index >= 512:
                return sorted(rows), True
            if not safe_name(entry.name):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if info.st_uid != os.getuid() or info.st_dev != device:
                continue
            if stat.S_ISDIR(info.st_mode):
                rows.append((0, entry.name))
            elif _text_file(path / entry.name, info):
                rows.append((1, entry.name))
    return sorted(rows), False


def preview(path):
    with folder(path.parent) as parent:
        meta = os.stat(path.name, dir_fd=parent, follow_symlinks=False)
        if not _text_file(path, meta) or meta.st_dev != os.fstat(parent).st_dev:
            raise Problem("Choose a small, non-executable text document you own.")
        fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY, dir_fd=parent)
        try:
            current = os.fstat(fd)
            if not _text_file(path, current) or not os.path.samestat(meta, current):
                raise Problem("File changed. Choose it again.")
            data = os.read(fd, _LIMIT + 1)
            if len(data) != current.st_size or os.fstat(fd).st_mtime_ns != current.st_mtime_ns:
                raise Problem("File changed. Choose it again.")
        finally:
            os.close(fd)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        raise Problem("Only UTF-8 text is supported.") from None
    if "\x00" in text or _sensitive_fact("", text):
        raise Problem("Binary or potentially sensitive content. Preview withheld.")
    return text
