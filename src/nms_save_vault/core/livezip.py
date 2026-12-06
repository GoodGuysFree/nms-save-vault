"""One zip of live save folders, outside the vault: the user's own copy of their saves before an
app sharing the vault changes anything (NMS Savecraft's first start, GGF 2026-12-05).

Read only: the live folders and the vault are never written. The zip holds one top-level folder
per save folder (``Steam - <folder>``, ``GOG - DefaultUser``, ``Xbox - <folder>``) with every file
of it, Xbox's ``containers.index`` and blobs included. It is written under a temporary name
beside the destination and renamed only once every file in it reads back as it was read, so a
failed run leaves no half zip. Refusals and I/O failures raise :class:`LiveZipError`.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import time
import zipfile
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import discover, formats, savedir


#: The zip's folder for the asset storage's files (a save folder's is "<platform> - <folder>").
STORAGE_TOP = "Storage"


class LiveZipError(Exception):
    """The zip was not made. ``refused``: it may not go there, or a folder is not one to zip
    (nothing was written); else reading or writing failed (any partial zip was removed)."""

    def __init__(self, text: str, *, refused: bool) -> None:
        super().__init__(text)
        self.refused = refused


@dataclass(frozen=True)
class LiveZip:
    """What :func:`zip_live_folders` wrote: the zip, its top-level folders (one per save
    folder, then ``Storage`` when the asset storage went in), how many files and how many bytes
    (before compression)."""
    path: Path
    folders: tuple[str, ...]
    files: int
    bytes: int


def zip_live_folders(folders: Iterable[str | Path], dest_zip: str | Path, *,
                     vault_root: str | Path, live_roots: Iterable[str | Path] = (),
                     progress: Callable[[int, int], None] | None = None,
                     replace: bool = False,
                     storage: Sequence[tuple[str, bytes, int]] = ()) -> LiveZip:
    """Zip every file of each of ``folders`` (a folder named twice once) into ``dest_zip``.
    Refused: a destination inside the vault (``vault_root``) or inside a live save folder
    (``folders``, ``live_roots`` and their Xbox sync twins), a destination that is a folder, an
    existing file unless ``replace``, a save folder that is not a folder. ``progress(done,
    total)`` is called after each file. ``storage``: the asset storage's files, already read
    (name, bytes, mtime_ns), go under ``Storage/``."""
    dest = Path(dest_zip)
    sources = _unique(Path(f) for f in folders)
    if not sources:
        raise LiveZipError("No save folder was given to zip.", refused=True)
    live = discover.live_folders([*sources, *(Path(r) for r in live_roots)])
    if _inside(dest, Path(vault_root)) or discover.is_inside(dest, live):
        raise LiveZipError("Choose a place outside the vault and outside the game's save "
                           "folders for the zip.", refused=True)
    if dest.is_dir():
        raise LiveZipError(f"{dest.name} is a folder: choose a file name for the zip.",
                           refused=True)
    if dest.exists() and not replace:
        raise LiveZipError(f"{dest.name} exists already: choose another name, or replace it.",
                           refused=True)
    for folder in sources:
        if not folder.is_dir():
            raise LiveZipError(f"{folder.name} is not a save folder that can be read.",
                               refused=True)
    names = _top_names(sources)
    try:
        listed = [(folder, name, sorted(p for p in folder.rglob("*") if p.is_file()))
                  for folder, name in zip(sources, names)]
    except OSError as exc:
        raise LiveZipError(f"A save folder could not be read ({exc.strerror or exc}).",
                           refused=False) from exc
    total = sum(len(files) for _f, _n, files in listed) + len(storage)
    dest.parent.mkdir(parents=True, exist_ok=True)
    temp = dest.with_name(f"{dest.name}.{secrets.token_hex(4)}.part")
    written: list[tuple[str, bytes]] = []
    size = 0
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as out:
            for folder, name, files in listed:
                for path in files:
                    data = path.read_bytes()
                    arcname = f"{name}/{path.relative_to(folder).as_posix()}"
                    info = zipfile.ZipInfo(arcname, _zip_time(path))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    out.writestr(info, data)
                    written.append((arcname, hashlib.sha256(data).digest()))
                    size += len(data)
                    if progress is not None:
                        progress(len(written), total)
            for item, data, mtime_ns in storage:
                arcname = f"{STORAGE_TOP}/{item}"
                info = zipfile.ZipInfo(arcname, _time_of(mtime_ns / 1e9))
                info.compress_type = zipfile.ZIP_DEFLATED
                out.writestr(info, data)
                written.append((arcname, hashlib.sha256(data).digest()))
                size += len(data)
                if progress is not None:
                    progress(len(written), total)
        with zipfile.ZipFile(temp) as check:            # every file reads back as it was read
            for arcname, digest in written:
                if hashlib.sha256(check.read(arcname)).digest() != digest:
                    raise LiveZipError(f"{arcname} did not read back whole from the zip.",
                                       refused=False)
        if dest.exists() and not replace:
            raise LiveZipError(f"{dest.name} appeared meanwhile: nothing was replaced.",
                               refused=True)
        os.replace(temp, dest)
    except LiveZipError:
        _remove(temp)
        raise
    except (OSError, zipfile.BadZipFile) as exc:
        _remove(temp)
        raise LiveZipError(f"The zip could not be written ({getattr(exc, 'strerror', None) or exc}).",
                           refused=False) from exc
    except BaseException:
        _remove(temp)
        raise
    tops = (*names, STORAGE_TOP) if storage else tuple(names)
    return LiveZip(dest, tops, len(written), size)


def _unique(paths: Iterable[Path]) -> list[Path]:
    out, seen = [], set()
    for path in paths:
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            out.append(path)
    return out


def _top_names(folders: list[Path]) -> list[str]:
    """A readable folder name in the zip for each save folder, unique."""
    out: list[str] = []
    for folder in folders:
        if folder.name == formats.GOG_ACCOUNT_DIR:
            kind = "GOG"
        else:
            kind = "Xbox" if savedir.platform_of(folder) == "xbox" else "Steam"
        name, n = f"{kind} - {folder.name}", 2
        while name in out:
            name, n = f"{kind} - {folder.name} ({n})", n + 1
        out.append(name)
    return out


def _zip_time(path: Path) -> tuple[int, int, int, int, int, int]:
    """The file's time as a zip keeps it (from 1980 on)."""
    return _time_of(path.stat().st_mtime)


def _time_of(seconds: float) -> tuple[int, int, int, int, int, int]:
    return time.localtime(max(seconds, 315532800 + 86400))[:6]


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return False
    return True


def _remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass
