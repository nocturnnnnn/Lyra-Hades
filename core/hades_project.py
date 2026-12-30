"""Bounded local source snapshots. No provider requests or project execution."""
from contextlib import contextmanager
from dataclasses import dataclass, field
from difflib import unified_diff
import os
from pathlib import Path
import re
import secrets
import time
import stat

from core import code_checks
from core.lyra_desktop import folder as home_folder, safe_name
from core.hades_routes import Problem, safe_text


EXTENSIONS = frozenset((
    ".py", ".pyi", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".c", ".h", ".cpp",
    ".hpp", ".cs", ".java", ".kt", ".swift", ".rb", ".lua", ".html", ".css", ".scss",
    ".md", ".txt", ".json", ".toml", ".xml", ".vue", ".svelte",
))
MAX_FILES, MAX_BYTES, MAX_TOTAL = 6, 12000, 36000
SEARCH_BYTES = 128 * 1024
_EXCLUDED = {"build", "dist", "vendor", "coverage", "target", "out", "bin", "obj",
             "cache", "node_modules", "site-packages", "__pycache__", "generated", "logs",
             "env", "venv", "runtime", "backups", "sessions", "credentials"}
_PRIVATE = re.compile(r"(?i)privat|\.min\.|\.lock\.|(?:^|[._ -])(?:keys?|passwd|secrets?|cookies?|"
                      r"history|memory|settings|config|accounts?|session|auth|vault|access|cert|env)(?:[._ -]|$)")


def _safe(part):
    return (len(part) <= 120 and part.casefold() not in _EXCLUDED and safe_name(part)
            and not _PRIVATE.search(part) and not any(c in part for c in "\\:*?<>|")
            and part == part.strip())


def _rules(fd):
    try:
        patterns, _ = _read(fd, ".gitignore", 32768)
    except FileNotFoundError:
        return ()
    rules = tuple(s.strip() for s in patterns.splitlines() if s.strip() and not s.startswith(("#","!")))
    if len(rules) > 256 or any(len(p)>256 or "\\" in p for p in rules):
        raise Problem("Cannot safely interpret this folder's ignore rules.")
    return rules


def _ignored(rel, rules):
    # Never re-include negated paths. Also check ** against nested paths.
    from fnmatch import fnmatchcase
    if not rules:
        return False
    parts = rel.split("/")
    return (code_checks._ignored(rel, rules) or any(
        "**" in rule and any(fnmatchcase("/".join(parts[:i]), rule.strip("/"))
                             for i in range(1, len(parts)+1)) for rule in rules))


def project(path):
    root = Path(path)
    if (not root.is_absolute() or root == Path.home() or root == Path("/")
            or root.resolve(strict=True) != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or os.geteuid() == 0):
        raise Problem("Choose a project folder you own, without links. Home and system roots are excluded.")
    if not root.is_relative_to(Path.home()) or any(
            not _safe(part) for part in root.relative_to(Path.home()).parts):
        raise Problem("Private or generated project folder.")
    with home_folder(root):
        return root


def _read(folder, name, limit):
    if not stat.S_ISREG(os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode):
        raise Problem("Only regular files may be read.")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        meta = os.fstat(fd)
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.getuid()
                or meta.st_size > limit or meta.st_mode & (stat.S_ISUID | stat.S_ISGID)):
            raise Problem("Choose a small, regular file you own. No links or special permissions.")
        data = os.read(fd, limit + 1)
        if len(data) != meta.st_size or _identity(os.fstat(fd)) != _identity(meta):
            raise Problem("Source changed while reading. Select it again.")
        return data.decode("utf-8"), meta
    finally:
        os.close(fd)


@contextmanager
def _parent(root, path):
    project(root)
    if (not path.is_relative_to(root) or path.suffix.lower() not in EXTENSIONS or not path.name.isprintable()
            or any(part.startswith(".") or not part.isprintable() or "\\" in part
                   for part in path.parts[1:])):
        raise Problem("Select supported text or source inside the project.")
    rel = path.relative_to(root)
    if len(rel.parts) > 9 or len(str(rel))>400 or any(not _safe(part) for part in rel.parts):
        raise Problem("Private and environment folders are excluded.")
    with home_folder(root) as base:
        fd = os.dup(base)
        try:
            device = os.fstat(fd).st_dev
            for i, part in enumerate(rel.parts):
                if _ignored("/".join(rel.parts[i:]), _rules(fd)):
                    raise Problem("This path is excluded by project ignore rules.")
                if i == len(rel.parts)-1:
                    break
                child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                os.close(fd)
                fd = child
                info = os.fstat(fd)
                if info.st_uid != os.getuid() or info.st_dev != device:
                    raise Problem("Only owned folders on this drive are supported.")
            yield fd
        finally:
            os.close(fd)


@dataclass(frozen=True, repr=False)
class Source:
    root: Path
    path: Path
    text: str
    identity: tuple

    @property
    def name(self):
        return self.path.relative_to(self.root).as_posix()

    def current(self):
        if inspect(self.root, self.path) != self:
            raise Problem("The original file changed. Reopen it before continuing.")

    def draft(self, find, replacement):
        if not find.strip() or self.text.count(find) != 1:
            raise Problem("The proposed edit has no unique match. No changes applied.")
        text = self.text.replace(find, replacement, 1)
        if text == self.text or len(text.encode()) > MAX_BYTES:
            raise Problem("Proposed change is empty or too large.")
        safe_text(text)
        test(self.path, text)
        return text

    def diff(self, new):
        rel = str(self.path.relative_to(self.root))
        return "\n".join(unified_diff(self.text.split("\n"), new.split("\n"),
                                      "a/"+rel, "b/"+rel, lineterm=""))

    def write(self, new, *, approved=False, undo=False, record=None):
        if approved is not True:
            raise Problem("Edit declined.")
        validate(self.path, new)
        if not undo:
            test(self.path, new)
        if not (self.identity[-1] & stat.S_IWUSR):
            raise Problem("Read-only file. No changes applied.")
        with _parent(self.root, self.path) as folder:
            self.current()
            tmp = ".hades-" + secrets.token_hex(12)
            fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=folder)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(new.encode())
                    f.flush()
                    os.fchmod(f.fileno(), self.identity[-1] & 0o777)
                    os.fsync(f.fileno())
                    expected = Source(self.root, self.path, new, _identity(os.fstat(f.fileno())))
                self.current()
                if _snapshot(self.root, self.path, folder) != self:
                    raise Problem("Source changed during review. Nothing overwritten.")
                os.replace(tmp, self.path.name, src_dir_fd=folder, dst_dir_fd=folder)
                if record is not None:
                    record.append((expected, self.text))
            finally:
                try:
                    os.unlink(tmp, dir_fd=folder)
                except FileNotFoundError:
                    pass
        saved = inspect(self.root, self.path)
        if saved != expected:
            raise Problem("Could not verify the saved contents. Inspect the file.")
        if not undo:
            test(saved.path, saved.text)
        return saved


def test(path, text):
    # Restrict the inherited harness to its in-process compile branch.
    if path.suffix.lower() == ".py" and code_checks.syntax_problems(path.parent, {path.name: text}):
        raise Problem("Python syntax check failed. No project code executed.")


def _snapshot(root, path, folder):
    if os.stat(path.name, dir_fd=folder, follow_symlinks=False).st_size > MAX_BYTES:
        raise Problem("Only files up to 12,000 bytes can be shared or edited. Try local search.")
    text, meta = _read(folder, path.name, MAX_BYTES)
    if meta.st_dev != os.fstat(folder).st_dev or meta.st_mode & 0o111:
        raise Problem("Executable or external source excluded.")
    validate(path, text)
    return Source(root, path, text, _identity(meta))


def _identity(meta):
    return (meta.st_dev, meta.st_ino, meta.st_mtime_ns, meta.st_mode)


def validate(path, text):
    if not isinstance(text, str) or len(text.encode()) > MAX_BYTES:
        raise Problem("Only source up to 12,000 bytes can be shared or edited.")
    _check_content(text)


def _check_content(text):
    safe_text(text)
    if "\r" in text or text.startswith("#!"):
        raise Problem("Only non-executable UTF-8 text with LF endings is supported.")
    if re.search(r"(?i)\b(?:gh[pousr]_|github_pat_|AKIA|sk-|AIza|xox[baprs]-)[\w-]{10,}|"
                 r"(?:password|passwd|secret|api[_.-]?key|authorization|token)\s*[:=]|"
                 r"(?i:https?://)[^/\s]+:[^/\s]+@", text):
        raise Problem("Possible private data in source. File excluded.")


def inspect(root, path):
    path = Path(path)
    with _parent(root, path) as folder:
        return _snapshot(root, path, folder)


def selection(files):
    if (not 1 <= len(files) <= MAX_FILES or
            any(not isinstance(s, Source) or len(s.text.encode()) > MAX_BYTES for s in files)
            or len({s.root for s in files}) != 1
            or len({s.path for s in files}) != len(files)
            or sum(len(s.text.encode()) for s in files) > MAX_TOTAL):
        raise Problem("Choose up to six different files from one project, 36,000 bytes total.")
    return tuple(files)


@dataclass
class ScanStats:
    """Local inventory only. Excluded names and file contents are never retained."""
    checked: int = 0
    excluded: int = 0
    unsupported: int = 0
    oversized: int = 0
    search_only: set = field(default_factory=set)
    limit: str = ""


def search(root, query, stop, *, visit_source=None, expected_root=None, inventory=None):
    """Return path metadata. Larger sources are searchable only in a local inventory."""
    query = query.strip().casefold()
    if len(query) > 100:
        raise Problem("Use a shorter search.")
    root = project(root)
    hits, seen, budget = [], 0, 0
    stats = inventory if inventory is not None else ScanStats()
    size_limit = SEARCH_BYTES if inventory is not None else MAX_BYTES
    deadline = time.monotonic() + 2

    def stopped():
        if stop.is_set():
            raise Problem("Search cancelled.")
        if len(hits) >= 180:
            stats.limit = "180 results"
        elif budget >= 2_000_000:
            stats.limit = "2 MB of source"
        elif time.monotonic() >= deadline:
            stats.limit = "2 seconds"
        return bool(stats.limit)

    def visit(fd, prefix, parents):
        nonlocal seen, budget
        rules = parents + [(prefix, _rules(fd))]
        device = os.fstat(fd).st_dev
        folders = []
        with os.scandir(fd) as listing:
            for entry in listing:
                if stopped() or seen >= 3000:
                    stats.limit = stats.limit or "3,000 entries"
                    return True
                seen += 1
                name = entry.name
                rel = prefix + name
                if not _safe(name) or len(rel) > 400:
                    stats.excluded += 1
                    continue
                try:
                    info = entry.stat(follow_symlinks=False)
                    directory = stat.S_ISDIR(info.st_mode)
                    if (info.st_uid != os.getuid() or info.st_dev != device
                            or any(_ignored(rel[len(base):] + ("/_" if directory else ""), pats)
                                   for base, pats in rules)):
                        stats.excluded += 1
                        continue
                    if directory and rel.count("/") < 8:
                        folders.append((name, info.st_ino))
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o6111:
                        stats.excluded += 1
                        continue
                    if Path(name).suffix.lower() not in EXTENSIONS:
                        stats.unsupported += 1
                        continue
                    if info.st_size > size_limit:
                        stats.oversized += 1
                        continue
                    if budget + info.st_size > 2_000_000:
                        stats.limit = "2 MB of source"
                        return True
                    budget += info.st_size
                    text, meta = _read(fd, name, info.st_size)
                    if (_identity(meta) != _identity(info) or meta.st_size != info.st_size):
                        stats.excluded += 1
                        continue
                    _check_content(text)
                    stats.checked += 1
                    number = 0
                    if query and query not in rel.casefold():
                        number = next((n for n,line in enumerate(text.splitlines(),1)
                                       if query in line.casefold()), 0)
                        if not number:
                            continue
                    if meta.st_size > MAX_BYTES:
                        # No Source, callback or selectable snapshot for large files.
                        stats.search_only.add(rel)
                    elif visit_source:
                        visit_source(Source(root, root / rel, text, _identity(meta)))
                    hits.append((rel, number))
                except (OSError, ValueError, Problem):
                    stats.excluded += 1
        # Process top-level files before subtrees so a large dependency directory
        # cannot hide the project's entry points and manifests.
        for name, inode in sorted(folders):
            if stopped():
                return True
            try:
                child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                try:
                    meta = os.fstat(child)
                    if meta.st_ino != inode or meta.st_dev != device or meta.st_uid != os.getuid():
                        stats.excluded += 1
                    elif visit(child, prefix + name + "/", rules):
                        return True
                finally:
                    os.close(child)
            except (OSError, ValueError, Problem):
                stats.excluded += 1
        return False

    with home_folder(root) as fd:
        info = os.fstat(fd)
        if expected_root is not None and (info.st_dev, info.st_ino) != expected_root:
            raise Problem("The approved project changed. Choose its folder again.")
        limited = visit(fd, "", [])
    if stop.is_set():
        raise Problem("Search cancelled.")
    return sorted(hits), limited
