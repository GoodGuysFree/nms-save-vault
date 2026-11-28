"""Whether the game runs, on Linux (GGF 2026-11-28, Savecraft's Linux test kit: "No Man's Sky
is running (or Savecraft cannot tell)" with the game closed). Off Windows the core had no
process list at all, so the answer was always "cannot tell", which every app must treat as
running: Savecraft stayed read-only, and NMS Save Vault asked to confirm every change.

On Linux the list is /proc: each process's ``comm`` (its name, cut to 15 characters) and the
last part of its ``argv[0]``. Under Proton the game is ``NMS.exe``, often with a Windows path
in ``argv[0]``. The tests build a /proc of their own in a temp folder."""
from __future__ import annotations

from pathlib import Path

import pytest

from nms_save_vault.core import safety


def _proc(root: Path, pid: int, comm: str | None, argv0: bytes | None = None) -> Path:
    d = root / str(pid)
    d.mkdir(parents=True)
    if comm is not None:
        (d / "comm").write_text(comm + "\n", encoding="utf-8")
    if argv0 is not None:
        (d / "cmdline").write_bytes(argv0 + b"\0--some-arg\0")
    return d


@pytest.fixture
def proc(tmp_path):
    root = tmp_path / "proc"
    root.mkdir()
    (root / "self").mkdir()                     # not a process id: never read
    (root / "meminfo").write_text("MemTotal: 1 kB\n", encoding="utf-8")
    _proc(root, 1, "systemd", b"/sbin/init")
    _proc(root, 812, "steam", b"/home/u/.local/share/Steam/ubuntu12_32/steam")
    return root


def test_the_game_under_proton_is_found_by_its_name(proc):
    _proc(proc, 4242, "NMS.exe", b"Z:\\home\\u\\Steam\\steamapps\\common\\No Man's Sky\\Binaries\\NMS.exe")
    names = safety._proc_process_names(proc)
    assert "NMS.exe" in names
    assert "systemd" in names and "steam" in names


def test_the_game_is_found_by_its_command_line_when_its_name_is_wines(proc):
    _proc(proc, 4243, "wine64-preload",
          b"C:\\Program Files (x86)\\Steam\\steamapps\\common\\No Man's Sky\\Binaries\\NMS.exe")
    assert "NMS.exe" in safety._proc_process_names(proc)


def test_a_unix_path_in_the_command_line_counts_too(proc):
    _proc(proc, 4244, "python3", b"/opt/tools/NMS.exe")
    assert "NMS.exe" in safety._proc_process_names(proc)


def test_a_process_that_ends_mid_scan_or_cannot_be_read_is_skipped(proc, monkeypatch):
    _proc(proc, 900, None)                      # gone: no comm, no cmdline any more
    hidden = _proc(proc, 901, "root-thing", b"/usr/bin/root-thing")
    real = Path.read_bytes

    def read_bytes(self):
        if self.parent == hidden:
            raise PermissionError("not yours")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    names = safety._proc_process_names(proc)
    assert "systemd" in names and "root-thing" not in names


def test_no_process_list_at_all_cannot_tell(tmp_path):
    with pytest.raises(OSError):
        safety._proc_process_names(tmp_path / "no-proc-here")
    empty = tmp_path / "empty-proc"
    empty.mkdir()
    with pytest.raises(OSError):                # no process at all: not a real /proc
        safety._proc_process_names(empty)


def test_linux_answers_from_proc(proc, monkeypatch):
    monkeypatch.setattr(safety, "PROC_ROOT", proc)
    monkeypatch.setattr(safety.sys, "platform", "linux")
    monkeypatch.setattr(safety, "_process_names", safety._posix_process_names)
    assert safety.is_game_running() is False
    _proc(proc, 4242, "NMS.exe")
    assert safety.is_game_running() is True


def test_macos_still_cannot_tell(monkeypatch):
    monkeypatch.setattr(safety.sys, "platform", "darwin")
    monkeypatch.setattr(safety, "_process_names", safety._posix_process_names)
    assert safety.is_game_running() is None
