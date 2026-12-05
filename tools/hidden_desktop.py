"""Run a command on a hidden Windows desktop (dev-only; never part of the app).

The test suites open hundreds of Tk windows; on the user's desktop each one flashes and takes
the keyboard focus, so nobody can work while they run (GGF 2026-11-24: "I can't work while the
test is running"). A second desktop of the same window station is invisible and its windows
can never take the user's focus; the command and every process it starts (pytest-xdist's
workers too) run there, with this console's output.

    uv run python tools/hidden_desktop.py uv run pytest -n auto
    python tools/hidden_desktop.py --check      # a Tk window there, measured, then closed

Exit code: the command's. Not Windows: the command runs as it is.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
from ctypes import wintypes

DESKTOP = "NMSSaveVaultTests"
GENERIC_ALL = 0x10000000
STARTF_USESTDHANDLES = 0x00000100
#: The command and everything it starts run at idle priority (a child inherits an idle or
#: below-normal parent's): the user's keyboard and windows come first (GGF 2026-11-24: "when
#: you're running the tests on the hidden desktop, my keyboard and the rest of the desktop is
#: almost frozen").
IDLE_PRIORITY_CLASS = 0x00000040
INFINITE = 0xFFFFFFFF
STD_HANDLES = (-10, -11, -12)           # input, output, error


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD), ("dwXSize", wintypes.DWORD),
                ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


CHECK = ("import tkinter as tk; r = tk.Tk(); r.geometry('400x300+0+0'); r.update(); "
         "w = r.winfo_width(); r.destroy(); print('a Tk window on the hidden desktop:', w, 'px'); "
         "raise SystemExit(0 if w > 100 else 1)")


def run_hidden(command: list[str]) -> int:
    """``command`` on the hidden desktop, waited for; its exit code."""
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.CreateDesktopW.restype = wintypes.HANDLE
    kernel32.GetStdHandle.restype = wintypes.HANDLE
    desk = user32.CreateDesktopW(DESKTOP, None, None, 0, GENERIC_ALL, None)
    if not desk:
        raise OSError(ctypes.get_last_error(), "the hidden desktop could not be made")
    try:
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(si)
        si.lpDesktop = f"WinSta0\\{DESKTOP}"
        si.dwFlags = STARTF_USESTDHANDLES
        si.hStdInput, si.hStdOutput, si.hStdError = (kernel32.GetStdHandle(h) for h in STD_HANDLES)
        pi = PROCESS_INFORMATION()
        line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        if not kernel32.CreateProcessW(None, line, None, None, True, IDLE_PRIORITY_CLASS, None, None,
                                       ctypes.byref(si), ctypes.byref(pi)):
            raise OSError(ctypes.get_last_error(), f"{command[0]} could not be started")
        try:
            kernel32.WaitForSingleObject(pi.hProcess, INFINITE)
            code = wintypes.DWORD()
            kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
            return int(code.value)
        finally:
            kernel32.CloseHandle(pi.hThread)
            kernel32.CloseHandle(pi.hProcess)
    finally:
        user32.CloseDesktop(desk)


def main(argv: list[str]) -> int:
    command = [sys.executable, "-c", CHECK] if argv == ["--check"] else argv
    if not command:
        print(__doc__)
        return 2
    if sys.platform != "win32":
        return subprocess.call(command)
    return run_hidden(command)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
