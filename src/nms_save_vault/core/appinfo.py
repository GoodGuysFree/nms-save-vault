"""Which application is writing to the vault.

Every record the vault keeps - a store entry's manifest, a live-operation journal line, the
organizer's header and lineage, the index cache - carries an ``app`` stamp, ``"<name>
<version>"``. NMS Save Vault and NMS Savecraft share one vault, so the stamp is how a version
made because of the editor is told apart from one made by the app, and how the last version
before an editor change is found.

The stamp comes from here and nowhere else. A front-end that is not NMS Save Vault calls
:func:`set_app` once at startup; everything written after that names it, also by a store or a
live-operation context opened earlier (they read the stamp when they write). Without that
call the core is NMS Save Vault's.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

from .. import __version__ as CORE_VERSION

VAULT = "nms-save-vault"
UNKNOWN = "unknown"
#: Records NMS Save Vault made before they named their app's version (old backups folded into
#: the store, op-log lines): its own, version not known.
LEGACY = f"{VAULT} legacy"

_NAME = re.compile(r"[a-z][a-z0-9-]{1,40}")
_VERSION = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,40}")


@dataclass(frozen=True)
class AppIdentity:
    name: str
    version: str

    def __str__(self) -> str:
        return f"{self.name} {self.version}"


_lock = threading.Lock()
_current = AppIdentity(VAULT, CORE_VERSION)


def set_app(name: str, version: str) -> AppIdentity:
    """Name the application for everything stamped from now on; returns the previous one.

    ``name`` is a lowercase product id (``nms-savecraft``), ``version`` its release; a space in
    either would make the stamp ambiguous, so both are checked."""
    if not _NAME.fullmatch(name):
        raise ValueError(f"app name {name!r} must be a lowercase id like 'nms-savecraft'")
    if not _VERSION.fullmatch(version):
        raise ValueError(f"app version {version!r} must be a release like '0.1.0'")
    global _current
    with _lock:
        previous, _current = _current, AppIdentity(name, version)
    return previous


def current() -> AppIdentity:
    with _lock:
        return _current


def stamp() -> str:
    """The ``app`` value to record now: ``"<name> <version>"``."""
    return str(current())


def is_stamp(recorded: object) -> bool:
    """``recorded`` is a full stamp, ``"<name> <version>"``, as :func:`stamp` makes them."""
    if not isinstance(recorded, str):
        return False
    name, sep, version = recorded.partition(" ")
    return bool(sep) and bool(_NAME.fullmatch(name)) and bool(_VERSION.fullmatch(version))


def checked(recorded: str) -> str:
    """``recorded`` when it is a full stamp; ``ValueError`` otherwise.

    Whatever is handed a stamp to write later (a version store, a live-operation context)
    checks it: a bare version would read back as NMS Save Vault's (:func:`app_of`), so a record
    another app made would be credited to the wrong one."""
    if not is_stamp(recorded):
        raise ValueError(f"app stamp {recorded!r} must be '<name> <version>', like {stamp()!r}")
    return recorded


#: How an application is named to the owner, by its id.
APP_NAMES = {VAULT: "NMS Save Vault", "nms-savecraft": "NMS Savecraft"}


def change_by(app: str) -> str:
    """What a write is called to the owner, by the id of the app that made it: NMS Save
    Vault's own are moves; another app's is its change, never "a move" (GGF's G62 test,
    2026-11-28: a Savecraft edit is written as a place)."""
    if app in (VAULT, UNKNOWN):
        return "the move"
    return f"{APP_NAMES.get(app, app)}'s change"


def app_of(recorded: object) -> str:
    """The application a recorded stamp names.

    Records from before the stamp named its app hold NMS Save Vault's bare version (``"0.3.6"``)
    and read as NMS Save Vault; anything unreadable reads as ``unknown`` - never as another
    app."""
    if not isinstance(recorded, str) or not recorded.strip():
        return UNKNOWN
    head, _, tail = recorded.strip().partition(" ")
    if not tail:
        return VAULT if head[:1].isdigit() else UNKNOWN
    return head if _NAME.fullmatch(head) else UNKNOWN
