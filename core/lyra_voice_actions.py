"""Untrusted Gemini input transcripts can only nominate a fixed local action."""
from dataclasses import dataclass
import re
from time import monotonic

from core.lyra_desktop import APPS, App

MAX_TEXT = 128
MAX_AGE = 8
APPROVAL_TTL = 12


@dataclass(frozen=True, slots=True)
class Request:
    kind: str
    app: App | None = None
    percent: int | None = None

    def valid(self):
        if type(self.kind) is not str:
            return False
        if self.kind == "launch":
            return self.percent is None and any(self.app is app for app in APPS)
        if self.kind == "volume":
            return self.app is None and type(self.percent) is int and 0 <= self.percent <= 75
        return self.kind == "status" and self.app is None and self.percent is None


def parse(text):
    """Match one complete command. No quotes, extra sentences, paths or arguments."""
    if (type(text) is not str or len(text)>MAX_TEXT or not text.isascii() or
            not text.isprintable()):
        return None
    match = re.fullmatch(r"desktop[,.]? +([a-z0-9 %]+)[.!]?", text.strip().lower())
    if not match:
        return None
    command = " ".join(match[1].split())
    if command in ("system status", "show system status", "show system information"):
        return Request("status")
    level = re.fullmatch(r"set (?:the )?voice volume (?:to )?([1-9]?\d) ?(?:%|percent)", command)
    if level and int(level[1]) <= 75:
        return Request("volume", percent=int(level[1]))
    opening = re.fullmatch(r"(?:open|launch) (?:(?:my|the|a) )?([a-z ]+)", command)
    if opening:
        for app in APPS:
            if opening[1] in (app.name.lower(), *app.aliases):
                return Request("launch", app=app)
    return None


class InputTurn:
    """Collect only the input channel, then discard it at the turn boundary."""
    def __init__(self):
        self.reset()

    def reset(self):
        self._parts = ""
        self._start = None
        self._invalid = False

    def add(self, fragment):
        if self._start is None:
            self._start = monotonic()
        value = fragment.get("text") if type(fragment) is dict else None
        if (type(value) is not str or not value or not value.isascii() or not value.isprintable()
                or len(value)+len(self._parts)>MAX_TEXT):
            self._invalid = True
        if not self._invalid:
            self._parts += value

    def finish(self):
        try:
            if (not self._invalid and self._start is not None and
                    0 <= monotonic()-self._start <= MAX_AGE):
                return parse(self._parts)
        finally:
            self.reset()
        return None
