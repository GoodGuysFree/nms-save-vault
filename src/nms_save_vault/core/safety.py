"""Safety primitives: game-running detection, hashing, atomic file writes and an
inter-process lock.

Atomic writes use the write-temp-then-os.replace pattern so a crash or power loss can
never leave a half-written file in the live save directory.
"""
from __future__ import annotations

import errno
import hashlib
import logging
import math
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

if os.name == "nt":
    import msvcrt
else:
    import fcntl

log = logging.getLogger(__name__)

# The game executable is "NMS.exe" for the Steam, GOG and Microsoft Store / Game Pass editions
# (the same HelloGames game, packaged differently), so this one name covers all three.
NMS_PROCESS_NAME = "NMS.exe"
#: The game's process on macOS, where it runs natively as the app "No Man's Sky.app": its
#: executable, Contents/MacOS/<name>. The names are GUESSES (GGF 2026-12-10: no Mac to check
#: on); any executable inside the bundle (:data:`NMS_MAC_BUNDLE`) counts too, whatever its
#: name (Savecraft 353). A Mac player's report confirms or corrects them.
NMS_MAC_PROCESS_NAMES = ("No Man's Sky", "NMS")
NMS_MAC_BUNDLE = "No Man's Sky.app/Contents/MacOS/"
#: The ``ps`` that lists every process's executable on macOS (its full path, or its name).
#: ``-ww``: never cut to the terminal's width (a ``COLUMNS`` the app inherits would cut a long
#: path before the game's name: a wrong "not running", REVIEW_CORE CORE-01).
PS_COMMAND = ("/bin/ps", "-axww", "-o", "comm=")


def is_game_running() -> bool | None:
    """Return True/False if NMS is running, or None if it could not be determined.

    Callers should treat None as "unknown" and warn.
    """
    try:
        names = _process_names()
    except OSError:
        return None
    # the Mac names only on a Mac: a Linux tool named "nms" is not the game (CORE-07)
    mac = NMS_MAC_PROCESS_NAMES if sys.platform == "darwin" else ()
    wanted = {n.lower() for n in (NMS_PROCESS_NAME, *mac)}
    return any(name.lower() in wanted for name in names)


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _ProcessEntry(ctypes.Structure):
        """PROCESSENTRY32W."""

        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    _TH32CS_SNAPPROCESS = 0x00000002
    _ERROR_NO_MORE_FILES = 18
    _INVALID_HANDLE = ctypes.c_void_p(-1).value

    # A private WinDLL, so these prototypes never clash with ``ctypes.windll.kernel32``'s.
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _kernel32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry))
    _kernel32.Process32FirstW.restype = wintypes.BOOL
    _kernel32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry))
    _kernel32.Process32NextW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _toolhelp_process_names() -> list[str]:
        """The image name of every running process, read in-process from the kernel's process
        list. This replaced a hidden ``tasklist`` child: an app silently spawning a system
        tool to enumerate processes is what behavioural antivirus watches for (issue #2).
        Needs no access to the processes themselves, so elevated ones are listed too. Raises
        OSError when the list cannot be read in full: a partial list could miss the game."""
        snapshot = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        if snapshot is None or snapshot == _INVALID_HANDLE:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = _ProcessEntry()
            entry.dwSize = ctypes.sizeof(_ProcessEntry)
            names: list[str] = []
            more = _kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                names.append(entry.szExeFile)
                more = _kernel32.Process32NextW(snapshot, ctypes.byref(entry))
            error = ctypes.get_last_error()
            if error != _ERROR_NO_MORE_FILES:
                raise ctypes.WinError(error)
            return names
        finally:
            _kernel32.CloseHandle(snapshot)

    _process_names = _toolhelp_process_names

else:

    def _process_names() -> list[str]:
        return _posix_process_names()


#: Linux's process list (a constant, so the tests can give it one of their own).
PROC_ROOT = Path("/proc")


def _posix_process_names() -> list[str]:
    """Off Windows: Linux reads :data:`PROC_ROOT` (GGF 2026-11-28: with no probe at all the
    answer was always "cannot tell", and Savecraft stayed read-only with the game closed);
    macOS asks ``ps`` (:func:`_ps_process_names`, Savecraft 348). Other systems raise
    OSError: cannot tell yet."""
    if sys.platform.startswith("linux"):
        return _proc_process_names(PROC_ROOT)
    if sys.platform == "darwin":
        try:
            return _libproc_process_names()
        except OSError:
            return _ps_process_names()      # libproc not to be had: ps, as before
    raise OSError(errno.ENOSYS, "no game-process probe on this platform yet")


#: The system library that lists processes on macOS (part of libSystem on every macOS).
LIBPROC = "/usr/lib/libproc.dylib"
_PROC_PIDPATHINFO_MAXSIZE = 4096


def _libproc_process_names(lib=None) -> list[str]:
    """Every process's executable name on macOS, asked of the system's process list
    (``proc_listallpids`` and ``proc_pidpath``): no program is started and nothing is opened,
    so nothing can make macOS prompt, and it takes milliseconds where ``ps`` took up to a second
    (GGF 2026-12-29, a Mac tester's PR). A process whose path the system will not give (another
    user's) is skipped. Names as :func:`_ps_process_names` makes them. Raises OSError when the
    list cannot be had: cannot tell."""
    import ctypes

    if lib is None:
        try:
            lib = ctypes.CDLL(LIBPROC, use_errno=True)
        except OSError as exc:
            raise OSError(errno.ENOSYS, f"libproc could not be loaded: {exc}") from exc
    count = lib.proc_listallpids(None, 0)
    if count <= 0:
        raise OSError(errno.EIO, "the process list could not be read")
    pids = (ctypes.c_int * (count + 64))()
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    if count <= 0:
        raise OSError(errno.EIO, "the process list could not be read")
    paths = []
    path = ctypes.create_string_buffer(_PROC_PIDPATHINFO_MAXSIZE)
    for pid in pids[:count]:
        if pid > 0 and lib.proc_pidpath(pid, path, _PROC_PIDPATHINFO_MAXSIZE) > 0:
            paths.append(path.value.decode("utf-8", "replace"))
    return _names_from_paths(paths, "the process list names no process")


def _ps_process_names(run=None) -> list[str]:
    """Every process's executable name on macOS, from :data:`PS_COMMAND`: the last part of
    each path it lists (``.../No Man's Sky.app/Contents/MacOS/No Man's Sky`` gives ``No Man's
    Sky``); an executable inside the game's bundle (:data:`NMS_MAC_BUNDLE`) is listed as the
    game's first name too, whatever it is called. ``ps`` that fails, cannot run or lists
    nothing raises OSError: cannot tell."""
    import subprocess

    try:
        done = (run or subprocess.run)(list(PS_COMMAND), capture_output=True, timeout=10,
                                       check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError(errno.EIO, f"ps could not run: {exc}") from exc
    if done.returncode != 0:
        raise OSError(errno.EIO, f"ps failed ({done.returncode})")
    return _names_from_paths(done.stdout.decode("utf-8", "replace").splitlines(),
                             "ps lists no process")


def _names_from_paths(paths, nothing: str) -> list[str]:
    """The last part of each executable path; one inside the game's bundle
    (:data:`NMS_MAC_BUNDLE`) is listed as the game's first name too. None at all raises
    OSError(``nothing``): cannot tell."""
    names = []
    for line in paths:
        line = line.strip()
        if line:
            names.append(line.rsplit("/", 1)[-1])
            if NMS_MAC_BUNDLE.lower() in line.lower():
                names.append(NMS_MAC_PROCESS_NAMES[0])
    if not names:
        raise OSError(errno.ENOENT, nothing)
    return names


def _proc_process_names(root: Path) -> list[str]:
    """Every process's name in a Linux ``/proc`` at ``root``: its ``comm`` (cut to 15
    characters by the kernel) and the last part of its ``argv[0]``, split at ``/`` and at the
    backslash (under Proton the game runs as ``NMS.exe``, often named by a Windows path). A
    process that
    ends during the scan, or that is another user's and cannot be read, is skipped: the game
    is the user's own. A list that cannot be read at all, or lists no process, raises OSError:
    cannot tell."""
    entries = [e for e in os.listdir(root) if e.isdigit()]
    if not entries:
        raise OSError(errno.ENOENT, f"{root} lists no process")
    names: list[str] = []
    for pid in entries:
        folder = Path(root) / pid
        try:
            comm = (folder / "comm").read_bytes().decode("utf-8", "replace").strip()
        except OSError:                 # ended during the scan, or not ours to read
            continue
        if comm:
            names.append(comm)
        try:
            argv0 = (folder / "cmdline").read_bytes().split(b"\x00", 1)[0]
        except OSError:
            continue
        last = argv0.decode("utf-8", "replace").replace("\\", "/").rsplit("/", 1)[-1]
        if last and last != comm:
            names.append(last)
    return names


def sha256_file(path: str | Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def copy_and_hash(src: str | Path, dst: str | Path, chunk: int = 1 << 20) -> str:
    """Copy ``src`` to ``dst`` (contents, then times, like ``shutil.copy2``) reading the
    source once, and return the sha256 of the bytes read."""
    h = hashlib.sha256()
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        for block in iter(lambda: fi.read(chunk), b""):
            h.update(block)
            fo.write(block)
        fo.flush()
        os.fsync(fo.fileno())       # on disk before anything records the copy as a backup
    shutil.copystat(src, dst)
    return h.hexdigest()


def fsync_tree(folder: str | Path) -> None:
    """Make the folders of a freshly copied tree durable (where a directory can be synced), so
    the files in them are found after a power loss; the files themselves were synced as written."""
    for dirpath, _dirs, _files in os.walk(folder):
        fsync_dir(dirpath)
    fsync_dir(Path(folder).parent)


def same_path(a: str | os.PathLike, b: str | os.PathLike) -> bool:
    """Whether two paths name the same file or folder here: resolved (junctions, ``..``,
    8.3 names) and compared as the OS compares names. A path that cannot be resolved is
    compared as written, made absolute."""
    def key(path) -> str:
        try:
            return os.path.normcase(str(Path(path).resolve()))
        except OSError:
            return os.path.normcase(os.path.abspath(os.fspath(path)))

    return key(a) == key(b)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


#: Windows refuses to replace a file another process holds open for a moment (a reader,
#: Defender, the search indexer, Steam Cloud: WinError 5/32); the replace is tried again for
#: about a second before it fails. Elsewhere a refusal is real.
REPLACE_RETRY = os.name == "nt"
REPLACE_TRIES = 6
REPLACE_PAUSE = 0.2


MOVEFILE_REPLACE_EXISTING = 0x1
MOVEFILE_WRITE_THROUGH = 0x8


def _move_file_ex(src: str | Path, dst: str | Path, flags: int) -> None:
    """Windows' MoveFileExW; raises the ``OSError`` its error code names (5/32: a
    ``PermissionError``, as ``os.replace`` raises)."""
    import ctypes
    from ctypes import wintypes

    global _MOVE
    if _MOVE is None:
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD)
        move.restype = wintypes.BOOL
        _MOVE = move
    if not _MOVE(os.fspath(src), os.fspath(dst), flags):
        code = ctypes.get_last_error()
        raise OSError(None, ctypes.FormatError(code).strip(), os.fspath(dst), code)


_MOVE = None


def durable_replace(src: str | Path, dst: str | Path) -> None:
    """``os.replace``, on disk when it returns (GGF 2026-11-28: a power-out must not leave a
    rename only in memory while the journal's next line is on disk). Windows: MoveFileExW
    with write-through, since a folder cannot be synced there. Elsewhere: the rename, then
    the folders it touched are synced."""
    if os.name == "nt":
        _move_file_ex(src, dst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)
        return
    os.replace(src, dst)
    fsync_dir(Path(dst).parent)
    if Path(src).parent != Path(dst).parent:
        fsync_dir(Path(src).parent)


def _replace_retrying(src: str | Path, dst: str | Path) -> None:
    for attempt in range(REPLACE_TRIES if REPLACE_RETRY else 1):
        try:
            durable_replace(src, dst)  # atomic on same volume (Windows & POSIX), on disk
            return
        except PermissionError:
            if attempt + 1 >= (REPLACE_TRIES if REPLACE_RETRY else 1):
                raise
            time.sleep(REPLACE_PAUSE)


def atomic_write_bytes(path: str | Path, data: bytes, temp_prefix: str = ".tmp_") -> None:
    """Write ``data`` to ``path`` atomically (temp file in same dir, fsync, os.replace). The
    temp file is ``<temp_prefix><random>.part``, so a caller can recognise its own leftovers.
    A replace refused for a moment (Windows: the file held open) is tried again."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=temp_prefix, suffix=".part")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        _replace_retrying(tmp, path)
    except BaseException:
        _silent_unlink(tmp)
        raise
    fsync_dir(path.parent)      # a no-op on Windows, where the replace is written through


def write_files_together(files: Mapping[Path, bytes]) -> None:
    """Write each file atomically, all or none: when one fails, the ones already written are
    put back as they were (a file that was not there is removed again) and the error is raised
    (``accountdata.hg`` must never be left with the other ``mf_accountdata.hg``)."""
    before: dict[Path, bytes | None] = {}
    for path in files:
        path = Path(path)
        try:
            before[path] = path.read_bytes()
        except FileNotFoundError:
            before[path] = None
    done: list[Path] = []
    try:
        for path, data in files.items():
            atomic_write_bytes(Path(path), data)
            done.append(Path(path))
    except BaseException:
        for path in reversed(done):
            try:
                if before[path] is None:
                    _silent_unlink(path)
                else:
                    atomic_write_bytes(path, before[path])
            except OSError:
                log.exception("could not put %s back after a failed write", path)
        raise


def fsync_dir(path: str | Path) -> None:
    """Make a rename or a new file inside ``path`` durable. POSIX: fsync the directory itself,
    since a file's fsync does not cover its directory entry. Windows: no-op (no directory
    handle to flush; NTFS journals the rename). A file system that cannot fsync a directory
    (EINVAL, some network mounts) is accepted: nothing more can be done there."""
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError as e:
        if e.errno != errno.EINVAL:
            raise
    finally:
        os.close(fd)


def process_alive(pid: object) -> bool:
    """Whether process ``pid`` of this machine is running. An unknown or unusable id is not
    (the caller then treats what it wrote as cut off). A reused id reads as running: the
    caller keeps what it found for a later look, it never deletes on that."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        kernel32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
        kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
        handle = kernel32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5                # ERROR_ACCESS_DENIED: it exists
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                            # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def machine_tag() -> str:
    """This machine, as a short hash (never its name): whether a process id written to a
    shared vault is one of this machine's."""
    import socket
    return hashlib.sha256(socket.gethostname().encode("utf-8", "replace")).hexdigest()[:16]


def atomic_copy(src: str | Path, dst: str | Path, preserve_mtime: bool = True) -> None:
    """Copy ``src`` to ``dst`` atomically, preserving modification time by default."""
    src = Path(src)
    data = src.read_bytes()
    atomic_write_bytes(dst, data)
    if preserve_mtime:
        st = src.stat()
        os.utime(dst, (st.st_atime, st.st_mtime))


def set_file_mtime(path: str | Path, unix_ts: float) -> None:
    os.utime(path, (unix_ts, unix_ts))


# --- inter-process lock -------------------------------------------------------

#: How a non-blocking lock attempt reports "someone else holds it": msvcrt says EACCES,
#: flock says EWOULDBLOCK.
_LOCK_BUSY = frozenset(
    e for e in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, getattr(errno, "EDEADLOCK", None))
    if e is not None
)

#: How a file system without locking support (some network shares) refuses the attempt.
#: msvcrt reports such a share as EINVAL; from flock, EINVAL is a real error and is raised.
_LOCK_UNSUPPORTED = frozenset(
    e for e in (errno.ENOLCK, errno.ENOSYS, errno.EOPNOTSUPP, getattr(errno, "ENOTSUP", None),
                errno.EINVAL if os.name == "nt" else None)
    if e is not None
)


@dataclass
class _LockRecord:
    """This process's side of one lock file. Its threading.Lock makes the threads of this
    process wait on each other instead of all polling the OS lock (no fairness promised), and
    ``owner`` catches a second acquisition on the holding thread."""

    thread_lock: threading.Lock = field(default_factory=threading.Lock)
    owner: int | None = None
    users: int = 0  # the holder plus the waiters; the record is dropped when it reaches 0


_registry_guard = threading.Lock()
_lock_records: dict[str, _LockRecord] = {}


class LockTimeout(OSError):
    """Another holder kept an :func:`exclusive_lock` past the caller's timeout."""


@dataclass
class LockHandle:
    path: Path
    warning: str | None = None  # set when the file system cannot lock: the body ran unlocked


@contextmanager
def exclusive_lock(
    path: str | Path, *, timeout: float = 10.0, poll: float = 0.05
) -> Iterator[LockHandle]:
    """Exclusive inter-process lock on ``path`` (created if absent, never deleted).

    Windows: ``msvcrt.locking`` on byte 0; POSIX: ``flock(LOCK_EX | LOCK_NB)``. Retries every
    ``poll`` s until ``timeout`` (``math.inf`` waits for ever), then raises
    :class:`LockTimeout`. The OS releases the lock when the holder dies, so there are no stale
    locks. Not re-entrant: acquiring it again on the thread that holds it raises
    ``RuntimeError``. If the file system cannot lock, the body runs anyway with a warning on
    the yielded handle (and in the log).
    """
    if math.isnan(timeout):
        raise ValueError("exclusive_lock timeout must be a number of seconds, not NaN")
    path = Path(path)
    # resolve() so a junction, symlink, 8.3 name or subst drive is the same lock. Best
    # effort: hard links and case variants are not unified; callers use one canonical path.
    key = os.path.normcase(str(path.resolve()))
    me = threading.get_ident()
    deadline = time.monotonic() + timeout
    record: _LockRecord | None = None
    acquired = False
    try:
        with _registry_guard:
            candidate = _lock_records.setdefault(key, _LockRecord())
            if candidate.owner == me:
                raise RuntimeError(f"the lock on {path.name} is not re-entrant")
            candidate.users += 1
            record = candidate
        wait = min(max(0.0, timeout), threading.TIMEOUT_MAX)
        acquired = record.thread_lock.acquire(timeout=wait)
        if not acquired:
            raise _lock_timeout(path, timeout)
        with _registry_guard:
            record.owner = me
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = _open_lock_file(path)
        try:
            handle = LockHandle(path)
            locked = _acquire_os_lock(fd, handle, deadline, timeout, poll)
            try:
                yield handle
            finally:
                if locked:
                    _release_os_lock(fd, path)
        finally:
            os.close(fd)
    finally:
        # Also reached by an interrupt while waiting: the count and the lock never leak.
        if record is not None:
            with _registry_guard:
                if acquired:
                    record.owner = None
                    record.thread_lock.release()
                record.users -= 1
                _drop_unused(key, record)


def _drop_unused(key: str, record: _LockRecord) -> None:
    """Forget a record nobody holds or waits on (call under ``_registry_guard``)."""
    if record.users == 0 and _lock_records.get(key) is record:
        del _lock_records[key]


def _open_lock_file(path: Path) -> int:
    try:
        return os.open(path, os.O_RDWR | os.O_CREAT, 0o666)
    except OSError as denied:
        if not isinstance(denied, PermissionError) and denied.errno != errno.EROFS:
            raise
        # A read-only lock file or file system still locks through a read-only descriptor,
        # with msvcrt and flock alike.
        try:
            return os.open(path, os.O_RDONLY)
        except OSError:
            raise denied from None


def _acquire_os_lock(
    fd: int, handle: LockHandle, deadline: float, timeout: float, poll: float
) -> bool:
    """Take the OS lock on ``fd``; False when the file system cannot lock at all."""
    while True:
        try:
            _try_os_lock(fd)
            return True
        except OSError as e:
            if e.errno in _LOCK_UNSUPPORTED:
                handle.warning = (
                    f"file locking is not supported where {handle.path.name} lives "
                    f"({e.strerror}); continuing without the lock"
                )
                log.warning(handle.warning)
                return False
            if e.errno not in _LOCK_BUSY:
                raise
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise _lock_timeout(handle.path, timeout)
        time.sleep(min(poll, remaining))


def _lock_timeout(path: Path, timeout: float) -> LockTimeout:
    return LockTimeout(f"timed out after {timeout:g} s waiting for the lock on {path.name}")


def _release_os_lock(fd: int, path: Path) -> None:
    try:
        _os_unlock(fd)
    except OSError as e:
        # Closing the descriptor right after releases the lock anyway.
        log.warning("could not unlock %s explicitly: %s", path.name, e)


if os.name == "nt":

    def _try_os_lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _os_unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:

    def _try_os_lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _os_unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


def _silent_unlink(path: str | Path) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


# --- long paths and links ---------------------------------------------------------------------

EXT_PREFIX = "\\\\?\\"


def long_path(path: str | Path) -> Path:
    """On Windows the extended-length form (the extended-length prefix), which lifts the 260 character
    limit for stat and open; elsewhere the path as it is. For reading and measuring: callers
    keep reporting the paths they were given."""
    p = Path(path)
    if os.name != "nt":
        return p
    text = os.path.abspath(p)
    if text.startswith(EXT_PREFIX):
        return Path(text)
    if text.startswith("\\\\"):
        return Path(EXT_PREFIX + "UNC\\" + text[2:])
    return Path(EXT_PREFIX + text)


def plain_path(path: str | Path) -> Path:
    """The inverse of :func:`long_path`, for comparing paths."""
    text = str(path)
    if text.startswith(EXT_PREFIX + "UNC\\"):
        return Path("\\\\" + text[len(EXT_PREFIX) + 4:])
    if text.startswith(EXT_PREFIX):
        return Path(text[len(EXT_PREFIX):])
    return Path(path)


def link_kind(path: str | Path) -> str:
    """"" for a plain file or folder; "cloud" for a cloud placeholder (OneDrive Files On-Demand,
    reparse tags 0x9000?01A); "link" for a symbolic link or any other reparse point (a
    directory junction is no ``is_symlink`` but os.walk and the like follow it), or a path
    that cannot be examined."""
    try:
        st = os.lstat(long_path(path))
    except OSError:
        return "link"
    reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    if not (stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & reparse):
        return ""
    tag = getattr(st, "st_reparse_tag", 0)
    return "cloud" if tag & 0xFFFF0FFF == 0x9000001A else "link"


def is_link(path: str | Path) -> bool:
    """A symlink or a junction (not a cloud placeholder) that exists; never followed."""
    return os.path.lexists(long_path(path)) and link_kind(path) == "link"
