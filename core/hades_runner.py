"""Optional isolated unittest discovery on frozen Python snapshots only."""
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import time

from core.hades_patch import digest
from core.hades_project import Problem, selection

BWRAP = "/usr/bin/bwrap"
LIMIT = "/usr/bin/prlimit"
PYTHON = f"/usr/bin/python{sys.version_info.major}.{sys.version_info.minor}"
TEST = ("-I", "-S", "-B", "-m", "unittest", "discover", "-s", "/project", "-p", "test_*.py")
MANUAL = ("Isolation unavailable. No test ran. For review in a separate sandbox only "
          "(runs project code, including unselected files if present):\n"
          "python3 -I -S -B -m unittest discover -s . -p 'test_*.py'")
TIMEOUT, OUTPUT = 6, 16384


def cool():
    try:
        for chip in Path("/sys/class/hwmon").glob("hwmon*"):
            if (chip / "name").read_text().strip() == "k10temp":
                return 0 < int((chip / "temp1_input").read_text()) < 82000
    except (ValueError, OSError):
        pass
    return False


def available():
    try:
        for name in (BWRAP, LIMIT, PYTHON):
            info = os.stat(name)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid or info.st_mode & 0o6022
                    or not os.access(name, os.X_OK)):
                return False
        return os.getuid() == os.geteuid() != 0 and hasattr(os, "memfd_create")
    except OSError:
        return False


class Run:
    def __init__(self, files):
        self.files = selection(files)
        if any(s.path.suffix != ".py" for s in self.files) or not any(
                s.path.match("test_*.py") and s.path.parent == s.root for s in self.files):
            raise Problem("Select only Python files, including a top-level test_*.py and its imports.")
        if not available():
            raise Problem(MANUAL)
        args = [BWRAP, "--unshare-all", "--unshare-user", "--disable-userns", "--new-session",
                "--die-with-parent", "--clearenv", "--cap-drop", "ALL", "--ro-bind", "/usr/lib", "/usr/lib",
                "--ro-bind", PYTHON, PYTHON, "--ro-bind", LIMIT, LIMIT,
                "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
                "--dir", "/project", "--size", "4194304", "--tmpfs", "/tmp"]
        self.fds = []
        with ExitStack() as stack:
            for src in self.files:
                src.current()
                fd = os.memfd_create("reviewed", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
                stack.callback(os.close, fd)
                data = src.text.encode()
                if os.write(fd, data) != len(data):
                    raise Problem("Incomplete test snapshot.")
                fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SEAL | fcntl.F_SEAL_SHRINK |
                            fcntl.F_SEAL_GROW | fcntl.F_SEAL_WRITE)
                os.lseek(fd, 0, os.SEEK_SET)
                self.fds.append(fd)
                args.extend(("--ro-bind-data", str(fd), "/project/" + src.name))
            self.argv = tuple(args) + ("--remount-ro", "/", "--chdir", "/project",
                          LIMIT, "--cpu=3", "--as=201326592", "--nproc=0", "--nofile=32",
                          "--core=0", "--fsize=1048576", "--", PYTHON, *TEST)
            self._stack = stack.pop_all()
        self.used = False

    def close(self):
        self.used = True
        self._stack.close()

    def review(self):
        return ("Working directory  /project   ·   selected snapshots only\n"
                "No host project mount, home, inherited environment or network access.\n"
                "Limits   6 s elapsed · 3 s CPU · 192 MiB address space · 4 MiB temporary storage\n"
                "1 MiB per file · 16 KiB output · no children · test output is untrusted.\n\n"
                + json.dumps(self.argv, indent=2, ensure_ascii=False)
                + "\n\n" + "\n\n".join(f"{s.name}  {digest(s.text)}\n{s.text}" for s in self.files))

    def run(self, approval, stop):
        if self.used:
            raise Problem("Test approval already consumed.")
        self.used = True
        try:
            if approval != digest(self.review()) or stop.is_set():
                raise Problem("Tests not approved or cancelled.")
            for src in self.files:
                src.current()
            if not available():
                raise Problem(MANUAL)
            if not cool() or stop.is_set():
                raise Problem("Cancelled, CPU too warm or temperature unavailable.")
            process = subprocess.Popen(self.argv, env={}, cwd="/", pass_fds=tuple(self.fds),
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            try:
                return _collect(process, stop)
            finally:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.kill()
                process.wait(timeout=1)
                process.stdout.close()
        finally:
            self.close()


def _collect(process, stop):
    fd = process.stdout.fileno()
    os.set_blocking(fd, False)
    deadline = time.monotonic() + TIMEOUT
    data = bytearray()
    while True:
        if stop.is_set():
            raise Problem("Tests cancelled.")
        if time.monotonic() >= deadline:
            raise Problem("Test time limit reached.")
        if not cool():
            raise Problem("Tests stopped by the temperature guard.")
        try:
            block = os.read(fd, OUTPUT + 1)
        except BlockingIOError:
            block = None
        if block:
            data.extend(block)
            if len(data) > OUTPUT:
                raise Problem("Tests stopped at the output limit.")
            continue
        if block == b"" and process.poll() is not None:
            break
        stop.wait(.05)
    text = "".join(c if c.isprintable() or c in "\n\t" else " " for c in data.decode(errors="replace"))
    if process.returncode and text.startswith(("bwrap:", "prlimit:")):
        raise Problem(MANUAL)
    return process.returncode, text
