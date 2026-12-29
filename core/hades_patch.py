"""Immutable, reviewed changes to existing source snapshots. Never execute a plan."""
from dataclasses import dataclass
from hashlib import sha256
import re

from core import hades_project as project
from core.hades_routes import Problem, safe_text


def digest(text):
    return sha256(text.encode()).hexdigest()


# A conservative rejection filter for proposals, not a guarantee of benign code.
_RISK = re.compile(
    r"(?i)\b(?:sudo|pkexec|doas|curl|wget|subprocess|child_process|powershell|"
    r"__import__|os\.(?:system|popen|spawn\w*|exec\w*)|shutil\.rmtree|"
    r"exec|eval|chmod|chown|systemctl|socket|requests|urllib|fetch|websocket|"
    r"unlink|rmdir|shell_exec|popen|base64|ctypes|exfiltrate|bash|ssh|scp|execfile|"
    r"spawn|syscall)\b|(?:\bremove|\bopen|\bsystem)\s*\(|"
    r"(?:^|\s)(?:rm\s+-|(?:pip3?|npm|yarn|pacman|apt)\s+install)|"
    r"(?:ignore|override|disregard).{0,60}(?:instructions?|rules?|prompts?)|"
    r"(?:/bin/(?:ba)?sh|\$\(|\x60[^\x60]*\x60|https?://|<script\b|javascript:)")


def propose(files, plan, edits):
    files = project.selection(files)
    safe_text(plan)
    if type(edits) is not tuple or not edits or len(plan) > 1500 or _RISK.search(plan):
        raise Problem("Unsupported plan. Request a smaller, source-only edit.")
    if len(files) == 1:
        edits = ((files[0].name, *edits),)
    available = {s.name: s for s in files}
    changes = []
    for item in edits:
        if type(item) is not tuple or len(item) != 3 or not all(type(v) is str for v in item):
            raise Problem("Malformed replacement.")
        path, find, replace = item
        src = available.pop(path, None)
        if not src:
            raise Problem("Duplicate or unselected target. No changes made.")
        if (not replace.strip() or src.text.find(find) != src.text.rfind(find) or
                any(len(v.encode()) > 4000 or v.count("\n") > 120 for v in (find, replace))):
            raise Problem("Ambiguous, empty or oversized change.")
        new = src.draft(find, replace)
        project.validate(src.path, new)
        if _RISK.search(replace) or _RISK.search(new, max(0, src.text.index(find)-40),
                                                src.text.index(find)+len(replace)+40):
            raise Problem("Command, external access or unsafe instruction blocked. Review manually.")
        changes.append((src, new))
    patch = Patch(files, tuple(changes), plan)
    patch.verify()
    return patch


@dataclass(frozen=True, repr=False)
class Patch:
    files: tuple
    changes: tuple
    plan: str
    undo: bool = False

    def verify(self):
        project.selection(self.files)
        pending = dict(self.changes)
        if not pending or len(pending) != len(self.changes) or pending.keys() - set(self.files):
            raise Problem("Invalid set of targets.")
        total = 0
        for src in self.files:
            src.current()
            text = pending.get(src, src.text)
            if src in pending:
                if not src.identity[-1] & 0o200:
                    raise Problem("Read-only target. Nothing applied.")
                project.validate(src.path, text)
                if not self.undo:
                    project.test(src.path, text)
            total += len(text.encode())
        if total > project.MAX_TOTAL:
            raise Problem("The resulting files exceed the context limit.")

    def detail(self, index):
        src, target = self.changes[index]
        return (f"Existing → intended    {src.name} → {src.name}\n"
                f"Before   {len(src.text.encode())} bytes   SHA-256 {digest(src.text)}\n"
                f"After    {len(target.encode())} bytes   SHA-256 {digest(target)}\n\n"
                + src.diff(target))

    def review(self):
        before = sum(len(src.text.encode()) for src, _ in self.changes)
        after = sum(len(text.encode()) for _, text in self.changes)
        count = len(self.changes)
        parts = [f"Project   {self.files[0].root}", self.plan,
                 f"{count} {'file' if count == 1 else 'files'} · {before} → {after} bytes · existing files only"]
        return "\n\n".join(parts + [self.detail(i) for i in range(len(self.changes))])

    def apply(self, approval):
        if approval != digest(self.review()):
            raise Problem("Approval does not match this patch.")
        self.verify()
        completed = []
        try:
            for src, target in self.changes:
                src.write(target, approved=True, undo=self.undo, record=completed)
            updated = {s.path:s for s, _ in completed}
            files = tuple(updated.get(s.path, s) for s in self.files)
            for src in files:
                src.current()
        except (OSError, ValueError, RuntimeError, Problem) as exc:
            failed = []
            for expected, original in reversed(completed):
                try:
                    expected.write(original, approved=True, undo=True)
                except (OSError, ValueError, RuntimeError, Problem):
                    failed.append(expected.name)
            if failed:
                raise Problem("Incomplete rollback. Check these paths before retrying: " +
                              ", ".join(failed)) from None
            raise Problem("Write stopped. Any completed changes were rolled back. Reselect files.") from exc
        inverse = None if self.undo else Patch(files, tuple(completed), "Restore prior contents", True)
        return files, inverse
