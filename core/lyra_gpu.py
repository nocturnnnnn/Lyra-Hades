"""Read the Linux AMD driver's counters. Missing metrics never mean zero."""
from pathlib import Path
import re


def _read(path):
    try:
        return path.read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return ""


def _number(path):
    value = _read(path)
    return int(value) if value.isdigit() and len(value) < 20 else None


def discover(drm=Path("/sys/class/drm"), cpu=Path("/proc/cpuinfo")):
    """Prefer the integrated Rembrandt on a 6600H. Other boards use their own label."""
    first = None
    for card in sorted(drm.glob("card[0-9]*")):
        if not re.fullmatch(r"card\d+", card.name):
            continue
        dev = card / "device"
        if _read(dev / "vendor") != "0x1002":
            continue
        try:
            if (dev / "driver").readlink().name != "amdgpu":
                continue
        except OSError:
            continue
        if (_read(dev / "device") == "0x1681" and
                re.search(r"\bRyzen 5 6600H\b", _read(cpu))):
            return dev, "AMD Radeon 660M · integrated"
        if first is None:
            first = dev, _read(dev / "product_name")[:64] or f"AMD GPU · {card.name}"
    return first


def read(device):
    dev, label = device
    load = _number(dev / "gpu_busy_percent")
    used = _number(dev / "mem_info_vram_used")
    total = _number(dev / "mem_info_vram_total")
    if load is None or not 0 <= load <= 100:
        load = -1
    busy = "unavailable" if load < 0 else f"{load}%"
    vram = "unavailable"
    if total and used is not None and used <= total:
        vram = f"{used / 2**20:.0f} / {total / 2**20:.0f} MiB"
    return load, f"{label}\nGPU busy · {busy}\nDriver VRAM · {vram}"
