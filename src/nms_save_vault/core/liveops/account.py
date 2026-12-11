"""Unlocks written to a Steam account's account data (build item 14 B; GGF chose option A,
2026-11-10: the shared op journal, its own kind).

An app adds reward ids to the account's ``Unlocked*`` lists (the game then offers them to
every save of the account). The write is made as a save's is: the game known closed, one
live write at a time, a whole-folder safety snapshot first (it holds the account files),
journaled before anything is written (``account_edit``), the data file and then its meta
each replaced whole, and both checked. The data is plain JSON text ending in one NUL, as the
game writes it; the meta (storage ordinal 1) gets the new size and the time.

A write that stops part-way is found at the next start: both files as written finish it, both
as they were end it, anything else is put back from the snapshot (or left, if the user says
so). Its journal record names no slot: an older core (0.3.9) reads every write target as a
slot's, finds none here, and only offers to leave it.

An Xbox (Game Pass) account keeps its account data as the ``AccountData`` record of its
``containers.index``: one bare LZ4 block and a 360-byte meta whose size (0x10) is the only
field written; the rest is kept as it is (GGF 2026-12-02, NMS Savecraft's request). It is
written as an Xbox save is: new blobs, one new index, the game's second copy (xgs)
mirrored, refused while Xbox may be syncing; journaled with its plan, so a cut-off write is
finished (the index written: the mirror completed) or ended (the new blobs taken out), and a
failure is put back exactly.
"""
from __future__ import annotations

import hashlib
import json
import re
import struct
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .. import accountdata, formats, lz4_block, meta, msstore, safety, savejson, savepatch
from ..organizer.model import LiveRef, new_op_id, source_to_json
from ..organizer.scanner import instance_of
from ..organizer.store import StoreBusy as OrganizerBusy
from ..organizer.store import StoreReadOnly
from ..store import CaptureScope, StoreError
from . import opjournal
from .context import OpContext
from .errors import TargetError
from .execute import _game_problem, append_quietly, refused
from .faults import at
from .model import OpOutcome, Warning
from . import planner
from .planner import game_warning, recovery_pending, vault_problem, warning
from .slots import read_account as _account_now
from .targets import account_label, resolve_account

KIND = "account_edit"
#: A restore's account files written whole (the roll-back the owner asked for, or the backup's
#: given to a folder with none): journaled as an account write is, found and settled alike.
RESTORE_KIND = "account_restore"
#: Every kind of account-data op recovery settles.
KINDS = (KIND, RESTORE_KIND)
DATA, META = formats.ACCOUNT_DATA_NAME, formats.ACCOUNT_META_NAME
#: The account's lists an app may add to (UserSettingsData).
UNLOCK_LISTS = ("UnlockedSeasonRewards", "UnlockedTwitchRewards", "UnlockedPlatformRewards",
                "UnlockedSpecials", "UnlockedTitles")
#: A reward id as the game keeps one: letters, digits and _ - . after an optional ``^``.
_ID = re.compile(r"\^?[A-Za-z0-9_.\-]{1,63}")
_SIZE_AGAIN = 0x54                      # the size the game repeats (saveedit)


@dataclass(frozen=True)
class AccountPlan:
    """The plan to add ``adds`` ((list, id) pairs) to an account's data, or, undoing the
    unlock ``undo_of``, to take ``removes`` out. ``blocked`` says why it cannot be written;
    ``pre`` is the SHA-256 of each file it was planned from."""

    account: LiveRef
    label: str
    what: str
    adds: tuple[tuple[str, str], ...]
    pre: tuple[str, str]
    blocked: tuple[Warning, ...]
    removes: tuple[tuple[str, str], ...] = ()
    undo_of: str | None = None


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _temp(op_id: str) -> str:
    """The temporary files of an op's account writes are named after it: a write cut off by a
    kill leaves one, which recovery takes away (:func:`stopped`)."""
    return f".tmp_{op_id}_"


def sweep_temp(folder: Path, op_id: str) -> None:
    for leftover in folder.glob(_temp(op_id) + "*.part"):
        try:
            leftover.unlink()
        except OSError:
            pass


def _shas_now(folder: Path) -> tuple[str, str]:
    """Each account file's sha as it is now; "" for one that is not there (or not read)."""
    out = []
    for name in (DATA, META):
        try:
            out.append(_sha((folder / name).read_bytes()))
        except OSError:
            out.append("")
    return out[0], out[1]


def _read(folder: Path) -> tuple[bytes, bytes] | None:
    try:
        return (folder / DATA).read_bytes(), (folder / META).read_bytes()
    except OSError:
        return None


def _files(platform: str, folder: Path) -> tuple[bytes, bytes] | None:
    """The account's data and meta (Steam: its two files; Xbox: its AccountData record)."""
    if platform == "xbox":
        try:
            return accountdata.xbox_files(folder)
        except (OSError, ValueError):
            return None
    return _read(folder)


def _settings_of(platform: str, data: bytes, meta_bytes: bytes) -> dict | None:
    """The account's UserSettingsData, when its data is in the form this core writes back;
    None otherwise. Raises ``SaveDecodeError`` or ``ValueError``."""
    if platform == "xbox":
        if len(meta_bytes) != msstore.MS_META_LEN_WORLDS_II or data.lstrip()[:1] == b"{":
            return None                 # only the form the game writes is written back
        return _settings(accountdata.xbox_text(data, meta_bytes))
    return _settings(data) if _meta_ok(meta_bytes) else None


def _xbox_busy(ctx: OpContext, acct) -> Warning | None:
    """Xbox may be syncing the account (its index written just now, not by an app here)."""
    if acct.account.platform != "xbox":
        return None
    try:
        busy = planner._sync_busy(ctx, _account_now(ctx, acct))
    except (OSError, TargetError):
        busy = False
    return warning("XBOX_SYNC_BUSY") if busy else None


def check_unlocks(unlocks: Mapping[str, Sequence[str]]) -> list[tuple[str, str]]:
    """``unlocks`` as (list, id) pairs, each list one of :data:`UNLOCK_LISTS` and each id a
    reward id; raises ``ValueError`` for anything else."""
    out = []
    for name, ids in unlocks.items():
        if name not in UNLOCK_LISTS:
            raise ValueError(f"{name!r} is not a list of the account's unlocks")
        if isinstance(ids, (str, bytes)):
            raise ValueError("the ids come as a list")
        for rid in ids:
            if not isinstance(rid, str) or not _ID.fullmatch(rid):
                raise ValueError(f"{str(rid)[:40]!r} is not a reward id")
            if (name, rid) not in out:
                out.append((name, rid))
    return out


def plan_unlock(ctx: OpContext, account: LiveRef, unlocks: Mapping[str, Sequence[str]], *,
                what: str) -> AccountPlan:
    """The plan to add ``unlocks`` (list name -> ids) to ``account``'s account data; ids it
    holds already are left out. Raises ``ValueError`` for a list or id no app may add and
    ``TargetError`` for an account no write may use."""
    wanted = check_unlocks(unlocks)
    acct = resolve_account(ctx, account)
    label = account_label(ctx, account)
    blocked: list[Warning] = []
    adds: list[tuple[str, str]] = []
    pre = ("", "")
    files = _files(account.platform, acct.folder)
    busy = _xbox_busy(ctx, acct)
    if files is None:
        blocked.append(warning("NO_ACCOUNT_DATA"))
    elif busy is not None:
        blocked.append(busy)
    else:
        data, _meta = files
        pre = (_sha(data), _sha(_meta))
        try:
            settings = _settings_of(account.platform, data, _meta)
        except (savejson.SaveDecodeError, ValueError):
            settings = None
        if settings is None:
            blocked.append(warning("ACCOUNT_DATA_UNREADABLE"))
        else:
            for name, rid in wanted:
                held = settings.get(savepatch._k(name))
                if not isinstance(held, list):
                    blocked.append(warning("ACCOUNT_LIST_MISSING", name=name))
                    break
                if rid not in held:
                    adds.append((name, rid))
            if not blocked and not adds:
                blocked.append(warning("NOTHING_TO_UNLOCK"))
    return AccountPlan(acct.account, label, what, tuple(adds), pre, tuple(blocked[:1]))


def unlock_of(ctx: OpContext, op_id: str) -> opjournal.OpRecord | None:
    """The finished unlock ``op_id`` (an account write that added ids, not an undo); None
    for any other op or one the journal does not hold."""
    rec = opjournal.read_ops(ctx).get(op_id)
    preparing = rec.last("preparing") if rec is not None else None
    if rec is None or rec.kind != KIND or rec.status != "done" or not isinstance(preparing, dict) \
            or preparing.get("undo_of") or not preparing.get("adds"):
        return None
    return rec


def plan_unlock_undo(ctx: OpContext, op_id: str) -> AccountPlan:
    """The plan to undo the unlock ``op_id`` (Savecraft, GGF 2026-11-19): the ids it added
    that the account still holds are taken out; whatever else the account holds, what it had
    before and what came since, stays. Raises ``TargetError`` for an account no write may
    use."""
    rec = unlock_of(ctx, op_id)
    account = opjournal.account_ref(rec) if rec is not None else None
    preparing = rec.last("preparing") if rec is not None else {}
    try:
        added = check_unlocks(_grouped(preparing.get("adds"))) if account is not None else None
    except ValueError:
        added = None
    if account is None or not added:
        blocked = (warning("UNLOCK_UNDO_UNKNOWN"),)
        return AccountPlan(account, "", "", (), ("", ""), blocked, undo_of=op_id)
    if undone(ctx, op_id):              # an id it added that is back since is not its (R34-2)
        return AccountPlan(account, "", "", (), ("", ""), (warning("UNLOCK_UNDONE"),),
                           undo_of=op_id)
    acct = resolve_account(ctx, account)
    label = account_label(ctx, account)
    what = f"undo: {preparing.get('note') or 'an unlock'}"
    files = _files(account.platform, acct.folder)
    if files is None:
        return AccountPlan(acct.account, label, what, (), ("", ""),
                           (warning("NO_ACCOUNT_DATA"),), undo_of=op_id)
    busy = _xbox_busy(ctx, acct)
    if busy is not None:
        return AccountPlan(acct.account, label, what, (), ("", ""), (busy,), undo_of=op_id)
    data, _meta = files
    pre = (_sha(data), _sha(_meta))
    try:
        settings = _settings_of(account.platform, data, _meta)
    except (savejson.SaveDecodeError, ValueError):
        settings = None
    if settings is None:
        return AccountPlan(acct.account, label, what, (), pre,
                           (warning("ACCOUNT_DATA_UNREADABLE"),), undo_of=op_id)
    removes = tuple((name, rid) for name, rid in added
                    if isinstance(settings.get(savepatch._k(name)), list)
                    and rid in settings[savepatch._k(name)])
    blocked = () if removes else (warning("NOTHING_TO_UNDO_UNLOCK"),)
    return AccountPlan(acct.account, label, what, (), pre, blocked, removes=removes,
                       undo_of=op_id)


@dataclass(frozen=True)
class AccountChange:
    """One account write of an app that went through: an unlock (``adds``, (list, id)
    pairs), or the undo of the unlock ``undo_of`` (``removes``)."""

    op_id: str
    at: int                             # UTC unix, when it was done
    app: str                            # its stamp, "<name> <version>"
    platform: str
    account_key: str                    # the folder's name: never shown raw
    note: str                           # what the app called it
    adds: tuple[tuple[str, str], ...] = ()
    removes: tuple[tuple[str, str], ...] = ()
    undo_of: str | None = None


def changes_by(ops: Mapping[str, opjournal.OpRecord], app: str) -> list[AccountChange]:
    """Every account write ``app`` made that went through, oldest first (review R34-3: an
    app whose own record of one was lost tells from these that it went through)."""
    from ..appinfo import app_of
    out = []
    for rec in ops.values():
        preparing = rec.last("preparing") or {}
        done = rec.last("done")
        account = opjournal.account_ref(rec)
        if rec.kind != KIND or rec.status != "done" or done is None or account is None \
                or app_of(preparing.get("app")) != app:
            continue
        adds, removes = _pairs(preparing.get("adds")), _pairs(preparing.get("removes"))
        undo_of = preparing.get("undo_of")
        if adds is None or removes is None or not isinstance(undo_of, (str, type(None))):
            continue                    # a record this core does not read: never guessed
        note = preparing.get("note")
        out.append(AccountChange(rec.op_id, int(opjournal.parse_utc(done["utc"]) or 0),
                                 preparing.get("app") or "", account.platform,
                                 account.account_key, note if isinstance(note, str) else "",
                                 adds, removes, undo_of or None))
    return out


def _pairs(raw: object) -> tuple[tuple[str, str], ...] | None:
    """The journal's (list, id) pairs (none recorded: none); None for any other shape."""
    if raw is None:
        return ()
    if not isinstance(raw, list) or not all(
            isinstance(p, list) and len(p) == 2 and all(isinstance(x, str) for x in p)
            for p in raw):
        return None
    return tuple((p[0], p[1]) for p in raw)


def undone(ctx: OpContext, op_id: str) -> bool:
    """Whether an account write that went through undid the unlock ``op_id``."""
    return any(rec.kind == KIND and rec.status == "done"
               and (rec.last("preparing") or {}).get("undo_of") == op_id
               for rec in opjournal.read_ops(ctx).values())


def _grouped(pairs: object) -> dict[str, list[str]]:
    """The journal's (list, id) pairs as list -> ids; ValueError for any other shape."""
    if not isinstance(pairs, list):
        raise ValueError("no adds")
    out: dict[str, list[str]] = {}
    for pair in pairs:
        if not (isinstance(pair, list) and len(pair) == 2 and all(isinstance(p, str) for p in pair)):
            raise ValueError("not a (list, id) pair")
        out.setdefault(pair[0], []).append(pair[1])
    return out


#: The account metas this core writes: the ones with the time at 0x164 (review R22-5).
_META_LENGTHS = (formats.META_LEN_WAYPOINT, formats.META_LEN_WORLDS_I, formats.META_LEN_WORLDS_II)


def _meta_ok(data: bytes) -> bool:
    """Whether ``data`` is an account meta this core can write back."""
    if len(data) not in _META_LENGTHS:
        return False
    try:
        plain = meta.decrypt(data, formats.ACCOUNT_STORAGE_ORDINAL)
    except (ValueError, IndexError, struct.error):
        return False
    return meta.parse(plain, formats.ACCOUNT_STORAGE_ORDINAL).header == formats.META_HEADER


def _settings(data: bytes) -> dict | None:
    """The account's UserSettingsData, from its plain JSON text; None when it has none."""
    if data.lstrip()[:1] != b"{":
        return None                     # only the plain form the game writes is written back
    root = accountdata.decode(data)
    settings = root.get(savepatch._k("UserSettingsData"))
    return settings if isinstance(settings, dict) else None


def _unlocked(plan: AccountPlan, data: bytes) -> bytes:
    """``data`` (the JSON text and its NUL) with the ids appended to their lists, or taken
    out (an undo), each proven by a re-parse. Raises ``ValueError`` when it does not read back
    as it should."""
    text, nul, tail = data.partition(b"\x00")
    root = accountdata.decode(data)
    settings = root[savepatch._k("UserSettingsData")]
    sizes = {name: len(settings[savepatch._k(name)]) for name, _rid in plan.adds}
    held = {name: list(settings[savepatch._k(name)]) for name, _rid in plan.removes}
    steps = []
    for name, rid in plan.adds:
        steps.append([savepatch.Insert(("UserSettingsData", name), sizes[name],
                                       json.dumps(rid).encode("ascii"))])
        sizes[name] += 1
    for name, rid in plan.removes:      # an undo: each id out where it is now
        index = held[name].index(rid)
        steps.append([savepatch.Remove(("UserSettingsData", name, index))])
        del held[name][index]
    new_text = savepatch.apply_steps(text, savepatch.Steps(steps))
    new_data = new_text + nul + tail
    after = _settings(new_data)
    for name, rid in plan.adds:
        if after is None or rid not in after.get(savepatch._k(name), ()):
            raise ValueError("the account data does not read back with the unlocks")
    for name, rid in plan.removes:
        if after is None or after.get(savepatch._k(name)) != held[name]:
            raise ValueError("the account data does not read back with the unlocks taken out")
    return new_data


def _built(plan: AccountPlan, data: bytes, old_meta: bytes, now: int) -> tuple[bytes, bytes]:
    """The new data and meta (Steam): :func:`_unlocked`, the meta with the new size and
    ``now``. Raises ``ValueError`` when either does not read back as it should."""
    new_data = _unlocked(plan, data)
    plain = meta.decrypt(old_meta, formats.ACCOUNT_STORAGE_ORDINAL)
    if meta.parse(plain, formats.ACCOUNT_STORAGE_ORDINAL).header != formats.META_HEADER \
            or len(plain) < _SIZE_AGAIN + 4:
        raise ValueError("the account meta does not decrypt")
    out = bytearray(plain)
    for off in (formats.OFF_SIZE_DECOMPRESSED, formats.OFF_SIZE_DISK, _SIZE_AGAIN):
        struct.pack_into("<I", out, off, len(new_data))
    new_meta = meta.encrypt(meta.set_timestamp(bytes(out), now), formats.ACCOUNT_STORAGE_ORDINAL)
    info = meta.parse(meta.decrypt(new_meta, formats.ACCOUNT_STORAGE_ORDINAL),
                      formats.ACCOUNT_STORAGE_ORDINAL)
    if not info.valid or (info.size_decompressed, info.size_disk) != (len(new_data),) * 2:
        raise ValueError("the account meta does not read back with the new size")
    return new_data, new_meta


def _built_xbox(plan: AccountPlan, data: bytes, old_meta: bytes) -> tuple[bytes, bytes]:
    """The new data and meta of an Xbox account: :func:`_unlocked` of its text, as one bare
    LZ4 block again, and the meta with the new size (0x10), nothing else. Raises
    ``ValueError`` when either does not read back as it should."""
    new_raw = _unlocked(plan, accountdata.xbox_text(data, old_meta))
    new_data = lz4_block.compress_block(new_raw)
    lz4_block.check_block_ends(new_data, len(new_raw))
    out = bytearray(old_meta)
    struct.pack_into("<I", out, accountdata.XBOX_SIZE_AT, len(new_raw))
    new_meta = bytes(out)
    changed = {i - i % 4 for i in range(len(old_meta)) if old_meta[i] != new_meta[i]}
    if accountdata.xbox_text(new_data, new_meta) != new_raw or \
            not changed <= {accountdata.XBOX_SIZE_AT}:
        raise ValueError("the account data does not read back as written")
    return new_data, new_meta


_account_of = opjournal.account_ref


def write_unlock(ctx: OpContext, plan: AccountPlan,
                 confirmed: Iterable[str] = frozenset()) -> OpOutcome:
    """Write ``plan``. Returns an outcome for every result; raises only ``TargetError`` (an
    account no write may use)."""
    if plan.blocked:
        return refused(None, plan.blocked[0].code, plan.blocked[0].text)
    try:
        with opjournal.liveop_lock(ctx):
            return _write(ctx, plan, frozenset(confirmed))
    except opjournal.LiveOpBusy:
        return refused(None, "BUSY", "Another operation is still running. Try again in a moment.")


def _gate(ctx: OpContext, plan: AccountPlan, confirmed: frozenset[str]) -> OpOutcome | None:
    gate = vault_problem(ctx)
    if gate is not None:
        return refused(None, gate.code, gate.text)
    game = _game_problem(ctx, confirmed)
    if game is not None:
        return refused(None, game.code, game.text)
    pending = recovery_pending(ctx, [plan.account])     # any open op there (R22-3)
    if pending is not None:
        return refused(None, pending.code, pending.text)
    return None


def _done(plan: AccountPlan, op_id: str) -> OpOutcome:
    if plan.removes:
        n = len(plan.removes)
        return OpOutcome(op_id, "done", f"{n} unlock{'s' if n != 1 else ''} taken out of "
                         f"{plan.label}'s account data.", (), None, "n/a", None)
    n = len(plan.adds)
    return OpOutcome(op_id, "done", f"{n} unlock{'s' if n != 1 else ''} added to {plan.label}'s "
                     f"account data.", (), None, "n/a", None)


def _write(ctx: OpContext, plan: AccountPlan, confirmed: frozenset[str]) -> OpOutcome:
    if plan.account.platform == "xbox":
        return _write_xbox(ctx, plan, confirmed)
    gated = _gate(ctx, plan, confirmed)
    if gated is not None:
        return gated
    acct = resolve_account(ctx, plan.account)
    files = _read(acct.folder)
    if files is None or (_sha(files[0]), _sha(files[1])) != plan.pre:
        return OpOutcome(None, "stale", "The account data changed since you opened this. "
                         "Please check again.", (), None, "n/a", None, "STALE")
    data, old_meta = files
    try:
        new_data, new_meta = _built(plan, data, old_meta, int(ctx.clock()))
    except (ValueError, KeyError, IndexError, struct.error, savepatch.PatchRefused,
            savejson.SaveDecodeError) as exc:
        return refused(None, "ACCOUNT_DATA_UNREADABLE", f"The account data cannot be changed "
                       f"({exc}). Nothing was changed.")
    op_id = new_op_id(ctx.clock)
    ref = {**source_to_json(acct.account)}
    if not acct.account.instance:      # where the folder is, as a slot's write says (R8-4)
        ref["at"] = instance_of(acct.folder)
    shas = {DATA: {"pre": plan.pre[0], "post": _sha(new_data)},
            META: {"pre": plan.pre[1], "post": _sha(new_meta)}}
    try:
        opjournal.append(ctx, op_id, "preparing", {
            "kind": KIND, "app": ctx.app(), "targets": [], "account": ref, "note": plan.what,
            "adds": [list(a) for a in plan.adds], "removes": [list(r) for r in plan.removes],
            "undo_of": plan.undo_of,
            "confirmed": sorted(confirmed), "plan_digest": ""})
    except (OrganizerBusy, StoreReadOnly) as exc:      # review R22-4
        return refused(None, "BUSY", f"The vault is busy. Try again. ({exc})")
    except OSError as exc:
        return refused(None, "VAULT_WRITE_FAILED", f"The vault could not record the change "
                       f"({exc}). Nothing was changed.")
    try:
        snapshot = ctx.versions.add_from_live(
            acct.folder, platform=acct.account.platform, account_key=acct.account.account_key,
            kind="snapshot", label=f"auto: {KIND}", scope=CaptureScope(), op_id=op_id,
            reason=KIND, app_version=ctx.app())
        from .panic import account_files
        kept = account_files(ctx, snapshot.id)
        if (_sha(kept.get(DATA, b"")), _sha(kept.get(META, b""))) != plan.pre:
            raise StoreError("the snapshot does not hold the account data as it is")
    except (StoreError, OSError) as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "snapshot_failed"})
        return refused(op_id, "SNAPSHOT_FAILED", f"The safety snapshot failed ({exc}). Nothing "
                       f"was changed.")
    try:
        opjournal.append(ctx, op_id, "writing", {"targets": [
            {"account": ref, "snapshot_id": snapshot.id, "files": shas}]})
    except (OrganizerBusy, StoreReadOnly) as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "not_started"})
        return refused(op_id, "BUSY", f"The vault is busy. Try again. ({exc})")
    except OSError as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "not_started"})
        return refused(op_id, "VAULT_WRITE_FAILED", f"The vault could not record the change "
                       f"({exc}). Nothing was changed.")
    opjournal.write_marker(ctx, op_id, [plan.label])
    game = _game_problem(ctx, confirmed)
    if game is not None or _read(acct.folder) != files:
        append_quietly(ctx, op_id, "abandoned",
                       {"reason": "game_started" if game is not None else "stale"})
        opjournal.remove_marker(ctx, op_id)
        if game is not None:
            return refused(op_id, game.code, game.text)
        return OpOutcome(op_id, "stale", "The account data changed since you opened this. "
                         "Please check again.", (), None, "n/a", None, "STALE")
    try:
        safety.atomic_write_bytes(acct.folder / DATA, new_data, temp_prefix=_temp(op_id))
        at(ctx.faults, "account_data_written")
        safety.atomic_write_bytes(acct.folder / META, new_meta, temp_prefix=_temp(op_id))
        at(ctx.faults, "account_meta_written")
        if _read(acct.folder) != (new_data, new_meta):
            raise OSError("the account files do not read back as written")
    except OSError as exc:
        back = put_back(ctx, op_id, snapshot.id, acct.folder, plan.pre)
        return OpOutcome(op_id, "rolled_back" if back else "failed",
                         f"The account data could not be written ({exc}). "
                         + ("It is as it was." if back else "Put it back from the vault."),
                         (), None, "n/a", str(exc), "WRITE_FAILED")
    finish(ctx, op_id)
    return _done(plan, op_id)


def _kept_xbox(ctx: OpContext, entry_id: str) -> tuple[bytes, bytes] | None:
    """The AccountData record a snapshot of an Xbox account holds."""
    from ..store import listing
    entry = listing.get_vault_entry(ctx.vault, ctx.versions, entry_id, live_roots=[])
    if entry is None:
        return None
    with listing.open_entry_folder(ctx.vault, ctx.versions, entry, slots=[]) as folder:
        return accountdata.xbox_files(folder)


def _write_xbox(ctx: OpContext, plan: AccountPlan, confirmed: frozenset[str]) -> OpOutcome:
    gated = _gate(ctx, plan, confirmed)
    if gated is not None:
        return gated
    acct = resolve_account(ctx, plan.account)
    busy = _xbox_busy(ctx, acct)
    if busy is not None:
        return refused(None, busy.code, busy.text)
    files = _files("xbox", acct.folder)
    if files is None or (_sha(files[0]), _sha(files[1])) != plan.pre:
        return OpOutcome(None, "stale", "The account data changed since you opened this. "
                         "Please check again.", (), None, "n/a", None, "STALE")
    data, old_meta = files
    try:
        new_data, new_meta = _built_xbox(plan, data, old_meta)
        xplan = msstore.prepare_pair(acct.folder, [msstore.XboxRecordWrite(
            "AccountData", new_data, new_meta, ctx.clock())], account=True)
    except msstore.XgsMismatch:
        return refused(None, "XGS_MISMATCH", "The Xbox app's sync copy of the account data "
                       "does not match it. Start the game, let it sync, quit it, then try "
                       "again. Nothing was changed.")
    except (ValueError, KeyError, IndexError, struct.error, OSError, savepatch.PatchRefused,
            savejson.SaveDecodeError) as exc:
        return refused(None, "ACCOUNT_DATA_UNREADABLE", f"The account data cannot be changed "
                       f"({exc}). Nothing was changed.")
    op_id = new_op_id(ctx.clock)
    ref = {**source_to_json(acct.account)}
    if not acct.account.instance:
        ref["at"] = instance_of(acct.folder)
    shas = {DATA: {"pre": plan.pre[0], "post": _sha(new_data)},
            META: {"pre": plan.pre[1], "post": _sha(new_meta)}}
    try:
        opjournal.append(ctx, op_id, "preparing", {
            "kind": KIND, "app": ctx.app(), "targets": [], "account": ref, "note": plan.what,
            "adds": [list(a) for a in plan.adds], "removes": [list(r) for r in plan.removes],
            "undo_of": plan.undo_of,
            "confirmed": sorted(confirmed), "plan_digest": ""})
    except (OrganizerBusy, StoreReadOnly) as exc:
        return refused(None, "BUSY", f"The vault is busy. Try again. ({exc})")
    except OSError as exc:
        return refused(None, "VAULT_WRITE_FAILED", f"The vault could not record the change "
                       f"({exc}). Nothing was changed.")
    try:
        snapshot = ctx.versions.add_from_live(
            acct.folder, platform="xbox", account_key=acct.account.account_key,
            kind="snapshot", label=f"auto: {KIND}", scope=CaptureScope(), op_id=op_id,
            reason=KIND, app_version=ctx.app())
        kept = _kept_xbox(ctx, snapshot.id)
        if kept is None or (_sha(kept[0]), _sha(kept[1])) != plan.pre:
            raise StoreError("the snapshot does not hold the account data as it is")
    except (StoreError, OSError, ValueError) as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "snapshot_failed"})
        return refused(op_id, "SNAPSHOT_FAILED", f"The safety snapshot failed ({exc}). Nothing "
                       f"was changed.")
    try:
        opjournal.append(ctx, op_id, "writing", {"targets": [
            {"account": ref, "snapshot_id": snapshot.id, "files": shas,
             "xbox": opjournal.xbox_plan_to_json(xplan)}]})
    except (OrganizerBusy, StoreReadOnly, OSError) as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "not_started"})
        return refused(op_id, "VAULT_WRITE_FAILED", f"The vault could not record the change "
                       f"({exc}). Nothing was changed.")
    opjournal.write_marker(ctx, op_id, [plan.label])
    game = _game_problem(ctx, confirmed)
    if game is not None or _files("xbox", acct.folder) != files:
        append_quietly(ctx, op_id, "abandoned",
                       {"reason": "game_started" if game is not None else "stale"})
        opjournal.remove_marker(ctx, op_id)
        if game is not None:
            return refused(op_id, game.code, game.text)
        return OpOutcome(op_id, "stale", "The account data changed since you opened this. "
                         "Please check again.", (), None, "n/a", None, "STALE")
    try:
        msstore.apply_pair(xplan, {"AccountData": (new_data, new_meta)}, ctx.faults)
        if msstore.pair_index_state(xplan) != "post" or any(
                s != "post" for s in msstore.pair_xgs_states(xplan).values()) \
                or _files("xbox", acct.folder) != (new_data, new_meta):
            raise OSError("the account data does not read back as written")
    except (OSError, ValueError, msstore.IndexChanged) as exc:
        back = _roll_back_xbox(ctx, op_id, xplan)
        return OpOutcome(op_id, "rolled_back" if back else "failed",
                         f"The account data could not be written ({exc}). "
                         + ("It is as it was." if back else "Put it back from the vault."),
                         (), None, "n/a", str(exc), "WRITE_FAILED")
    msstore.finalize_pair(xplan)
    finish(ctx, op_id)
    return _done(plan, op_id)


def _roll_back_xbox(ctx: OpContext, op_id: str, xplan: msstore.XboxPairPlan) -> bool:
    """The Xbox account put back exactly (index, blobs, second copy); whether it is."""
    try:
        msstore.rollback_pair(xplan)
    except (msstore.IndexChanged, msstore.RollbackError, OSError, ValueError):
        append_quietly(ctx, op_id, "failed", {"reason": "rollback_failed"})
        return False
    append_quietly(ctx, op_id, "rolled_back", {})
    opjournal.remove_marker(ctx, op_id)
    return True


def prepare_follow(ctx: OpContext, account: LiveRef, entry_id: str, *,
                   only_if_missing: bool) -> str:
    """Journal, before a whole-folder restore starts, the account files it will write after its
    slots (``entry_id``'s; ``only_if_missing``: only into a folder with none). The restore and
    its account data are one operation for the owner: recovery settles this op with the
    restore's (finished when the restore went through, ended when it did not; GGF 2026-11-28,
    the kill tests). Returns the op's id, for :func:`write_files`."""
    acct = resolve_account(ctx, account)
    op_id = new_op_id(ctx.clock)
    ref = {**source_to_json(acct.account)}
    if not acct.account.instance:
        ref["at"] = instance_of(acct.folder)
    opjournal.append(ctx, op_id, "preparing", {
        "kind": RESTORE_KIND, "app": ctx.app(), "targets": [], "account": ref,
        "note": "the account data of a restore", "undo_of": None, "confirmed": [],
        "plan_digest": "", "entry": entry_id, "only_if_missing": only_if_missing,
        # what the account data is now, and who runs the restore (core review C3, C5)
        "pre": list(_shas_now(acct.folder)), **writer()})
    return op_id


#: The followers whose restore runs in this process now (:func:`following`).
ACTIVE: set[str] = set()

#: A follower older than this is no running restore's, whoever journaled it.
FOLLOW_MAX_AGE_S = 6 * 3600


def writer() -> dict:
    """Who journals a follower: this process on this machine (never its name), and when."""
    import os
    import time
    return {"pid": os.getpid(), "machine_tag": safety.machine_tag(), "at_s": time.time()}


class following:
    """``with following(op_id):`` around a restore that leads a follower: recovery leaves the
    follower to it while it runs (a window of this app, or another app, looking for
    interrupted operations meanwhile: core review C5)."""

    def __init__(self, op_id: str | None) -> None:
        self.op_id = op_id

    def __enter__(self) -> following:
        if self.op_id is not None:
            ACTIVE.add(self.op_id)
        return self

    def __exit__(self, *exc) -> None:
        if self.op_id is not None:
            ACTIVE.discard(self.op_id)


def still_running(rec: opjournal.OpRecord) -> bool:
    """Whether the restore that journaled follower ``rec`` may still be running."""
    import os
    import time
    if rec.op_id in ACTIVE:
        return True
    first = rec.events[0] if rec.events else {}
    pid, tag, at_s = first.get("pid"), first.get("machine_tag"), first.get("at_s")
    if not isinstance(at_s, (int, float)) or time.time() - at_s > FOLLOW_MAX_AGE_S:
        return False
    if tag != safety.machine_tag() or pid == os.getpid():
        return False                # this process: only ACTIVE says it runs
    return safety.process_alive(pid)


def end_quietly(ctx: OpContext, op_id: str, reason: str) -> None:
    append_quietly(ctx, op_id, "abandoned", {"reason": reason})
    opjournal.remove_marker(ctx, op_id)


def is_follower(rec: opjournal.OpRecord) -> bool:
    """An account op journaled ahead of a restore (:func:`prepare_follow`, or the Xbox one,
    ``classic._prepare_xbox_follow``)."""
    first = rec.events[0] if rec.events else {}
    return rec.kind in (RESTORE_KIND, "xbox_account_data") and isinstance(first.get("entry"), str)


def settle_follower(ctx: OpContext, rec: opjournal.OpRecord, restored: bool) -> str | None:
    """Bring a cut-off :func:`prepare_follow` op to the end its restore came to: ``restored``
    (the restore went through) -> the account files are written as the restore would have
    ("finished"); otherwise they are as they were ("ended"). None: they changed since (the
    game wrote them), which is left as it is and offered."""
    from .panic import account_files
    first = rec.events[0]
    account = _account_of(rec)
    if account is None:
        end_quietly(ctx, rec.op_id, "unusable")
        return "ended"
    folder = resolve_account(ctx, account).folder
    writing = rec.status != "preparing"
    if not restored:
        if not writing:
            end_quietly(ctx, rec.op_id, "not_started")
            return "ended"
        found = stopped(ctx, rec)
        if found.state == "pre":
            end_quietly(ctx, rec.op_id, "not_started")
            return "ended"
        if found.state in ("post", "torn") and put_back(ctx, rec.op_id, found.snapshot_id,
                                                         found.folder, found.pre):
            return "ended"
        return None
    pre = first.get("pre")
    if not writing and isinstance(pre, list) and tuple(pre) != _shas_now(folder):
        end_quietly(ctx, rec.op_id, "changed_since")     # the game wrote it since (C3)
        return "kept"
    files = account_files(ctx, first["entry"])
    if first.get("only_if_missing") and not writing and (folder / DATA).is_file():
        files = {}
    if not writing:
        if not files:
            end_quietly(ctx, rec.op_id, "nothing_to_do")
            return "ended"                              # nothing was written (C8)
        out = write_files(ctx, account, files, "The account data was restored", op_id=rec.op_id,
                          locked=True)
        return "finished" if out.status == "done" else None
    found = stopped(ctx, rec)
    if found.state == "other":
        return None
    if found.state != "post":
        try:
            for name in (DATA, META):
                if name in files:
                    safety.atomic_write_bytes(folder / name, files[name],
                                              temp_prefix=_temp(rec.op_id))
        except OSError:
            return None
        if stopped(ctx, rec).state != "post":
            return None
    finish(ctx, rec.op_id, validated=rec.status == "validated")
    return "finished"


def write_files(ctx: OpContext, account: LiveRef, files: Mapping[str, bytes],
                what: str, *, op_id: str | None = None, locked: bool = False) -> OpOutcome:
    """Write a restore's account files whole into ``account``'s folder (:data:`RESTORE_KIND`),
    under the live-op lock and journaled as an account write: a safety snapshot of the folder
    first (it holds the files as they are, or that there are none), the record of both files'
    before and after, then each file, and both checked. A write cut off part-way is found at
    the next start and finished or put back (:func:`stopped`); a failure puts it back now.
    Files ``files`` does not name are left as they are."""
    if locked:                          # the caller holds the live-op lock (recovery)
        return _write_files(ctx, account, files, what, op_id)
    try:
        with opjournal.liveop_lock(ctx):
            # A follower of a restore takes the lock again after the restore let it go: the
            # game started, or the vault went, in between refuses it (REVIEW_CORE CORE-06).
            # A game the restore could not check (confirmed then) does not.
            gate = vault_problem(ctx) or game_warning(ctx)
            if gate is not None and gate.code != "GAME_STATE_UNKNOWN":
                if op_id is not None:
                    end_quietly(ctx, op_id, "not_started")
                return refused(None, gate.code, gate.text)
            return _write_files(ctx, account, files, what, op_id)
    except opjournal.LiveOpBusy:
        if op_id is not None:
            end_quietly(ctx, op_id, "busy")
        return refused(None, "BUSY", "Another operation is still running. Try again in a moment.")


def _write_files(ctx: OpContext, account: LiveRef, files: Mapping[str, bytes],
                 what: str, prepared: str | None = None) -> OpOutcome:
    acct = resolve_account(ctx, account)
    pre = _shas_now(acct.folder)
    post = tuple(_sha(files[n]) if n in files else was for n, was in zip((DATA, META), pre))
    if post == pre:
        if prepared is not None:
            append_quietly(ctx, prepared, "done", {})
            opjournal.remove_marker(ctx, prepared)
        return OpOutcome(prepared, "done", "The account data is already as wanted.", (), None,
                         "n/a", None)
    op_id = prepared or new_op_id(ctx.clock)
    ref = {**source_to_json(acct.account)}
    if not acct.account.instance:
        ref["at"] = instance_of(acct.folder)
    shas = {DATA: {"pre": pre[0], "post": post[0]}, META: {"pre": pre[1], "post": post[1]}}
    try:
        if prepared is None:
            opjournal.append(ctx, op_id, "preparing", {
                "kind": RESTORE_KIND, "app": ctx.app(), "targets": [], "account": ref,
                "note": what, "undo_of": None, "confirmed": [], "plan_digest": ""})
    except (OrganizerBusy, StoreReadOnly) as exc:
        return refused(None, "BUSY", f"The vault is busy. Try again. ({exc})")
    except OSError as exc:
        return refused(None, "VAULT_WRITE_FAILED", f"The vault could not record the change "
                       f"({exc}). Nothing was changed.")
    try:
        snapshot = ctx.versions.add_from_live(
            acct.folder, platform=acct.account.platform, account_key=acct.account.account_key,
            kind="snapshot", label=f"auto: {RESTORE_KIND}", scope=CaptureScope(), op_id=op_id,
            reason=RESTORE_KIND, app_version=ctx.app())
        from .panic import account_files
        kept = account_files(ctx, snapshot.id)
        if tuple(_sha(kept[n]) if n in kept else "" for n in (DATA, META)) != pre:
            raise StoreError("the snapshot does not hold the account data as it is")
    except (StoreError, OSError) as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "snapshot_failed"})
        return refused(op_id, "SNAPSHOT_FAILED", f"The safety snapshot failed ({exc}). Nothing "
                       f"was changed.")
    try:
        opjournal.append(ctx, op_id, "writing", {"targets": [
            {"account": ref, "snapshot_id": snapshot.id, "files": shas}]})
    except (OrganizerBusy, StoreReadOnly, OSError) as exc:
        append_quietly(ctx, op_id, "abandoned", {"reason": "not_started"})
        return refused(op_id, "VAULT_WRITE_FAILED", f"The vault could not record the change "
                       f"({exc}). Nothing was changed.")
    opjournal.write_marker(ctx, op_id, [account_label(ctx, account)])
    try:
        for name, point in ((DATA, "account_data_written"), (META, "account_meta_written")):
            if name in files:
                safety.atomic_write_bytes(acct.folder / name, files[name],
                                          temp_prefix=_temp(op_id))
            at(ctx.faults, point)
        if _shas_now(acct.folder) != post:
            raise OSError("the account files do not read back as written")
    except OSError as exc:
        back = put_back(ctx, op_id, snapshot.id, acct.folder, pre)
        return OpOutcome(op_id, "rolled_back" if back else "failed",
                         f"The account data could not be written ({exc}). "
                         + ("It is as it was." if back else "Put it back from the vault."),
                         (), None, "n/a", str(exc), "WRITE_FAILED")
    finish(ctx, op_id)
    return OpOutcome(op_id, "done", f"{what}.", (), None, "n/a", None)


def finish(ctx: OpContext, op_id: str, *, validated: bool = False) -> None:
    """The op's end, when both files are as written (``validated``: said so already)."""
    if not validated:
        append_quietly(ctx, op_id, "validated", {"targets": []})
    append_quietly(ctx, op_id, "done", {})
    opjournal.remove_marker(ctx, op_id)


def put_back(ctx: OpContext, op_id: str, snapshot_id: str, folder: Path,
             pre: tuple[str, str]) -> bool:
    """The snapshot's two account files over the live ones; whether they are as they were. A
    file that was not there before (``pre`` ""), which the op wrote, is taken out again."""
    from .panic import account_files
    kept = account_files(ctx, snapshot_id)
    try:
        for name, was in zip((DATA, META), pre):
            if name in kept:
                safety.atomic_write_bytes(folder / name, kept[name], temp_prefix=_temp(op_id))
            elif not was and (folder / name).is_file():
                (folder / name).unlink()
    except OSError:
        append_quietly(ctx, op_id, "failed", {"reason": "rollback_failed"})
        return False
    if _shas_now(folder) != pre:
        append_quietly(ctx, op_id, "failed", {"reason": "rollback_failed"})
        return False
    append_quietly(ctx, op_id, "rolled_back", {})
    opjournal.remove_marker(ctx, op_id)
    return True


# --- recovery ------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stopped:
    """An account write that stopped part-way, as recovery sees it."""

    folder: Path | None
    snapshot_id: str
    pre: tuple[str, str]
    state: str                          # pre / post / torn / other / unusable / unavailable
    problem: str = ""                   # unavailable: why its folder cannot be written now
    xbox: msstore.XboxPairPlan | None = None    # an Xbox account's write: its plan


def stopped(ctx: OpContext, rec: opjournal.OpRecord) -> Stopped:
    writing = rec.last("writing")
    try:
        (t,) = writing["targets"]
        files = t["files"]
        pre = (files[DATA]["pre"], files[META]["pre"])
        post = (files[DATA]["post"], files[META]["post"])
        snapshot_id = t["snapshot_id"]
        account = _account_of(rec)
        if account is None:
            raise ValueError("no account")
        folder = resolve_account(ctx, account).folder
        xplan = (opjournal.xbox_plan_from_json(t["xbox"], folder, account=True)
                 if account.platform == "xbox" else None)
    except (KeyError, TypeError, ValueError):
        return Stopped(None, "", ("", ""), "unusable")
    except TargetError as exc:          # the folder, for now: it waits (review R22-1)
        return Stopped(None, "", ("", ""), "unavailable", exc.detail)
    if xplan is not None:
        return Stopped(folder, snapshot_id, pre, _xbox_state(xplan), xbox=xplan)
    sweep_temp(folder, rec.op_id)      # a cut-off write's own temporary file
    shas = _shas_now(folder)
    if shas == pre:
        state = "pre"
    elif shas == post:
        state = "post"
    elif shas[0] in pre + post and shas[1] in pre + post:
        state = "torn"
    else:
        state = "other"
    return Stopped(folder, snapshot_id, pre, state)


def _xbox_state(xplan: msstore.XboxPairPlan) -> str:
    """Where a cut-off Xbox account write stopped: "pre" (the index as it was; the blobs it
    wrote are taken out here), "post" (the index as written; its second copy as it was or as
    written) or "other" (changed since: the owner's to decide). A cut-off write's temporary
    files go first, as a slot's do (recovery runs under the live-op lock)."""
    try:
        msstore.sweep_pair_temp(xplan)
        index = msstore.pair_index_state(xplan)
        if index == "pre":
            msstore.rollback_pair(xplan)        # only its own unlisted blobs go
            return "pre"
        if index == "post":
            return "other" if "other" in msstore.pair_xgs_states(xplan).values() else "post"
    except (msstore.IndexChanged, msstore.RollbackError, OSError, ValueError):
        pass
    return "other"


def finish_stopped(ctx: OpContext, rec: opjournal.OpRecord, found: Stopped) -> bool:
    """Finish a cut-off write found written (``post``): an Xbox account's second copy is
    completed and its replaced blobs taken out first. False when that cannot be done."""
    if found.xbox is not None:
        try:
            files = accountdata.xbox_files(found.folder)
            (blob,) = found.xbox.blobs
            if files is None or (_sha(files[0]), _sha(files[1])) != (blob.data_sha256,
                                                                    blob.meta_sha256):
                return False
            msstore.complete_pair(found.xbox, {"AccountData": files})
            msstore.finalize_pair(found.xbox)
        except (msstore.IndexChanged, OSError, ValueError):
            return False
    finish(ctx, rec.op_id, validated=rec.status == "validated")
    return True


def put_back_stopped(ctx: OpContext, op_id: str, found: Stopped) -> bool:
    """Put a cut-off write back: an Xbox account's exactly as it was (index, blobs, second
    copy), a Steam account's two files from the snapshot."""
    if found.xbox is not None:
        return _roll_back_xbox(ctx, op_id, found.xbox)
    return put_back(ctx, op_id, found.snapshot_id, found.folder, found.pre)
