"""Persistent app configuration: the *live* save sources the app manages.

``state.json`` records the live save folders the app knows about -- one entry per
Steam account and per Xbox / Game Pass account -- each tagged with its platform,
the account it belongs to, whether it is writable, and a human label. Backups are
*not* listed here; they are tracked by the catalog (see ``catalog.py``). Keeping
the two apart means the UI can cleanly show "these are your live saves" separately
from "these are your backups".

Discovery (``discover.py``) builds the initial state on first run; thereafter this
file is authoritative and is only refreshed when the user asks for a rescan, which
merges newly found sources without clobbering anything the user has edited.
"""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import platform

log = logging.getLogger(__name__)

STATE_VERSION = 2  # v2: Xbox sources are writable (same-platform). See _migrate().

ROLE_LIVE = "live"

PLATFORM_STEAM = "steam"
PLATFORM_XBOX = "xbox"

ORIGIN_AUTO = "auto"      # added by discovery; a rescan may refresh it
ORIGIN_MANUAL = "manual"  # added/edited by the user; a rescan never touches it
ORIGIN_APP = "app"        # a folder an app brought for one session; never saved


@dataclass
class Source:
    """A live save folder the app manages."""

    id: str
    platform: str
    account: str
    path: str
    label: str = ""
    role: str = ROLE_LIVE
    writable: bool = True
    origin: str = ORIGIN_AUTO
    enabled: bool = True

    @property
    def exists(self) -> bool:
        return bool(self.path) and Path(self.path).is_dir()


def _source_from_dict(d: dict) -> Source:
    return Source(
        id=d["id"],
        platform=d["platform"],
        account=d.get("account", ""),
        path=d["path"],
        label=d.get("label", ""),
        role=d.get("role", ROLE_LIVE),
        writable=d.get("writable", True),
        origin=d.get("origin", ORIGIN_AUTO),
        enabled=d.get("enabled", True),
    )


def _float_or(value, fallback: float) -> float:
    """state.json is hand-editable, so a non-numeric value must not stop the app."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _size_or_off(value) -> int:
    """A size in bytes as state.json may hold it; anything else (hand-edited) is off (0)."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


@dataclass
class AppState:
    """The whole on-disk configuration."""

    sources: list[Source] = field(default_factory=list)
    vault: str | None = None
    version: int = STATE_VERSION
    # UI preferences. "system" follows the Windows light/dark setting.
    theme: str = "system"
    # Font zoom factor (Ctrl+/Ctrl-); 1.0 is the platform's own font size.
    font_scale: float = 1.0
    # Update checking: "ask" until the user answers, then "on" or "off". This is the only
    # thing that makes the app contact the network, so it stays off until asked.
    update_check: str = "ask"
    update_last_check: str = ""  # ISO date of the last check; throttles to once a day
    # Per-machine window preferences of the GUI (D6 3.15): last tab, live-area mode, sort,
    # columns, ... A plain dict the GUI owns; this module only keeps it.
    ui: dict = field(default_factory=dict)
    # The vault size (bytes) past which the status bar reminds the owner to thin the vault
    # (docs/thinning.md); 0 = no reminder.
    thin_reminder_bytes: int = 0

    # --- lookups -------------------------------------------------------------

    @property
    def live_sources(self) -> list[Source]:
        return [s for s in self.sources if s.role == ROLE_LIVE and s.enabled]

    def get(self, source_id: str) -> Source | None:
        return next((s for s in self.sources if s.id == source_id), None)

    def upsert(self, source: Source) -> None:
        self.sources = [s for s in self.sources if s.id != source.id]
        self.sources.append(source)

    def remove(self, source_id: str) -> None:
        self.sources = [s for s in self.sources if s.id != source_id]

    # --- (de)serialization ---------------------------------------------------

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "vault": self.vault,
            "theme": self.theme,
            "font_scale": self.font_scale,
            "update_check": self.update_check,
            "update_last_check": self.update_last_check,
            "ui": self.ui,
            "thin_reminder_bytes": self.thin_reminder_bytes,
            "sources": [asdict(s) for s in self.sources],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "AppState":
        state = cls(
            sources=[_source_from_dict(s) for s in d.get("sources", [])],
            vault=d.get("vault"),
            version=d.get("version", STATE_VERSION),
            theme=d.get("theme", "system"),
            font_scale=_float_or(d.get("font_scale"), 1.0),
            update_check=d.get("update_check", "ask"),
            update_last_check=d.get("update_last_check", ""),
            ui=d["ui"] if isinstance(d.get("ui"), dict) else {},
            thin_reminder_bytes=_size_or_off(d.get("thin_reminder_bytes")),
        )
        _migrate(state)
        return state


def _migrate(state: "AppState") -> None:
    """Heal configs written by older app versions, in place, on load.

    v1 -> v2: same-platform Xbox writes are now supported, but v1 saved every Xbox source as
    read-only (``writable=False``). Flip them so existing installs gain the feature on the
    next launch without a manual rescan."""
    if state.version < 2:
        for s in state.sources:
            if s.platform == PLATFORM_XBOX:
                s.writable = True
    state.version = STATE_VERSION


def install_dir(host: platform.Host | None = None) -> Path:
    """The directory the app runs from -- where the config is kept.

    The packaged app is a portable runtime whose launcher is a renamed copy of the
    signed CPython executable, so there is no ``sys.frozen`` to test. Its bootstrap
    (``packaging/sitecustomize.py``) exports ``NMSVAULT_PORTABLE_ROOT``, the folder
    holding that launcher (the install dir, e.g.
    ``%LOCALAPPDATA%\\Programs\\NMSSaveVault``), so the config sits next to the
    program and is portable with it. When running from source we keep the config out
    of the source tree, in a dedicated per-user folder.
    """
    env = host.env if host is not None else os.environ
    portable_root = env.get("NMSVAULT_PORTABLE_ROOT")
    if portable_root:
        return Path(portable_root)
    return platform.user_config_dir(host)


def default_state_path(host: platform.Host | None = None) -> Path:
    """``state.json`` lives in the install directory (next to the executable)."""
    return install_dir(host) / "state.json"


#: Where install.bat puts the app on Windows, under %LOCALAPPDATA%.
WINDOWS_INSTALL = ("Programs", "NMSSaveVault")


def state_candidates(host: platform.Host | None = None) -> list[Path]:
    """Every file that may name the vault NMS Save Vault uses, as another app sharing it sees
    it: the pointer NMS Save Vault writes whenever it saves its settings (:data:`POINTER`),
    then the ``state.json`` files of a Vault older than the pointer - this process's own, the
    installed app's (Windows), the per-user config folder (a run from source)."""
    host = host or platform.Host.current()
    out = [pointer_path(host), default_state_path()]
    local = host.env.get("LOCALAPPDATA")
    if host.system == platform.WINDOWS and local:
        out.append(Path(local).joinpath(*WINDOWS_INSTALL) / "state.json")
    out.append(platform.user_config_dir(host) / "state.json")
    seen: set[str] = set()
    return [p for p in out if not (_key(p) in seen or seen.add(_key(p)))]


def configured_vault(host: platform.Host | None = None) -> Path | None:
    """The vault folder chosen in NMS Save Vault (File > Choose vault folder), or None when no
    file of :func:`state_candidates` names one that exists. Only reads: unlike :func:`load`,
    a damaged file is skipped, never moved aside."""
    return _chosen(host, must_exist=True)


def chosen_vault(host: platform.Host | None = None) -> Path | None:
    """:func:`configured_vault`, but also when its folder cannot be found now (a drive that is
    not connected): an app sharing the vault must then wait for it, never use another one."""
    return _chosen(host, must_exist=False)


def _chosen(host: platform.Host | None, *, must_exist: bool) -> Path | None:
    trusted: tuple[Path, float] | None = None      # a pointer whose settings cannot say
    newer: list[tuple[float, Path]] = []            # choices made after that pointer
    for path in state_candidates(host):
        chosen = _named_vault(path, must_exist)
        if chosen is None:
            continue
        if path.name == POINTER:
            settings = _read_json(path).get("state")
            # The pointer holds only while the settings that wrote it still choose that vault:
            # an older NMS Save Vault that switched vaults leaves it stale. Settings on a drive
            # that is not connected cannot say: then the pointer is trusted (a portable kit),
            # unless a settings file written after it chooses another vault that is there.
            if not isinstance(settings, str):
                continue
            if not must_exist and unplugged(Path(settings)):
                trusted = (chosen, _mtime(path))
                continue
            if _named_vault(Path(settings), must_exist) != chosen:
                continue
            return chosen
        if trusted is None:
            return chosen
        if chosen.is_dir() and _mtime(path) > trusted[1]:
            newer.append((_mtime(path), chosen))
    if newer:
        return max(newer, key=lambda pair: pair[0])[1]      # the newest choice
    return trusted[0] if trusted is not None else None


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


_realpath, _exists, _ismount = os.path.realpath, os.path.exists, os.path.ismount

#: Where removable drives are mounted off Windows (SD cards, USB sticks, a Steam Deck's card).
REMOVABLE_MOUNTS = ("/media/", "/run/media/", "/mnt/", "/Volumes/")


def unplugged(path, posix: bool | None = None) -> bool:
    """Whether ``path`` is on a drive (or share) that is not there now - not merely a folder
    that is gone from a drive that is. Off Windows every path starts at "/", so a missing
    folder where removable drives are mounted counts as unplugged."""
    posix = os.name != "nt" if posix is None else posix
    if posix:
        text = _realpath(str(path).replace("\\", "/"))   # a link to a card counts as the card
        if not text.startswith(REMOVABLE_MOUNTS):
            return False
        try:
            if _exists(text):
                return False
            # the nearest folder that is there: a mounted disk means the folder was deleted
            parent = text.rstrip("/")
            while parent and not _exists(parent):
                parent = parent.rsplit("/", 1)[0] or "/"
                if parent == "/":
                    break
            return not _ismount(parent or "/") or parent in ("", "/")
        except OSError:
            return True
    anchor = Path(path).anchor
    try:
        return bool(anchor) and not Path(anchor).exists()
    except OSError:
        return True


def _where(path: Path) -> str:
    return f"{path.parent.name}{os.sep}{path.name}"


def vault_settings(host: platform.Host | None = None) -> list[AppState]:
    """Every settings file of NMS Save Vault another app sharing the vault can find, the one in
    use first: the file the pointer names while it still chooses the pointer's vault, then the
    ``state.json`` files of :func:`state_candidates` that exist. Empty when there is none. Only
    reads. A file that exists but cannot be read, the pointer included, and settings the
    pointer names that are gone (a drive not connected) raise ``ValueError``: what they switch
    off is then not known, and is never guessed. Settings the pointer names that were deleted
    from a drive that is there give way to the other files; with none, that raises too."""
    def strict(path: Path) -> dict:
        try:
            raw = json.loads(path.read_bytes().decode("utf-8-sig"))
        except (OSError, ValueError) as exc:
            raise ValueError(f"NMS Save Vault's settings ({_where(path)}) cannot be read") from exc
        if not isinstance(raw, dict):
            raise ValueError(f"NMS Save Vault's settings ({_where(path)}) cannot be read")
        return raw

    files: list[Path] = []
    stale: list[Path] = []
    for path in state_candidates(host):
        if path.name != POINTER:
            files.append(path)
        elif path.is_file():
            pointer = strict(path)
            named = pointer.get("state")
            if not isinstance(named, str) or not named.strip():
                raise ValueError(f"NMS Save Vault's settings ({_where(path)}) cannot be read")
            settings = Path(named)
            if not settings.is_file() and not unplugged(settings):
                # deleted from a drive that is there (a kit folder rebuilt or removed): the
                # pointer gives way to the other settings files, as _chosen passes it over
                if any(other.is_file() for other in state_candidates(host)
                       if other.name != POINTER):
                    continue
                raise ValueError(f"NMS Save Vault's settings file is missing: it was expected "
                                 f"at {settings}. Open NMS Save Vault once to set it again")
            if not settings.is_file():
                vault = pointer.get("vault")
                if isinstance(vault, str) and chosen_vault(host) not in (None, Path(vault)):
                    continue        # a newer choice beat this stale pointer (_chosen)
                raise ValueError(f"NMS Save Vault's settings ({_where(settings)}) cannot be "
                                 "found: connect the drive they are on, or choose the vault "
                                 "folder in NMS Save Vault again")
            in_use = isinstance(pointer.get("vault"), str) and (
                _named_vault(settings) == Path(pointer["vault"]))
            (files if in_use else stale).append(settings)
    out, seen = [], set()
    for path in files + stale:
        if _key(path) in seen or not path.is_file():
            continue
        seen.add(_key(path))
        try:
            out.append(AppState.from_dict(strict(path)))
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"NMS Save Vault's settings ({_where(path)}) cannot be read") from exc
    return out


def _read_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _named_vault(path: Path, must_exist: bool = True) -> Path | None:
    """The vault ``path`` names: one that is there, or (``must_exist`` False) one on a drive
    that is not connected now. A folder gone from a drive that is there is skipped."""
    chosen = _read_json(path).get("vault")
    if not isinstance(chosen, str) or not chosen.strip():
        return None
    if Path(chosen).is_dir() or (not must_exist and unplugged(Path(chosen))):
        return Path(chosen)
    return None


_notices: list[str] = []


def take_notices() -> list[str]:
    """Plain messages about what load() had to do (a damaged state.json put aside); each is
    returned once, for the front end to show."""
    out, _notices[:] = list(_notices), []
    return out


def load(path: str | Path | None = None) -> AppState | None:
    """Load state, or ``None`` if the file does not exist yet (first run) or could not be read:
    a damaged state.json is moved aside (``state.json.corrupt-<time>``, never deleted), said in
    :func:`take_notices`, and the app starts as on a first run."""
    p = Path(path) if path else default_state_path()
    if not p.is_file():
        return None
    try:
        raw = p.read_bytes()
    except OSError as exc:
        from .catalog import OperationError

        raise OperationError(f"The settings file ({p.name}) cannot be read "
                             f"({exc.strerror or type(exc).__name__}); it was not changed.") from exc
    try:
        # utf-8-sig: a state.json saved by an editor that adds a BOM still loads.
        return AppState.from_dict(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, KeyError, TypeError, AttributeError) as exc:    # incl. bad UTF-8
        aside = p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}")
        n = 2
        while aside.exists():
            aside = p.with_name(f"{p.name}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}-{n}")
            n += 1
        log.warning("state.json could not be read (%s: %s); kept as %s", type(exc).__name__, exc,
                    aside.name)
        try:
            os.replace(p, aside)
        except OSError as move_error:
            log.warning("could not put the damaged state.json aside: %s", move_error)
            _blocked.add(_key(p))       # the defaults must never be saved over it
            _notices.append("Your settings file (state.json) could not be read, and it could not "
                            "be moved aside either, so the app started with its defaults and "
                            "will not save any settings this session. The file was not changed.")
            return None
        _notices.append(f"Your settings file (state.json) could not be read. It was kept as "
                        f"{aside.name} next to it, and the app started with its defaults and "
                        "the save folders it found.")
        return None


_blocked: set[str] = set()      # state files that must not be written this session


def _key(p: Path) -> str:
    return os.path.normcase(os.path.abspath(p))


def save(state: AppState, path: str | Path | None = None) -> Path:
    """Write state atomically: temp file, fsync, replace, creating the folder if needed."""
    from . import safety

    p = Path(path) if path else default_state_path()
    if _key(p) in _blocked:
        log.warning("not saving %s: the damaged file could not be put aside", p.name)
        return p
    safety.atomic_write_bytes(p, json.dumps(state.to_dict(), indent=2).encode("utf-8"),
                              temp_prefix=p.name + ".tmp_")
    if path is None and not development_run():
        # Also with no vault chosen (the default one): the pointer is how an app sharing the
        # vault finds this state.json - a kit keeps it where no other app looks - to make it
        # follow a move of the default vault (REVIEW_CORE CORE-03).
        _point_to(state.vault or None, p)
    return p


def _checkout(folder: Path) -> Path | None:
    """The project checkout ``folder`` is in (a git working tree with a ``pyproject.toml``),
    or None. Any other git tree above it (a git-tracked user profile) is not one: the app
    installed there names its vault as usual (core review C11)."""
    for parent in (folder, *folder.parents):
        if (parent / ".git").exists() and (parent / "pyproject.toml").is_file():
            return parent
    return None


def development_run() -> bool:
    """Whether this program runs from a development checkout: from its source, or from a kit
    built into it (``dist``) that the next build deletes. Such a run leaves the user's
    :data:`POINTER` as it is: only the app the user installed may name the vault for the other
    apps sharing it (GGF 2026-11-27: a run of a built kit pointed another app at a
    ``state.json`` the next build deleted)."""
    portable_root = os.environ.get("NMSVAULT_PORTABLE_ROOT")
    program = Path(portable_root) if portable_root else Path(__file__).parent
    try:
        return _checkout(program.resolve()) is not None
    except OSError:
        return False


#: The per-user file that names the vault NMS Save Vault uses, wherever its own state.json
#: is (a portable kit keeps that next to the program, where no other app can look).
POINTER = "shared-vault.json"


def pointer_path(host: platform.Host | None = None) -> Path:
    return platform.user_config_dir(host) / POINTER


def _point_to(vault: str | None, settings: Path, host: platform.Host | None = None) -> None:
    """Name the vault in :data:`POINTER` for other apps sharing it, with the ``state.json`` that
    chose it: a reader checks that file still names that vault. ``vault`` None: the default
    vault (a reader then goes on to the other files). Never fails the save."""
    from . import safety

    target = pointer_path(host)
    body = {"vault": vault, "state": str(settings)}
    try:
        safety.atomic_write_bytes(target, json.dumps(body).encode("utf-8"),
                                  temp_prefix=POINTER + ".tmp_")
    except OSError as exc:
        log.warning("the shared vault pointer was not written: %s", exc)
