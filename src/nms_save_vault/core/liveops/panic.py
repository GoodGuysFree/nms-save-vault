"""The panic restore (D5 4.3): today's whole-folder undo and restore, as a live operation.

A snapshot or full backup of one live account goes back slot by slot, byte for byte (metas
included: it restores a recorded state, so nothing is stamped), as one op of kind
``panic_restore``. A fresh store snapshot of the folder is taken first and keeps every slot
the restore replaces (no per-slot preserve entries), so the restore is itself undoable (the
newest snapshot of the folder is that fresh one). Slots the
source does not hold are left alone and named in the outcome; nothing is ever deleted. The
account data stays the live account's own, and ``steam_autocloud.vdf`` is never touched.
"""
from __future__ import annotations

import dataclasses
import hashlib
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from .. import formats, gameversion, msstore, safety, savedir
from ..formats import MAX_SAVE_SLOTS
from ..organizer.locator import Location
from ..organizer.model import EntryRef, LiveRef, StoreRef
from ..store import listing
from ..store.versionstore import folder_identity
from . import opjournal as jr
from .context import OpContext
from .errors import SourceUnreadable
from .execute import execute
from .model import OpOutcome, PairSource, PlacePlan, Warning
from .planner import _plan, _refusal, durable, warning
from .slots import read_account
from .source import _live_folder as live_folder
from .source import load_source
from .targets import resolve_account, resolve_target

SNAPSHOT_KINDS = ("snapshot", "full")
WHOLE_KINDS = ("snapshot", "full", "imported", "inplace")


@dataclass(frozen=True)
class Candidate:
    """A snapshot or full backup that may be restored into one live account."""

    id: str
    kind: str
    label: str
    created: str


def candidates(ctx: OpContext, account: LiveRef,
               kinds: tuple[str, ...] = ("snapshot",)) -> list[Candidate]:
    """The entries of ``kinds`` (default: the safety snapshots) taken from ``account``'s
    folder, newest first (P4: never another folder's, never another platform's)."""
    store = ctx.versions
    skip = _not_undo_targets(ctx)
    here = folder_identity(live_folder(ctx, account))
    out = []
    for e in listing.list_vault_entries(ctx.vault, store, live_roots=[]):
        if e.kind not in kinds or e.platform != account.platform or e.id in skip or (e.op_id and e.op_id in skip):
            continue
        if _merged_in(store, e.id):
            continue                              # taken elsewhere and merged in: not an Undo target
        theirs = _folder_of(store, e.id)
        if theirs is not None and theirs != here:
            continue                              # another folder of the same name
        if theirs is None and e.source != account.account_key:
            continue                              # taken before folders were identified
        out.append(Candidate(e.id, e.kind, e.label, e.created))
    return list(reversed(out))


def _merged_in(store, entry_id: str) -> bool:
    try:
        return bool((store.entry(entry_id).origin or {}).get("store_id")) if store is not None else False
    except (KeyError, ValueError, OSError):
        return False


def _folder_of(store, entry_id: str) -> str | None:
    try:
        return store.entry(entry_id).source.get("folder") if store is not None else None
    except (KeyError, ValueError, OSError):
        return None


def _not_undo_targets(ctx: OpContext) -> set[str]:
    """Snapshots the whole-folder Undo must not pick: those of a move that never wrote
    (abandoned, rolled back, never started), those of an Undo (picking them would undo
    the Undo), and every one an Undo already put back (so Undo steps further back)."""
    try:
        ops = jr.read_ops(ctx)
    except Exception:  # noqa: BLE001 - no verdict: nothing is excluded
        return set()
    return undo_skip_set(ops)


def undo_skip_set(ops: Mapping[str, jr.OpRecord]) -> set[str]:
    """:func:`_not_undo_targets` of the ops ``ops`` (op ids and snapshot ids): thinning asks
    it too, to keep the snapshot the next Undo lands on."""
    skip: set[str] = set()
    for rec in ops.values():
        note = str(rec.events[0].get("note", "")) if rec.events else ""
        undo = rec.kind == "panic_restore" and note.startswith("undoes:")
        if rec.status in ("abandoned", "rolled_back", "preparing") or undo:
            skip.add(rec.op_id)          # its snapshots carry the op id
        if undo and rec.status == "done":
            skip.add(note.split(":", 1)[1])      # already stepped back over
    return skip


def plan_panic_restore(ctx: OpContext, account: LiveRef, snapshot_id: str | None = None, *,
                       restore_accountdata: bool = False) -> PlacePlan:
    """The plan to put a whole snapshot or full backup back: ``snapshot_id``, else the newest
    snapshot or full backup taken of this folder. Raises TargetError for an account no write
    may use."""
    acct = resolve_account(ctx, account)
    rt1 = resolve_target(ctx, account.target(1))
    none = PairSource(None, None)
    if snapshot_id is None:
        found = candidates(ctx, account)
        if not found:
            return _refusal(ctx, rt1, "panic_restore", warning("NO_SNAPSHOT"), none)
        snapshot_id = found[0].id
    entry = listing.get_vault_entry(ctx.vault, ctx.versions, snapshot_id, live_roots=[])
    if entry is None or entry.kind not in WHOLE_KINDS or entry.platform != account.platform:
        return _refusal(ctx, rt1, "panic_restore", warning("SNAPSHOT_NOT_THIS_FOLDER"), none)
    if not same_game(entry.platform, entry.source, account):
        # GOG's folder is a Steam-platform folder too: the platform alone let a GOG backup be
        # restored over a Steam account (GGF 2026-12-24: a backup goes back where it came from)
        return _refusal(ctx, rt1, "panic_restore", warning("BACKUP_OTHER_FOLDER"), none)
    foreign = account_mismatch(ctx, entry, account)
    if foreign is not None:
        return _refusal(ctx, rt1, "panic_restore", foreign, none)
    if restore_accountdata and account.platform == "xbox":
        return _refusal(ctx, rt1, "panic_restore", warning("ACCOUNTDATA_XBOX"), none)
    now = read_account(ctx, acct)
    sources = entry_pairs(ctx, snapshot_id, account)
    if not sources:
        return _refusal(ctx, rt1, "panic_restore", warning("SNAPSHOT_EMPTY"), none)
    parts, warnings, left = [], [], []
    for slot_no in range(1, MAX_SAVE_SLOTS + 1):
        source = sources.get(slot_no)
        if source is None:
            if now.slots[slot_no].present:
                left.append(slot_no)
            continue
        rt = resolve_target(ctx, account.target(slot_no))
        slot = now.slots[slot_no]
        try:
            src = load_source(ctx, source)
        except SourceUnreadable:
            return _refusal(ctx, rt, "panic_restore", warning("SOURCE_UNREADABLE"), source)
        if any(not durable(ctx, m.vid) for m in slot.present):
            warnings.append(warning("NOT_IN_VAULT"))
        parts.append((rt, now, slot, src, source))
    if left:
        warnings.append(warning("SLOTS_LEFT", slots=", ".join(str(n) for n in left)))
    if restore_accountdata:
        warnings.append(warning("ACCOUNTDATA_ROLLBACK"))
    outcome = f"Restore the whole folder from '{entry.label or entry.id}'"
    plan = _plan(ctx, "panic_restore", parts, warnings, outcome, source=None)
    return dataclasses.replace(plan, restores=snapshot_id)


def panic_restore(ctx: OpContext, account: LiveRef, snapshot_id: str | None = None, *,
                  restore_accountdata: bool = False, confirmed: Iterable[str] = (),
                  progress=None) -> tuple[PlacePlan, OpOutcome | None]:
    """Plan and run the restore. Returns the plan and the outcome (None when the plan is
    blocked: nothing was started). The caller names the confirmations it answered."""
    from . import account as account_ops
    plan = plan_panic_restore(ctx, account, snapshot_id, restore_accountdata=restore_accountdata)
    if plan.blocked:
        return plan, None
    # the snapshot the plan chose: with no id given, the newest (REVIEW_CORE CORE-06)
    snapshot_id = plan.restores or snapshot_id
    follow = follow_account_data(ctx, account, snapshot_id) if restore_accountdata else None
    with account_ops.following(follow):
        try:
            outcome = execute(ctx, plan, frozenset(confirmed), progress)
        except Exception:
            end_follow(ctx, follow)
            raise
        if outcome.status == "done" and restore_accountdata:
            _restore_accountdata(ctx, plan, account, snapshot_id, op_id=follow)
        else:
            end_follow(ctx, follow)
    return plan, outcome


def follow_account_data(ctx: OpContext, account: LiveRef, snapshot_id: str | None) -> str | None:
    """Journal the account data a whole-folder restore rolls back after its slots, before it
    starts: a cut-off between the two is found and settled with the restore (core review
    C12; :func:`.account.prepare_follow`). None where there is none to roll back (Xbox)."""
    from . import account as account_ops
    if account.platform != "steam":
        return None
    return account_ops.prepare_follow(ctx, account, snapshot_id or "", only_if_missing=False)


def end_follow(ctx: OpContext, follow: str | None) -> None:
    """The restore did not go through: the account data it led is not written either."""
    if follow is not None:
        from . import account as account_ops
        account_ops.end_quietly(ctx, follow, "restore_failed")


def _restore_accountdata(ctx: OpContext, plan: PlacePlan, account: LiveRef,
                         snapshot_id: str | None, *, op_id: str | None = None) -> None:
    """Steam: the snapshot's account data over the live account's (the owner asked)."""
    outcome = write_account_files(ctx, account, snapshot_id or "", op_id=op_id)
    if outcome.status not in ("done",):
        raise OSError(outcome.text)


def write_account_files(ctx: OpContext, account: LiveRef, entry_id: str, *,
                        only_if_missing: bool = False, op_id: str | None = None):
    """Steam: the account data ``entry_id`` holds over the live account's, as one journaled
    account op (:func:`.account.write_files`): a power-out between its two files is found at
    the next start and put back or finished (GGF 2026-11-28). ``only_if_missing``: only for a
    folder with no account data of its own. Returns the op's outcome."""
    from . import account as account_ops
    from .model import OpOutcome

    kept = account_files(ctx, entry_id)
    folder = resolve_account(ctx, account).folder
    if not kept or (only_if_missing and (folder / formats.ACCOUNT_DATA_NAME).is_file()):
        if op_id is not None:
            account_ops.end_quietly(ctx, op_id, "nothing_to_do")
        return OpOutcome(None, "done", "The account data was left as it is.", (), None, "n/a",
                         None)
    return account_ops.write_files(ctx, account, kept, "The account data was restored",
                                   op_id=op_id)


def account_files(ctx: OpContext, entry_id: str) -> dict[str, bytes]:
    """The account data files an entry holds (Steam), by name."""
    out: dict[str, bytes] = {}
    names = (formats.ACCOUNT_DATA_NAME, formats.ACCOUNT_META_NAME)
    entry = listing.get_vault_entry(ctx.vault, ctx.versions, entry_id, live_roots=[])
    if entry is None:
        return out
    with listing.open_entry_folder(ctx.vault, ctx.versions, entry, slots=[]) as folder:
        for name in names:
            if (Path(folder) / name).is_file():
                out[name] = (Path(folder) / name).read_bytes()
    return out


def entry_pairs(ctx: OpContext, entry_id: str, account: LiveRef) -> dict[int, PairSource]:
    """The pair each slot of a snapshot holds, readable later through the locator (so a
    crashed restore can be finished): by version store entry or by catalog entry."""
    store = ctx.versions
    out: dict[int, PairSource] = {}
    if store is not None and store.has_entry(entry_id):
        entry = store.entry(entry_id)
        for slot in entry.slots:
            vids, where = {}, None
            for pos in ("A", "B"):
                m = entry.member(slot, pos)
                if m is not None and m.valid:
                    vids[pos] = m.vid
                    where = where or Location(m.vid, "store", StoreRef(entry_id), slot, pos,
                                              entry.platform, True)
            if vids:
                out[slot] = PairSource(vids.get("A"), vids.get("B"), None, where)
        return out
    entry = ctx.vault.get(entry_id)
    if entry is None or not entry.path:
        return out
    view = savedir.scan_any(Path(entry.path))
    platform = "xbox" if savedir.platform_of(Path(entry.path)) == "xbox" else "steam"
    for slot, sv in view.slots.items():
        vids, where = {}, None
        for pos, mv in zip(("A", "B"), sv.members):
            if mv.exists and mv.valid:
                vid = hashlib.sha256(Path(mv.data_path).read_bytes()).hexdigest()
                vids[pos] = vid
                where = where or Location(vid, "entry", EntryRef(entry_id), slot, pos,
                                          platform, True)
        if vids:
            out[slot] = PairSource(vids.get("A"), vids.get("B"), None, where)
    return out


_ACCOUNT_KEY = re.compile(r"st_\d{17}|DefaultUser|[0-9A-F]{16}_[0-9A-F]{32}", re.IGNORECASE)


def account_key_in(name: str | None) -> str:
    """The account key a folder name holds (``st_<id>``, GOG's ``DefaultUser``, an Xbox
    account), casefolded: an imported copy keeps it inside a longer name
    (``st_<id> - Copy``). "" when there is none."""
    found = _ACCOUNT_KEY.search(str(name or ""))
    return found.group(0).casefold() if found else ""


def same_game(platform: str, source: str | None, account: LiveRef) -> bool:
    """Whether a backup taken of the folder ``source`` (its account key: ``st_<id>``, GOG's
    ``DefaultUser``, an Xbox account) on ``platform`` is of the same game's saves as
    ``account``'s folder: Steam, GOG or Xbox. Another Steam account's backup is (P7 keeps the
    live account's own files); a GOG backup is not a Steam one. A backup that names no folder
    (an old one) gives no verdict."""
    key = account_key_in(source)
    if not key:
        return True
    gog = formats.GOG_ACCOUNT_DIR.casefold()
    theirs = gameversion.guard_for(platform, formats.GOG_ACCOUNT_DIR if key == gog else key)
    return theirs == gameversion.guard_for(account.platform, account.account_key)


def account_mismatch(ctx: OpContext, entry, account: LiveRef) -> Warning | None:
    """P7: an Xbox backup of another account's index is refused. A live index that cannot be
    read gives no verdict (a restore is how a damaged folder is repaired)."""
    if account.platform != "xbox":
        return None
    try:
        live = msstore.parse_containers_index(resolve_account(ctx, account).folder)[0].account_id
        with listing.open_entry_folder(ctx.vault, ctx.versions, entry, slots=[]) as folder:
            theirs = msstore.parse_containers_index(Path(folder))[0].account_id
    except (OSError, ValueError):
        return None
    return warning("FOREIGN_ACCOUNT") if theirs != live else None
