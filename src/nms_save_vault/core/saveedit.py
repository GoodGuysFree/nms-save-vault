"""A save's data and meta rebuilt after a content edit.

The edited JSON (:mod:`.savepatch`) is compressed again (:func:`lz4_block.compress`) and the
meta gets the new sizes, set the way the game sets them. Its name follows the save's own
(``CommonStateData.SaveName``) when an edit changes that: the game keeps the two equal, and
the load screen shows the meta's. Its summary follows the ``SaveSummary`` of the context
the save plays (``ActiveContext`` "Season": the expedition's, else the main game's) when an
edit changes that, as the game writes the two alike and the load screen shows the meta's
(game-data research; GGF 2026-11-30). Nothing else in the meta changes: play time, playthrough
id (0x15C) and save time (0x164) stay as they were, so the live operation that places the
result decides the save time exactly as it does for any version it places.

The sizes, as real saves show them (Steam, Worlds Part II, 432-byte meta, decrypted):

- 0x38 is the decompressed size, the JSON with its NUL; the game checks it against the data.
- 0x3C is the size of the container on disk.
- 0x54 repeats the decompressed size in every meta the game wrote. Saves another tool edited
  keep an old value there (and some an old 0x3C) and still load; a rebuilt meta has all
  three right.

Xbox (360-byte meta, as stored): 0x10 is the decompressed size.

Only those two meta layouts are rebuilt; a save of a newer game than this core knows, a meta
whose sizes disagree with its own data, or an old container (one bare LZ4 block, HGSAVEV2)
is refused with :class:`EditRefused`. Pure functions: nothing is read or written here.
"""
from __future__ import annotations

import json
import struct
from collections.abc import Iterable
from dataclasses import dataclass

from . import formats, gameversion, lz4_block, meta, msstore, savepatch

#: Steam: the second copy of the decompressed size (see the module text).
OFF_SIZE_DECOMPRESSED_AGAIN = 0x54

#: Where the save holds its name; the meta holds a copy (128 bytes, NUL-terminated UTF-8).
SAVE_NAME_AT = ("CommonStateData", "SaveName")
NAME_FIELD = formats.NAME_FIELD_LENGTH

#: Which context the save plays, and where each context holds its summary; the meta holds a
#: copy of the played one's (128 bytes, NUL-terminated UTF-8).
ACTIVE_AT = ("ActiveContext",)
SUMMARY_AT = {"main": ("BaseContext", "PlayerStateData", "SaveSummary"),
              "expedition": ("ExpeditionContext", "PlayerStateData", "SaveSummary")}
SUMMARY_FIELD = formats.SUMMARY_FIELD_LENGTH

STEAM_META_LEN = formats.META_LEN_WORLDS_II
XBOX_META_LEN = msstore.MS_META_LEN_WORLDS_II


class EditRefused(ValueError):
    """A save this core will not rebuild, or a rebuild that did not check out."""


@dataclass(frozen=True)
class Rebuilt:
    data: bytes                 # the new container
    meta: bytes                 # Steam: the decrypted meta; Xbox: the meta as stored
    size_decompressed: int      # the JSON with its NUL
    size_disk: int              # len(data)


def body_of(data: bytes) -> bytes:
    """The JSON text of a current save container, without its NUL."""
    if data.startswith(lz4_block.HGSAVEV2_HEADER) or not lz4_block.is_chunked(data):
        raise EditRefused("an old save container (load and save it once in the game first)")
    try:
        raw = lz4_block.decompress(data)
    except ValueError as exc:
        raise EditRefused(f"the save data cannot be read ({exc})") from None
    body, sep, tail = raw.partition(b"\x00")
    if not sep or tail:
        raise EditRefused("the save data does not end with exactly one NUL after its JSON")
    return body


def rebuild(platform: str, data: bytes, meta_plain: bytes,
            edits: Iterable[savepatch.Edit] | savepatch.Steps, *,
            guard: str | None = None) -> Rebuilt:
    """``data`` with ``edits`` made (each proven, :func:`savepatch.apply`; :class:`savepatch.Steps`
    one batch after another), compressed again, and ``meta_plain`` with its sizes set. Refused
    with :class:`EditRefused`, or :class:`savepatch.PatchRefused` for an edit that cannot be
    made exactly. ``guard``: the :data:`gameversion.KNOWN` key the save's folder is judged by
    (:func:`gameversion.guard_for`; default ``platform``): a meta format newer than it knows is
    refused; a BaseVersion the app was not tested with is the plan's warning, not a refusal
    (the edit changes only its own places)."""
    steps = savepatch.as_steps(edits)
    edits = [e for batch in steps for e in batch]
    if platform == "steam":
        recorded, base_version, meta_format = _steam_fields(meta_plain)
    elif platform == "xbox":
        recorded, base_version, meta_format = _xbox_fields(meta_plain)
    else:
        raise EditRefused(f"not a platform: {platform!r}")
    if gameversion.status(guard or platform, meta_format, base_version) == "unsupported":
        raise EditRefused(gameversion.GAME_NEWER_TEXT)
    body = body_of(data)
    chunks, _ = lz4_block.walk_chunks(data)
    if sum(c.decompressed_size for c in chunks) != recorded:
        raise EditRefused("the meta's size does not match its own data; not touching it")
    new_body = savepatch.apply_steps(body, steps)
    raw = new_body + b"\x00"
    try:
        new_data = lz4_block.compress(raw)
    except lz4_block.LZ4FormatError as exc:
        raise EditRefused(f"the edited save could not be compressed ({exc})") from None
    # as the game will read it back: compress decoded new_data and found exactly raw, the
    # edited JSON and its one NUL; body_of would decode it again only to split at that NUL
    # (responsiveness, 2026-11-23), so what it checks besides is checked here
    if not lz4_block.is_chunked(new_data) or new_data.startswith(lz4_block.HGSAVEV2_HEADER) \
            or b"\x00" in new_body:
        raise EditRefused("the rebuilt save does not read back as the edited JSON")
    name = summary = None
    # reading a field scans the save: only when an edit may have changed it
    if _may_change(edits, [SAVE_NAME_AT]):
        name = _text_at(new_body, SAVE_NAME_AT)
        name = None if name == _text_at(body, SAVE_NAME_AT) else name
    if _may_change(edits, [ACTIVE_AT, *SUMMARY_AT.values()]):
        summary = _played_summary(new_body)
        summary = None if summary == _played_summary(body) else summary
    if platform == "steam":
        new_meta = _steam_sizes(meta_plain, len(raw), len(new_data), name, summary)
    else:
        new_meta = _xbox_size(meta_plain, len(raw), name, summary)
    return Rebuilt(new_data, new_meta, len(raw), len(new_data))


def _may_change(edits: list[savepatch.Edit], fields: list[tuple[str, ...]]) -> bool:
    """An edit at one of ``fields`` or at a field holding it (a proven edit changes nothing
    else)."""
    for edit in edits:
        where = tuple(edit.where)
        if isinstance(edit, savepatch.AddMember):
            where += (edit.name,)
        if any(field[:len(where)] == where for field in fields):
            return True
    return False


def _text_at(body: bytes, where: tuple[str, ...]) -> str:
    """The text at ``where`` in the save, '' when there is none."""
    try:
        raw = savepatch.value_bytes(body, where)
    except savepatch.PatchRefused:
        return ""
    value = json.loads(raw.decode("utf-8", errors="surrogateescape"), strict=False)
    return value if isinstance(value, str) else ""


def _played_summary(body: bytes) -> str:
    """The summary of the context the save plays, '' when it has none."""
    played = "expedition" if _text_at(body, ACTIVE_AT) == "Season" else "main"
    return _text_at(body, SUMMARY_AT[played])


def _text_field(text: str, what: str) -> bytes:
    """``text`` as the meta's 128-byte name or summary field holds it: UTF-8, NUL-padded, at
    least one NUL."""
    try:
        encoded = text.encode("utf-8")
    except UnicodeEncodeError:
        raise EditRefused(f"the new {what} is not text the meta can hold") from None
    if b"\x00" in encoded or len(encoded) >= NAME_FIELD:
        raise EditRefused(f"a {what} must be under {NAME_FIELD} bytes, without NUL")
    return encoded.ljust(NAME_FIELD, b"\x00")


# --- Steam ---------------------------------------------------------------------------------


def _steam_fields(plain: bytes) -> tuple[int, int, int]:
    if len(plain) != STEAM_META_LEN:
        raise EditRefused(f"a Steam meta of {len(plain)} bytes (this core rebuilds "
                          f"{STEAM_META_LEN}-byte ones)")
    info = meta.parse(plain, 0)
    if info.header != formats.META_HEADER:
        raise EditRefused("the Steam meta is not decrypted")
    return info.size_decompressed, info.base_version, info.meta_format


def _steam_sizes(plain: bytes, size_decompressed: int, size_disk: int,
                 name: str | None = None, summary: str | None = None) -> bytes:
    """The meta with its sizes set, its name when ``name`` is not None and its summary when
    ``summary`` is not None."""
    out = bytearray(plain)
    struct.pack_into("<I", out, formats.OFF_SIZE_DECOMPRESSED, size_decompressed)
    struct.pack_into("<I", out, formats.OFF_SIZE_DISK, size_disk)
    struct.pack_into("<I", out, OFF_SIZE_DECOMPRESSED_AGAIN, size_decompressed)
    allowed = {formats.OFF_SIZE_DECOMPRESSED, formats.OFF_SIZE_DISK, OFF_SIZE_DECOMPRESSED_AGAIN}
    if name is not None:
        out[formats.OFF_SAVE_NAME:formats.OFF_SAVE_NAME + NAME_FIELD] = _text_field(
            name, "save name")
        allowed |= set(range(formats.OFF_SAVE_NAME, formats.OFF_SAVE_NAME + NAME_FIELD, 4))
    if summary is not None:
        out[formats.OFF_SAVE_SUMMARY:formats.OFF_SAVE_SUMMARY + SUMMARY_FIELD] = _text_field(
            summary, "save summary")
        allowed |= set(range(formats.OFF_SAVE_SUMMARY,
                             formats.OFF_SAVE_SUMMARY + SUMMARY_FIELD, 4))
    new = bytes(out)
    changed = {i - i % 4 for i in range(len(plain)) if plain[i] != new[i]}
    before, after = meta.parse(plain, 0), meta.parse(new, 0)
    if not changed <= allowed or (after.size_decompressed, after.size_disk) != (
            size_decompressed, size_disk) or after.save_name != (
            before.save_name if name is None else name) or after.save_summary != (
            before.save_summary if summary is None else summary) or (
            after.slot_identifier, after.timestamp, after.total_play_time) != (
            before.slot_identifier, before.timestamp, before.total_play_time):
        raise EditRefused("the rebuilt Steam meta does not read back as expected")
    return new


# --- Xbox ----------------------------------------------------------------------------------


def _xbox_fields(stored: bytes) -> tuple[int, int, int]:
    if len(stored) != XBOX_META_LEN:
        raise EditRefused(f"an Xbox meta of {len(stored)} bytes (this core rebuilds "
                          f"{XBOX_META_LEN}-byte ones)")
    fields = msstore.parse_ms_meta(stored)
    return fields["size_field"], fields["base_version"], fields["meta_format"]


def _xbox_size(stored: bytes, size_decompressed: int, name: str | None = None,
               summary: str | None = None) -> bytes:
    """The meta with its size set, its name when ``name`` is not None and its summary when
    ``summary`` is not None."""
    out = bytearray(stored)
    struct.pack_into("<I", out, msstore.MS_OFF_SIZE, size_decompressed)
    if name is not None:
        out[msstore.MS_OFF_NAME:msstore.MS_OFF_NAME + NAME_FIELD] = _text_field(
            name, "save name")
    if summary is not None:
        out[msstore.MS_OFF_SUMMARY:msstore.MS_OFF_SUMMARY + SUMMARY_FIELD] = _text_field(
            summary, "save summary")
    new = bytes(out)
    before, after = msstore.parse_ms_meta(stored), msstore.parse_ms_meta(new)
    if name is not None:
        before["name"] = name
    if summary is not None:
        before["summary"] = summary
    if after["size_field"] != size_decompressed or {
            k: v for k, v in after.items() if k != "size_field"} != {
            k: v for k, v in before.items() if k != "size_field"}:
        raise EditRefused("the rebuilt Xbox meta does not read back as expected")
    return new
