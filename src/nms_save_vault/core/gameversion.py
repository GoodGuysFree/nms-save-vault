"""The game versions this app is tested with, and what a write does outside them (D5 guard).

Every write changes only a small part of a save and copies the rest as it is: a move or a
restore copies the save data byte for byte, an edit changes only its own places in the text.
So the owner's rule (2026-12-04): a save from a game version the app was not tested with -
older than 7.00 (:data:`OLDEST`) or newer than the newest it knows (:data:`KNOWN`) - is written
with a warning, not refused. Two things stay refused:

- a meta format newer than the app knows (``GAME_NEWER``): the layout the app rewrites (the
  save time, the sizes) is not known;
- a save going into a game that may be too old to load it (``GAME_TOO_OLD``): one game's save
  into another game (Steam into GOG's folder, Steam into Xbox) when it is newer than the
  version the app knows that game has.

The Organizer marks a save newer than the app knows. Maintenance after a game update: run
``nmsvault-cli selftest`` and ``tools/check_upstream.py``, regenerate the pins
(``tools/gen_lookups.py``), then raise the numbers below (DESIGN.md, "Maintenance after a game
update").
"""
from __future__ import annotations

from dataclasses import dataclass

from . import formats, meta, msstore

GAME_NEWER = "GAME_NEWER"
GAME_NEWER_TEXT = ("This save was written by a newer game version than this app knows. "
                   "Update the app before moving it.")

#: 7.00's BaseVersion (6.45.1 wrote 4221): an older save is outside the tested versions.
OLDEST = 4222

#: What :func:`status` says of a version.
STATUSES = ("known", "older", "newer", "unsupported")


@dataclass(frozen=True)
class KnownFormat:
    meta_format: int         # the newest meta format (the u32 at 0x04) the app is tested with
    base_version: int        # the newest BaseVersion the app is tested with
    containers: tuple[str, ...]


#: The guard of GOG's folder (formats.GOG_ACCOUNT_DIR). GOG writes the Steam format, so its saves
#: are platform "steam" everywhere else; only the version its game knows can lag Steam's.
GOG = "gog"

#: The name a refusal gives each guard's game.
GAME_NAMES = {"steam": "Steam", GOG: "GOG", "xbox": "Xbox"}

#: Raise these (and only these) after the maintenance steps pass for a new game version.
KNOWN = {
    # 4236: Steam 7.16, build 27085133 (NMS.exe 187408, 2026-12-02)
    "steam": KnownFormat(formats.META_FORMAT_4, 4236, ("saveN.hg chunked LZ4 (HGSAVEV1)",)),
    # 4236: the Xbox app's 7.16.0.0 (2026-12-03), by the owner's Xbox saves from it, which
    # decode
    "xbox": KnownFormat(formats.META_FORMAT_4, 4236, ("containers.index blob (GameSaveBlob)",)),
    # 4236: GOG 7.16, build 60265751958738515 (NMS.exe 187408, 2026-12-02), the Steam 7.16
    # build's files (INSTALLED.json gog_same_release)
    GOG: KnownFormat(formats.META_FORMAT_4, 4236, ("saveN.hg chunked LZ4 (HGSAVEV1)",)),
}
#: A container kind not listed here stays refused (never decoded): lz4_block.UnsupportedContainer.
REFUSED_CONTAINERS = ("HGSAVEV2",)


def guard_for(platform: str, account_key: str = "") -> str:
    """The :data:`KNOWN` key a live folder is judged by: :data:`GOG` for GOG's own folder,
    else its platform."""
    return GOG if platform == "steam" and account_key == formats.GOG_ACCOUNT_DIR else platform


def status(platform: str, meta_format: int, base_version: int) -> str:
    """One of :data:`STATUSES` for a save with these meta fields, judged by ``platform``'s
    game (a :data:`KNOWN` key; :func:`guard_for` gives a live folder's): ``known`` (tested),
    ``older`` (before 7.00) and ``newer`` (newer than the newest known) are written with a
    warning; ``unsupported`` (a newer meta format) is refused. An unknown key: ``known``."""
    known = KNOWN.get(platform)
    if known is None:
        return "known"
    if meta_format > known.meta_format:
        return "unsupported"
    if base_version > known.base_version:
        return "newer"
    if base_version < OLDEST:
        return "older"
    return "known"


def newer(platform: str, meta_format: int, base_version: int) -> bool:
    """Is a save with these meta fields newer than the app's tested format (its meta format or
    its BaseVersion)? ``platform`` is a :data:`KNOWN` key."""
    return status(platform, meta_format, base_version) in ("newer", "unsupported")


def too_new_for(platform: str, base_version: int) -> bool:
    """Is a save of ``base_version`` newer than the version the app knows ``platform``'s game
    (a :data:`KNOWN` key) has? Asked of a save going into another game than the one that
    wrote it: that game may be too old to load it."""
    known = KNOWN.get(platform)
    return known is not None and base_version > known.base_version


def fields_plain(platform: str, plain: bytes) -> tuple[int, int] | None:
    """(meta format, BaseVersion) of a meta plaintext read as ``platform``'s (Steam: the
    decrypted meta; Xbox: the blob's meta); None when it is not one."""
    try:
        if platform in ("steam", GOG):
            info = meta.parse(plain, 0)
            return info.meta_format, info.base_version
        if len(plain) < msstore.MS_META_LEN_WAYPOINT:
            return None                       # not a meta blob: nothing to judge
        fields = msstore.parse_ms_meta(plain)
        return fields.get("meta_format", 0), fields.get("base_version", 0)
    except (ValueError, KeyError, OSError):
        return None


def status_plain(platform: str, plain: bytes, *, guard: str | None = None) -> str | None:
    """:func:`status` of a meta plaintext read as ``platform``'s and judged by ``guard`` (a
    :data:`KNOWN` key; default ``platform``); None when it is not a meta."""
    fields = fields_plain(platform, plain)
    return None if fields is None else status(guard or platform, *fields)


def newer_plain(platform: str, plain: bytes, *, guard: str | None = None) -> bool:
    """:func:`newer` of a meta plaintext; False when it is not a meta."""
    return status_plain(platform, plain, guard=guard) in ("newer", "unsupported")


def unsupported_plain(platform: str, plain: bytes) -> bool:
    """A meta plaintext of a meta format newer than the app knows."""
    return status_plain(platform, plain) == "unsupported"
