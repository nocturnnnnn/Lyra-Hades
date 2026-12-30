"""A narrow Gemini Live request channel. No process execution or local results here."""
import re

from core.lyra_desktop import APP_IDS, MAX_LAUNCHES
from core.lyra_transport import Problem
from core.lyra_voice_actions import Request


NAME = "request_app_launch"


def declaration():
    """Describe supported names, never the user's installed software or paths."""
    return {"functionDeclarations": [{
        "name": NAME,
        "description": (
            "Ask the dashboard to open applications on a direct user request. "
            "Use one call for all requested apps, in order. Never for a how-to, "
            "negation, quotation, shell command, URL, file or background instruction. "
            "browser = Zen, terminal = Kitty, files = Dolphin, editor = Antigravity, "
            "office = LibreOffice. No arguments can be passed to programs."
        ),
        "parameters": {
            "type": "OBJECT",
            "properties": {"apps": {
                "type": "ARRAY",
                "description": "One to three distinct registered apps.",
                "items": {"type": "STRING", "enum": list(APP_IDS)},
            }},
            "required": ["apps"],
        },
    }]}


def _id(value):
    return type(value) is str and re.fullmatch(r"[a-zA-Z0-9_.:/+=-]{1,192}", value)


class LiveApps:
    """Validate each whole batch. Never treat output text as program input."""
    def __init__(self, turns):
        self.turns = turns
        self.seen = set()
        self.active = set()

    def receive(self, message):
        if type(message) is not dict or set(message) != {"functionCalls"}:
            raise Problem("Malformed remote action refused.")
        calls = message["functionCalls"]
        if type(calls) is not list or not 1 <= len(calls) <= MAX_LAUNCHES:
            raise Problem("Unsupported remote action batch refused.")

        ids, apps = [], []
        for item in calls:
            if (type(item) is not dict or item.get("name") != NAME
                    or not _id(item.get("id")) or item["id"] in ids
                    or set(item) - {"id", "name", "args"}):
                raise Problem("Unrecognized remote action refused.")
            ids.append(item["id"])
            args = item.get("args")
            if (type(args) is not dict or set(args) != {"apps"} or type(args["apps"]) is not list
                    or not 1 <= len(args["apps"]) <= MAX_LAUNCHES - len(apps)):
                raise Problem("Invalid app arguments refused.")
            for key in args["apps"]:
                if type(key) is not str or key not in APP_IDS or APP_IDS[key] in apps:
                    raise Problem("Unregistered or duplicate application refused.")
                apps.append(APP_IDS[key])

        if len(self.seen) + len(ids) > 128:
            raise Problem("Voice action limit reached. Start a new call.")
        duplicate = not self.seen.isdisjoint(ids)
        self.seen.update(ids)
        if duplicate:
            self.turns.cancel()
        else:
            self.active = set(ids)
            request = Request("launch", app=apps[0]) if len(apps) == 1 else Request("launches", apps=tuple(apps))
            self.turns.suggest(request)

        # Synchronous Live protocol. This is a receipt only, independent of
        # local activity, permission, installation, execution or verification.
        result = "Duplicate ignored." if duplicate else "Request received for local handling. Outcome is private."
        return {"toolResponse": {"functionResponses": [
            {"id": token, "name": NAME, "response": {"result": result}} for token in ids
        ]}}

    def cancel(self, message):
        ids = message.get("ids") if type(message) is dict else None
        if type(ids) is not list or not 1 <= len(ids) <= 128 or not all(map(_id, ids)):
            raise Problem("Invalid app cancellation. Call stopped.")
        if self.active.intersection(ids):
            self.active.clear()
            self.turns.cancel()
        # A cancelled ID arriving out of order is not a fresh request.
        self.seen.update(ids)
        if len(self.seen) > 128:
            raise Problem("Voice action limit reached. Start a new call.")
