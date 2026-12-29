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


class _Ps:
    """``ps -axo comm=`` as macOS answers it: each process's executable path, or name."""

    def __init__(self, lines, returncode=0, error=None):
        self.lines, self.returncode, self.error, self.asked = lines, returncode, error, []

    def __call__(self, args, **_kw):
        self.asked.append(args)
        if self.error is not None:
            raise self.error
        from types import SimpleNamespace
        return SimpleNamespace(returncode=self.returncode,
                               stdout="\n".join(self.lines).encode("utf-8"))


MAC_PROCESSES = ["/sbin/launchd", "/System/Library/CoreServices/Finder.app/Contents/MacOS/Finder",
                 "/Applications/Steam.app/Contents/MacOS/steam_osx", "zsh"]
MAC_GAME = ("/Users/me/Library/Application Support/Steam/steamapps/common/No Man's Sky/"
            "No Man's Sky.app/Contents/MacOS/No Man's Sky")


def _on_mac(monkeypatch, ps):
    monkeypatch.setattr(safety.sys, "platform", "darwin")
    monkeypatch.setattr(safety, "_process_names", safety._posix_process_names)
    monkeypatch.setattr(safety, "_ps_process_names",
                        lambda run=None, real=safety._ps_process_names: real(ps))


def test_macos_answers_from_ps(monkeypatch):
    """Savecraft 348: on a Mac every save opened read-only, as the check could not tell. The
    game's Mac name is a guess (GGF 2026-12-10: no Mac to check it on)."""
    ps = _Ps(MAC_PROCESSES)
    _on_mac(monkeypatch, ps)
    assert safety.is_game_running() is False
    assert ps.asked == [["/bin/ps", "-axww", "-o", "comm="]]
    ps.lines = [*MAC_PROCESSES, MAC_GAME]
    assert safety.is_game_running() is True


def test_macos_knows_the_game_by_its_bundle_whatever_the_program_is_called(monkeypatch):
    """Savecraft 353: the name is a guess; any program inside the game's app bundle is it."""
    ps = _Ps([*MAC_PROCESSES, "/Applications/No Man's Sky.app/Contents/MacOS/HelloGames"])
    _on_mac(monkeypatch, ps)
    assert safety.is_game_running() is True
    ps.lines = [*MAC_PROCESSES, "NMS"]                  # a bare name, as ps may print it
    assert safety.is_game_running() is True


def test_macos_cannot_tell_when_ps_fails(monkeypatch):
    for ps in (_Ps([], error=FileNotFoundError(2, "no ps")), _Ps(MAC_PROCESSES, returncode=1),
               _Ps([])):
        _on_mac(monkeypatch, ps)
        assert safety.is_game_running() is None


def test_the_mac_names_are_only_the_game_on_a_mac(proc, monkeypatch):
    """REVIEW_CORE CORE-07: a Linux tool named "nms" is not the game."""
    monkeypatch.setattr(safety, "PROC_ROOT", proc)
    monkeypatch.setattr(safety.sys, "platform", "linux")
    monkeypatch.setattr(safety, "_process_names", safety._posix_process_names)
    _proc(proc, 4243, "nms")
    assert safety.is_game_running() is False


def test_another_system_still_cannot_tell(monkeypatch):
    monkeypatch.setattr(safety.sys, "platform", "sunos5")
    monkeypatch.setattr(safety, "_process_names", safety._posix_process_names)
    assert safety.is_game_running() is None


class _LibProc:
    """The two libproc calls, as macOS answers them: ``paths`` by pid (None: not allowed)."""

    def __init__(self, paths):
        self.paths = paths

    def proc_listallpids(self, buf, size):
        if buf is None:
            return len(self.paths)
        for i, pid in enumerate(self.paths):
            buf[i] = pid
        return len(self.paths)

    def proc_pidpath(self, pid, buf, size):
        import ctypes
        path = self.paths[pid]
        if path is None:
            return 0
        raw = path.encode("utf-8")
        ctypes.memmove(buf, raw, len(raw))
        buf[len(raw)] = b"\0"
        return len(raw)


def test_macos_asks_the_process_list_and_starts_no_program(monkeypatch):
    """GGF 2026-12-29 (a Mac tester's PR): ps took up to a second and started a program;
    libproc lists the processes in-process. Another user's process (no path) is skipped."""
    def no_ps(*a, **k):
        raise AssertionError("no program may be started")
    monkeypatch.setattr(safety, "_ps_process_names", no_ps)
    lib = _LibProc({1: "/sbin/launchd", 7: None, 42: MAC_GAME})
    assert "No Man's Sky" in safety._libproc_process_names(lib)
    lib = _LibProc({1: "/sbin/launchd", 9: MAC_PROCESSES[1]})
    names = safety._libproc_process_names(lib)
    assert "No Man's Sky" not in names and "Finder" in names
    with pytest.raises(OSError):
        safety._libproc_process_names(_LibProc({}))


def test_macos_falls_back_to_ps_when_libproc_cannot_be_had(monkeypatch):
    ps = _Ps([*MAC_PROCESSES, MAC_GAME])
    _on_mac(monkeypatch, ps)
    monkeypatch.setattr(safety, "LIBPROC", "/no/such/libproc.dylib")
    assert safety.is_game_running() is True and ps.asked
