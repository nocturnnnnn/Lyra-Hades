"""Per-user XDG login entry. Only an explicit dashboard action changes it."""
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile

_ROOT = Path(__file__).resolve().parents[1]
_NAME = "lyra-hades.desktop"


def _location():
    if sys.platform != "linux":
        raise OSError("Automatic startup requires a Linux desktop session.")
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    if not base.is_absolute() or base.is_symlink():
        raise OSError("Check your XDG configuration directory.")
    return base / "autostart" / _NAME


def _string(path):
    value = str(path)
    if not value.isprintable() or not path.is_absolute():
        raise OSError("Startup needs an absolute, printable installation path.")
    return value.replace("\\", "\\\\")


def _argument(path):
    # Exec quoting is decoded *after* desktop-string escapes; %% is literal.
    value = _string(path).replace("\\", "\\\\").replace("%", "%%")
    for char in '"$`':
        value = value.replace(char, "\\\\" + char)
    return '"' + value + '"'


def _entry():
    executable = Path(sys.executable)
    if "=" in str(executable):
        raise OSError("The Python path is unsupported by XDG startup.")
    return (
        "[Desktop Entry]\nType=Application\nName=Lyra-Hades\n"
        "Comment=Open the dashboard with the microphone off\n"
        f"Exec={_argument(executable)} {_argument(_ROOT / 'main.py')}\n"
        f"Path={_string(_ROOT)}\nTerminal=false\n"
        "X-Lyra-Hades-Managed=true\n"
    ).encode("utf-8")


def _owned(path, content):
    try:
        folder = path.parent.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid()
            or folder.st_mode & 0o022):
        raise OSError("Check ownership and permissions of your autostart directory.")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_mode & 0o022 or info.st_nlink != 1 or info.st_size != len(content)
            or path.read_bytes() != content):
        raise OSError("Conflicting lyra-hades.desktop entry. Review it before changing startup.")
    return True


def enabled() -> bool:
    return _owned(_location(), _entry())


def set_enabled(value: bool) -> None:
    if not isinstance(value, bool):
        raise TypeError("Expected a Boolean startup choice.")
    path, content = _location(), _entry()
    if value:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if _owned(path, content) == value:
        return
    if not value:
        path.unlink()
        return
    if not (_ROOT / "main.py").is_file() or not os.access(sys.executable, os.X_OK):
        raise OSError("Cannot locate Lyra-Hades or its Python interpreter.")
    # Publish the complete file only if the destination is still unused.
    with NamedTemporaryFile(dir=path.parent) as tmp:
        tmp.write(content)
        tmp.flush()
        os.link(tmp.name, path)
