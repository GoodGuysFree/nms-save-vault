"""The test suite leaves the user a fast core (GGF 2026-11-30: "Make the test suite always leave
at least 1 p-core of the CPU. Every time the suite runs, I can't do anything for a few
minutes"), and runs at most :data:`MAX_WORKERS` pytest-xdist workers. Dev-only, never part of
the app. The same as NMS Savecraft's (GGF 2026-12-05: run the tests as it does).

The workers matter most: the tests open hundreds of Tk windows (on the hidden desktop), and
every window's work takes the window manager's one lock, which the user's keyboard, mouse and
windows wait on too. Measured on GGF's machine (the CPU only ~20% busy throughout): moving a
window took 8 times as long with 12 workers, 2.5 times with 4; the suite took 188 s and 204 s.

At the start of a run (``conftest.pytest_configure``) the pytest process takes every logical
processor but those of one of the most performant cores (a P-core of a hybrid CPU), and idle
priority (never raised: ``tools/hidden_desktop.py`` gives it already). Every process it starts
after that inherits both: pytest-xdist's workers, and the apps and tools the tests start.
Anything that fails here leaves the run as it was: never a reason for a test to fail."""
from __future__ import annotations

import os
import sys
from pathlib import Path

#: Windows priority classes (GetPriorityClass); below normal and idle are left as they are.
IDLE = 0x00000040
BELOW_NORMAL = 0x00004000
#: Linux and macOS: at least this nice.
NICE = 10
#: At most this many pytest-xdist workers (``-n 12`` runs 4; ``-n auto`` too) ...
MAX_WORKERS = 4
#: ... unless this says another number.
WORKERS_ENV = "NMSVAULT_TEST_WORKERS"


def workers(asked, env=os.environ):
    """The pytest-xdist workers to run when ``asked`` (``-n``; None: no xdist): at most
    :data:`MAX_WORKERS`, or the number :data:`WORKERS_ENV` says."""
    if not isinstance(asked, int):
        return asked
    said = str(env.get(WORKERS_ENV) or "")
    cap = int(said) if said.isdigit() and int(said) > 0 else MAX_WORKERS
    return min(asked, cap)


def spare(cpus) -> set[int]:
    """The logical processors to run on, of ``cpus`` ((logical, core, efficiency) of those
    allowed): every one but those of the first core of the highest efficiency class (the
    most performant, a P-core); all of them when they are one core."""
    cpus = list(cpus)
    if len({core for _n, core, _e in cpus}) < 2:
        return {n for n, _c, _e in cpus}
    best = max(e for _n, _c, e in cpus)
    left = min(core for _n, core, e in cpus if e == best)
    return {n for n, core, _e in cpus if core != left}


# --- Windows ------------------------------------------------------------------------------------

def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = wintypes.HANDLE
    k.GetSystemCpuSetInformation.argtypes = (ctypes.c_void_p, wintypes.ULONG,
                                             ctypes.POINTER(wintypes.ULONG), wintypes.HANDLE,
                                             wintypes.ULONG)
    k.GetProcessAffinityMask.argtypes = (wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t),
                                         ctypes.POINTER(ctypes.c_size_t))
    k.SetProcessAffinityMask.argtypes = (wintypes.HANDLE, ctypes.c_size_t)
    k.GetPriorityClass.argtypes = (wintypes.HANDLE,)
    k.GetPriorityClass.restype = wintypes.DWORD
    k.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    return k


def _windows_cpus() -> list[tuple[int, int, int]]:
    """Every logical processor of the machine's first group: (logical, core, efficiency)."""
    import ctypes
    from ctypes import wintypes
    k = _kernel32()
    size = wintypes.ULONG()
    k.GetSystemCpuSetInformation(None, 0, ctypes.byref(size), None, 0)
    buf = (ctypes.c_ubyte * size.value)()
    if not k.GetSystemCpuSetInformation(buf, size, ctypes.byref(size), None, 0):
        raise OSError(ctypes.get_last_error(), "GetSystemCpuSetInformation")
    raw, at, out = bytes(buf), 0, []
    while at + 19 <= len(raw):
        length = int.from_bytes(raw[at:at + 4], "little")
        if length <= 0:
            break
        if int.from_bytes(raw[at + 4:at + 8], "little") == 0:          # CpuSetInformation
            group = int.from_bytes(raw[at + 12:at + 14], "little")
            if group == 0:
                out.append((raw[at + 14], raw[at + 15], raw[at + 18]))
        at += length
    return out


def _windows_allowed() -> set[int]:
    import ctypes
    k = _kernel32()
    mask, system = ctypes.c_size_t(), ctypes.c_size_t()
    if not k.GetProcessAffinityMask(k.GetCurrentProcess(), ctypes.byref(mask),
                                    ctypes.byref(system)):
        raise OSError(ctypes.get_last_error(), "GetProcessAffinityMask")
    return {n for n in range(mask.value.bit_length()) if mask.value >> n & 1}


def _windows_apply() -> None:
    k = _kernel32()
    allowed = _windows_allowed()
    keep = spare(c for c in _windows_cpus() if c[0] in allowed)
    if keep and keep != allowed:
        k.SetProcessAffinityMask(k.GetCurrentProcess(), sum(1 << n for n in keep))
    if k.GetPriorityClass(k.GetCurrentProcess()) not in (IDLE, BELOW_NORMAL):
        k.SetPriorityClass(k.GetCurrentProcess(), IDLE)


def priority() -> int:
    """This process's Windows priority class."""
    k = _kernel32()
    return int(k.GetPriorityClass(k.GetCurrentProcess()))


# --- Linux ----------------------------------------------------------------------------------------

def _linux_cpus(allowed) -> list[tuple[int, tuple[str, str], int]]:
    """(logical, (package, core), its top frequency: the P-cores' is the highest)."""
    out = []
    for n in sorted(allowed):
        base = Path(f"/sys/devices/system/cpu/cpu{n}")

        def read(name, base=base):
            try:
                return (base / name).read_text(encoding="utf-8").strip()
            except OSError:
                return ""
        core = (read("topology/physical_package_id"), read("topology/core_id") or str(n))
        top = read("cpufreq/cpuinfo_max_freq")
        out.append((n, core, int(top) if top.isdigit() else 0))
    return out


# --------------------------------------------------------------------------------------------------

def allowed() -> set[int]:
    """The logical processors this process may run on."""
    if sys.platform == "win32":
        return _windows_allowed()
    return set(os.sched_getaffinity(0))


def cpus():
    """Every logical processor of the machine: (logical, core, efficiency) (Windows), or of
    those this process may run on (Linux)."""
    if sys.platform == "win32":
        return _windows_cpus()
    return _linux_cpus(os.sched_getaffinity(0))


def apply() -> None:
    """This process (and so all it starts from now on) off one of the most performant cores,
    at idle priority; as it was when the system does not say."""
    try:
        if sys.platform == "win32":
            _windows_apply()
            return
        if hasattr(os, "sched_setaffinity"):
            now = set(os.sched_getaffinity(0))
            keep = spare(_linux_cpus(now))
            if keep and keep != now:
                os.sched_setaffinity(0, keep)
        if hasattr(os, "nice"):
            os.nice(max(0, NICE - os.nice(0)))
    except (OSError, ValueError, AttributeError):
        pass
