"""Single-file local Python reviews. Paths and permissions never come from a model."""
from contextlib import contextmanager
from dataclasses import dataclass
from difflib import unified_diff
import os
from pathlib import Path
import secrets
import stat

from core import code_checks
from core.hades_routes import Problem, safe_text


def project(path):
    root = Path(path)
    if (not root.is_absolute() or root == Path.home() or root == Path("/")
            or root.resolve(strict=True) != root or not root.is_dir()
            or root.stat().st_uid != os.getuid() or os.geteuid() == 0):
        raise Problem("Choose a project folder you own, without links. Home and system roots are excluded.")
    return root


def _read(folder, name, limit):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    try:
        meta = os.fstat(fd)
        if (not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_uid != os.getuid()
                or meta.st_size > limit or meta.st_mode & (stat.S_ISUID | stat.S_ISGID)):
            raise Problem("Choose a small, regular file you own. No links or special permissions.")
        data = os.read(fd, limit + 1)
        if len(data) != meta.st_size:
            raise Problem("Source changed while reading. Select it again.")
        return data.decode("utf-8"), meta
    finally:
        os.close(fd)


@contextmanager
def _parent(root, path):
    project(root)
    if (not path.is_relative_to(root) or path.suffix != ".py" or not path.name.isprintable()
            or any(part.startswith(".") or not part.isprintable() or "\\" in part
                   for part in path.parts[1:])):
        raise Problem("Select a non-hidden Python source inside the project.")
    rel = path.relative_to(root)
    if any(part.lower() in {"config","memory","private","secrets","credentials","venv",
                             "node_modules","__pycache__"} for part in rel.parts):
        raise Problem("Private and environment folders are excluded.")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for i, part in enumerate(path.parts[1:], start=1):
            if i >= len(root.parts):
                try:
                    patterns, _ = _read(fd, ".gitignore", 65536)
                except FileNotFoundError:
                    patterns = ""
                rules = [line.strip() for line in patterns.splitlines()
                         if line.strip() and not line.startswith(("#","!"))]
                if code_checks._ignored("/".join(path.parts[i:]), rules):
                    raise Problem("This path is excluded by the project’s ignore rules.")
            if i == len(path.parts)-1:
                break
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


@dataclass(frozen=True, repr=False)
class Source:
    root: Path
    path: Path
    text: str
    identity: tuple

    def current(self):
        if inspect(self.root, self.path) != self:
            raise Problem("The original file changed. Reopen it before continuing.")

    def draft(self, find, replacement):
        if not find.strip() or self.text.count(find) != 1:
            raise Problem("The proposed edit has no unique match. No changes applied.")
        text = self.text.replace(find, replacement, 1)
        if text == self.text or len(text.encode()) > 12000:
            raise Problem("Proposed change is empty or too large.")
        safe_text(text)
        test(self.path, text)
        return text

    def diff(self, new):
        rel = str(self.path.relative_to(self.root))
        return "\n".join(unified_diff(self.text.split("\n"), new.split("\n"),
                                      "a/"+rel, "b/"+rel, lineterm=""))

    def write(self, new, *, approved=False, undo=False):
        if approved is not True:
            raise Problem("Edit declined.")
        safe_text(new)
        if not undo:
            test(self.path, new)
        if len(new.encode()) > 12000:
            raise Problem("Source exceeds the review limit.")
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
                if _snapshot(self.root, self.path, folder) != self:
                    raise Problem("Source changed during review. Nothing overwritten.")
                os.replace(tmp, self.path.name, src_dir_fd=folder, dst_dir_fd=folder)
            finally:
                try:
                    os.unlink(tmp, dir_fd=folder)
                except FileNotFoundError:
                    pass
        saved = inspect(self.root, self.path)
        if saved.text != new:
            raise Problem("Could not verify the saved contents. Inspect the file.")
        if not undo:
            test(saved.path, saved.text)
        return saved


def test(path, text):
    # Restrict the inherited harness to its in-process compile branch.
    if path.suffix != ".py" or code_checks.syntax_problems(path.parent, {path.name: text}):
        raise Problem("Python syntax check failed. No project code executed.")


def _snapshot(root, path, folder):
    text, meta = _read(folder, path.name, 12000)
    safe_text(text)
    if "\r" in text:
        raise Problem("Only UTF-8 Python with LF line endings is supported in this preview.")
    return Source(root, path, text, (meta.st_dev, meta.st_ino, meta.st_mtime_ns, meta.st_mode))


def inspect(root, path):
    path = Path(path)
    with _parent(root, path) as folder:
        return _snapshot(root, path, folder)
