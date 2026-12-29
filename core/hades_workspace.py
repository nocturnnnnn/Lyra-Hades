"""One revocable project shortcut. Keep source, searches and results out of chat history."""
from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import re

from core import hades_project as project
from core.lyra_desktop import direct_command
from core.lyra_transport import Problem
from memory import config_manager as config


@dataclass(frozen=True)
class Task:
    kind: str
    query: str = ""


_SCOPE = r"(?:(?:this|that|the|my|current|active|linked|selected|saved|our) ){0,2}(?:project(?: folder)?|codebase|repo(?:sitory)?|folder|workspace)"
_ACTION = r"(?:fix|debug|refactor|modify|update|change|edit|rename|replace|implement|add|improve|rewrite|patch|adjust|correct|review)"
_FILE = r"(?<![\w./-])[\w./-]{1,400}\.(?:" + "|".join(sorted(s[1:] for s in project.EXTENSIONS)) + r")\b"


def intent(text, *, linked=False, followup=False):
    """Recognize a direct project request. The user still chooses the folder in Qt."""
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    if raw.split(maxsplit=1)[0].casefold() == "/project":
        arg = raw[len("/project"):].strip()
        if not arg or arg.casefold() == "forget":
            return Task("forget" if arg else "open")
        return Task("scan", "" if arg.casefold() in {"scan", "index"} else arg)
    line = direct_command(text) or raw.casefold().strip(" .!?")
    match = re.fullmatch(
        rf"(?:go (?:and )?)?(?:scan|inspect|index|reindex|search|explore|summarize|summarise|"
        rf"analyse|analyze|look (?:at|through)|report on|check|read|search in|search through)"
        rf" {_SCOPE}(?: (?:and (?:report(?: it)?(?: (?:back )?to me)?|summarize it|tell me what you find)"
        rf"|for (.+)))?", line)
    if match:
        return Task("scan", match[1] or "")
    match = re.fullmatch(rf"(?:find|search for|look for) (.+?) (?:in|inside) {_SCOPE}", line)
    if match:
        return Task("scan", match[1])
    if re.fullmatch(rf"go to {_SCOPE} and (?:index|scan|inspect) it", line):
        return Task("scan")
    if followup and linked:
        match = re.fullmatch(r"(?:find|search for|look for|where is) (.+?)(?: defined)?", line)
        if match:
            return Task("scan", match[1])
    if (line not in {"open folder", "open the folder", "open my folder"}
            and re.fullmatch(rf"(?:open|choose|select|link|switch to|go to) {_SCOPE}", line)):
        return Task("open")
    if re.match(rf"^(?:{_ACTION}\b|in {_SCOPE},? {_ACTION}\b)", line):
        if re.search(rf"\b{_SCOPE}\b|{_FILE}", line) or (
                linked and (followup or re.search(
                    r"\b(?:code|function|method|module|class|tests?|bug|implementation)\b", line))):
            return Task("edit", raw)
    # A path or a named project is never turned into a scope grant or a chat upload.
    if re.match(rf"(?:go )?(?:search|scan|inspect|index|reindex|look through|read) (?:{_SCOPE}\b|/|~/)", line):
        return Task("clarify")
    return None


@dataclass(frozen=True, repr=False)
class Access:
    root: Path
    device: int
    inode: int

    @classmethod
    def inspect(cls, folder):
        root = project.project(folder)
        with project.home_folder(root) as fd:
            info = os.fstat(fd)
        return cls(root, info.st_dev, info.st_ino)

    def verify(self):
        if self != Access.inspect(self.root):
            raise Problem("The approved project changed. Choose its folder again.")
        return self.root


def stored():
    record = config.load_api_keys().get("hades_workspace")
    if not isinstance(record, dict):
        return None
    path = record.get("folder")
    dev, ino = record.get("device"), record.get("inode")
    if (not isinstance(path, str) or not path or len(path)>1024 or Path(path).is_absolute()
            or any(p in ("",".","..") for p in path.split("/"))
            or type(dev) is not int or type(ino) is not int):
        return None
    return Access(Path.home() / path, dev, ino)


def remember(access):
    record = None
    if access:
        relative = access.verify().relative_to(Path.home()).as_posix()
        record = dict(folder=relative, device=access.device, inode=access.inode)
    config.update_config(hades_workspace=record)


def _parts(text):
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text).casefold()
    return re.findall(r"[a-z0-9]+", words)


_COMMON = set("a an as at and for from with test this my project file our the it this that please "
              "can you in to by into me of fix change edit update add implement make want should new "
              "app my code on is have use using make your function method files inside return".split())


def index(access, query, stop, *, task=""):
    """Build a fresh, bounded local index. Retain names, scores and line numbers only."""
    if not isinstance(query, str) or len(query) > 100 or (query and not query.isprintable()):
        raise Problem("Search for up to 100 printable characters.")
    root = access.verify()
    scores = {}
    words = set(_parts(task)) - _COMMON - {ext[1:] for ext in project.EXTENSIONS}
    mentioned = set(re.findall(_FILE, task.casefold()))

    def rank(item):
        path = item.name.casefold()
        name = item.path.name.casefold()
        score = 0
        if path in mentioned or name in mentioned:
            score = 100
        if words:
            score += 8 * len(set(_parts(item.path.stem)) & words)
            score += 2 * len(set(_parts(item.name)) & words)
            hits = set(_parts(item.text)) & words
            score += min(12, len(hits) * 2)
        if score >= 2:
            scores[item.name] = score

    rows, limited = project.search(root, query, stop, visit_source=rank if task else None,
                                   expected_root=(access.device, access.inode))
    if stop.is_set():
        raise Problem("Scan cancelled.")
    access.verify()
    candidates = sorted(scores, key=lambda k: (-scores[k], k))[:6]
    if candidates:
        rows.sort(key=lambda row: -scores.get(row[0], 0))
    counts = Counter(Path(rel).suffix.lower() for rel, _ in rows)
    dirs = Counter(rel.partition("/")[0] for rel, _ in rows if "/" in rel)
    lines = [f"{root.name}   /   {len(rows)} " + ("matches" if query else "eligible files")
             + ("   ·   partial index" if limited else "   ·   local only")]
    if query:
        lines.append("Search   " + query)
    if counts:
        lines.append("Types   " + "   ".join(f"{ext} × {n}" for ext,n in counts.most_common(8)))
    if dirs:
        lines.append("Folders   " + "   ".join(f"{d}/ × {n}" for d,n in dirs.most_common(6)))
    if not task and not query:
        hints = {"main", "__main__", "app", "index", "server", "manage", "cli"}
        starts = [name for name, _ in rows if Path(name).stem.casefold() in hints]
        tests = [name for name, _ in rows if re.search(r"(?i)(?:^|[/_.-])(?:tests?|spec)(?:[/_.-]|$)", name)]
        if starts:
            lines.append("Possible entry points   " + ", ".join(starts[:4]))
        if tests:
            lines.append(f"Test paths   {len(tests)}   ·   " + ", ".join(tests[:3]))
    if task:
        lines.append("\nSuggested files · inspect before sharing" if candidates else
                     "\nNo strong match. Select the relevant files in the tree.")
    elif rows:
        lines.append("\nMatching paths" if query else "\nProject files")
    else:
        lines.append("\nNo eligible matches. Try a shorter phrase or choose a smaller folder.")
    visible = rows[:len(candidates)] if task else rows[:24]
    lines.extend(rel + (f"  ·  line {line}" if line else "") for rel, line in visible)
    if limited:
        lines.append("\nScan limit reached. Narrow the folder to see more.")
    if not task:
        lines.append("\nTry “find checkout in this project” or “change the button in this project”.")
    return rows, limited, "\n".join(lines), tuple(candidates)
