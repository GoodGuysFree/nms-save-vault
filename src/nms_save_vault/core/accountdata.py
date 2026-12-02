"""An account's account data (``accountdata.hg``): settings and the rewards unlocked for the
whole account. Only read here.

The game writes it as plain JSON text ending in one NUL, not in LZ4 chunks as a save (a real
Steam account file, 2026-11-10: its meta, ``mf_accountdata.hg`` with storage ordinal 1, gives
one size for the data and the file). A chunked one is read too. An Xbox (Game Pass) account
keeps it as the ``AccountData`` record of its ``containers.index``: one bare LZ4 block (the
JSON and its NUL) whose 360-byte meta gives the decompressed size at 0x10 (a real account,
2026-12-02).
"""
from __future__ import annotations

import struct
from pathlib import Path

from . import formats, lz4_block, msstore, savejson

#: Where an Xbox account meta keeps the decompressed size of its data.
XBOX_SIZE_AT = msstore.MS_OFF_SIZE


def decode(data: bytes) -> dict:
    """The JSON root (obfuscated keys) of account data. Raises ``SaveDecodeError``."""
    if data.lstrip()[:1] == b"{":
        root = savejson.parse_text(data.split(b"\x00", 1)[0])
    else:
        root = savejson.decode_save(data).root
    if not isinstance(root, dict):
        raise savejson.SaveDecodeError("corrupt", "account data is not a JSON object")
    return root


def xbox_files(folder: str | Path) -> tuple[bytes, bytes] | None:
    """The data and meta of the Xbox account folder's ``AccountData`` record; None when it has
    none. Raises ``OSError`` or ``ValueError`` when the index cannot be read."""
    _info, records = msstore.parse_containers_index(Path(folder))
    rec = next((c for c in records if c.identifier == "AccountData"), None)
    if rec is None or rec.data_file is None or rec.meta_file is None \
            or not rec.data_file.is_file() or not rec.meta_file.is_file():
        return None
    return rec.data_file.read_bytes(), rec.meta_file.read_bytes()


def xbox_text(data: bytes, meta_bytes: bytes) -> bytes:
    """The JSON text and its NUL of Xbox account data: plain, or the one bare LZ4 block of the
    size its meta gives. Raises ``ValueError``."""
    if data.lstrip()[:1] == b"{":
        return data
    if len(meta_bytes) < XBOX_SIZE_AT + 4:
        raise ValueError("the Xbox account meta is too short")
    size = struct.unpack_from("<I", meta_bytes, XBOX_SIZE_AT)[0]
    raw = lz4_block.decompress_block(data, size, exact=True)
    if len(raw) != size:
        raise ValueError("the Xbox account data is not the size its meta gives")
    return raw


def decode_xbox(data: bytes, meta_bytes: bytes) -> dict:
    """The JSON root of Xbox account data. Raises ``SaveDecodeError`` or ``ValueError``."""
    return decode(xbox_text(data, meta_bytes))


def read(folder: str | Path, platform: str = "steam") -> dict | None:
    """The account data of the save folder ``folder``; None when there is none to read (no
    file or record, unreadable data)."""
    if platform == "xbox":
        try:
            found = xbox_files(folder)
            return None if found is None else decode_xbox(*found)
        except (OSError, savejson.SaveDecodeError, ValueError, struct.error):
            return None
    if platform != "steam":
        return None
    try:
        return decode((Path(folder) / formats.ACCOUNT_DATA_NAME).read_bytes())
    except (OSError, savejson.SaveDecodeError, ValueError):
        return None
