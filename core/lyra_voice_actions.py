"""Untrusted Gemini input transcripts can only nominate a fixed local action."""
from dataclasses import dataclass
import re
from time import monotonic

from core.lyra_desktop import REGISTERED, MAX_LAUNCHES, App, launch_targets, spoken_text

MAX_TEXT = 128
MAX_AGE = 8
APPROVAL_TTL = 12


def _project_line(text):
    """One phrase, with internal periods allowed in filenames but no second instruction."""
    body = re.sub(r"[.!?]$", "", text)
    return not re.search(
        r"(?<!\w)\.|\.(?!\w)|(?:^| )-|\bsudo\b|"
        r"(?:, *|\b(?:and|then|also|dan|lalu|kemudian) +)(?:open|launch|run|execute|start|"
        r"install|delete|upload|send|buka|jalankan)\b", body, re.I)


@dataclass(frozen=True, slots=True)
class Request:
    kind: str
    app: App | None = None
    percent: int | None = None
    query: str = ""
    apps: tuple[App, ...] = ()
    workspace: int | None = None
    origin: int | None = None

    def valid(self):
        if type(self.kind) is not str or type(self.query) is not str or type(self.apps) is not tuple:
            return False
        if self.origin is not None and not (self.kind=="move" and type(self.origin) is int
                                            and 1 <= self.origin <= 99):
            return False
        if self.kind in ("move","place"):
            return (type(self.workspace) is int and 1 <= self.workspace <= 99
                    and not self.query and self.percent is None and not self.apps
                    and ((self.kind=="move" and self.app is None)
                         or any(self.app is entry for entry in REGISTERED)))
        if self.workspace is not None:
            return False
        if self.kind == "launches":
            return (self.app is None and self.percent is None and not self.query
                    and 2 <= len(self.apps) <= MAX_LAUNCHES
                    and all(any(app is known for known in REGISTERED) for app in self.apps)
                    and len(set(self.apps)) == len(self.apps))
        if self.apps:
            return False
        if self.kind == "draft":
            from core.hades_workspace import intent
            if (self.app is not None or self.percent is not None
                    or not re.fullmatch(r"[A-Za-z0-9_ ,.-]{1,127}[.!?]?", self.query)
                    or not _project_line(self.query)):
                return False
            task = intent(self.query)
            return task is not None and task.kind == "edit"
        if self.kind == "project":
            return (self.app is None and self.percent is None
                    and re.fullmatch(r"[a-zA-Z0-9_. -]{0,60}", self.query) is not None
                    and _project_line(self.query))
        if self.query != "":
            return False
        if self.kind == "launch":
            return self.percent is None and any(self.app is app for app in REGISTERED)
        if self.kind == "volume":
            return self.app is None and type(self.percent) is int and 0 <= self.percent <= 75
        return self.kind in ("status","undo_move","end_live") and self.app is None and self.percent is None


def parse(text):
    """Match one complete command. No quotes, extra sentences, paths or arguments."""
    text = spoken_text(text, MAX_TEXT)
    if not text:
        return None
    from core.lyra_desktop import direct_command
    if direct_command(text) in ("end this call", "end the call", "end our call", "end call",
                                "hang up", "stop the call", "stop this call", "akhiri panggilan",
                                "akhiri panggilan ini", "tutup telepon"):
        return Request("end_live")
    from core.lyra_spaces import parse as placement
    action = placement(text)
    if action:
        return action
    apps = launch_targets(text)
    if apps:
        return Request("launch", app=apps[0]) if len(apps) == 1 else Request("launches", apps=apps)
    line = re.sub(r"^desktop[,.]? +", "", text.strip(), flags=re.I)
    from core.hades_workspace import intent
    task = intent(line) if re.fullmatch(r"[A-Za-z0-9_ ,.-]+[.!?]?", line) and _project_line(line) else None
    if task and task.kind in ("scan", "edit"):
        request = Request("project" if task.kind == "scan" else "draft", query=task.query)
        return request if request.valid() else None
    match = re.fullmatch(r"desktop[,.]? +([a-z0-9 %]+)[.!]?", text.strip().lower())
    if not match:
        return None
    command = " ".join(match[1].split())
    if command in ("system status", "show system status", "show system information"):
        return Request("status")
    level = re.fullmatch(r"set (?:the )?voice volume (?:to )?([1-9]?\d) ?(?:%|percent)", command)
    if level and int(level[1]) <= 75:
        return Request("volume", percent=int(level[1]))
    return None


class InputTurn:
    """Collect only inputTranscription. A peek is provisional until a turn boundary."""
    _FIELDS = {"text", "languageCode", "startOffset", "endOffset", "finished"}

    def __init__(self):
        self.reset()

    def reset(self):
        self._parts = []
        self._size = 0
        self._start = None
        self._invalid = False
        self.finished = False
        self.issue = "empty"

    @property
    def has_input(self):
        return self._start is not None

    def add(self, fragment):
        if self._start is None:
            self._start = monotonic()
        if (self._invalid or self.finished or type(fragment) is not dict
                or not fragment.keys() <= self._FIELDS
                or type(fragment.get("finished", False)) is not bool):
            self._invalid = True
            return
        self.finished = fragment.get("finished", False)
        value = fragment.get("text", "")
        if self.finished and self._parts and value == "":
            return
        value = spoken_text(value, MAX_TEXT - self._size)
        if not value:
            self._invalid = True
            return
        self._parts.append(value)
        self._size += len(value)

    def peek(self):
        """Return a candidate without consuming it or extending its original deadline."""
        if self._invalid:
            self.issue = "malformed"
        elif not self.has_input:
            self.issue = "empty"
        elif not 0 <= monotonic() - self._start <= MAX_AGE:
            self.issue = "expired"
        else:
            request = parse("".join(self._parts))
            if request is None and len(self._parts) > 1:
                # Some transcriptions omit inter-word spaces. Never drop any fragments
                # or reinterpret a suffix as a separate command.
                request = parse(" ".join(self._parts))
            self.issue = "" if request else "unmatched"
            return request
        return None

    def finish(self):
        try:
            return self.peek()
        finally:
            self.reset()
