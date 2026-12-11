"""Recovery of an interrupted operation (D5 2.10), at start-up and whenever the UI asks.

An op is open when its last lifecycle event is ``preparing``, ``writing``, ``validated`` or
``failed``. Each target slot is compared with the op's write-ahead record: every file (Steam)
or the index and the xgs copies (Xbox) is the pre-image, the post-image, or other. Then:

==========  ================  =================================================
last event  live state        action
==========  ================  =================================================
preparing   (nothing written) automatic: abandoned (not started)
writing     all pre           automatic: the op's temp files go; abandoned
writing     all post          forward (recommended)
writing     pre and post      forward (recommended when the source re-verifies) or back
writing     any other         leave only: the slot holds someone else's save now
validated   (verified)        automatic: finish the records
failed      any               back (retry the rollback) or leave
==========  ================  =================================================

Another machine's ops are listed and never touched. Nothing is decided by time. Every write
happens under the live-op lock and only while the game is known not to run.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from .. import msstore, safety
from ..organizer.locator import LiveMember
from ..organizer.model import LiveRef, LiveTarget, MetaSnap, target_from_json
from ..organizer.recorder import LiveOpBusy
from ..organizer.store import liveop_lock_path
from . import account, opjournal, pairmeta, steamwrite, transfer
from .context import OpContext
from . import convert
from .execute import (
    LIVEOP_TIMEOUT,
    OpTarget,
    settled_key,
    once_per_plan,
    plan_key,
    append_quietly,
    finalize,
    finish,
    identifier,
    set_containment,
    record_lineage,
    record_oplog,
    refused,
    rollback_target,
    validate,
)
from .errors import LiveOpError, SourceUnreadable, TargetError
from .planner import game_warning, too_new, warning
from .model import OpOutcome, PairSource, RecoveryItem, TargetPlan
from .pairmeta import PlannedMember, SourcePair
from .slots import MemberNow, SlotNow, read_account
from .source import LoadedSource, load_source
from .targets import account_label, resolve_account, resolve_target, slot_label

log = logging.getLogger(__name__)

Choice = Literal["forward", "back", "leave"]
#: ``{what}`` is :func:`_subject`'s: "A move into" NMS Save Vault's own, "NMS Savecraft's
#: change to" another app's (never "a move", GGF's G62 test).
TEXTS = {
    "not_started": "{what} {labels} was stopped before anything was written. Nothing changed.",
    "complete": "{what} {labels} was interrupted after it was written. Finish it "
                "(recommended): it writes the rest. Or put it back: the save as it was before.",
    "torn": "{what} {labels} was interrupted half-way. Finish it (recommended): it writes the "
            "rest. Or put it back: the save as it was before.",
    "superseded": "{what} {labels} was interrupted, and the slot has changed since. The "
                  "save it replaced is in the vault.",
    "failed": "{what} {labels} failed and could not be put back automatically. Put it back "
              "(recommended): the save as it was before. Or leave it: the slot stays as it is "
              "now, and the save from before stays in the vault.",
    "other_machine": "{what} {labels} was started on another computer. Finish it there.",
    "vault_missing": "{what} {labels} was interrupted and its records are on the vault "
                     "drive. Connect it before playing.",
    "vault_elsewhere": "A change to {labels} was interrupted while another vault was in use "
                       "(the one in use then); its records are in that vault. Open that vault "
                       "(in NMS Save Vault, or use it again) to finish it or put it back before "
                       "playing.",
    "unusable": "{what} {labels} was interrupted and cannot be finished or put back "
                "now: {problem}.",
}
GAME_TEXT = "Close No Man's Sky to finish."
LEAVE_TEXT = ("Leave it to go on: the slot stays as it is now, and the save it replaced is in "
              "the vault.")
WAIT_TEXT = "Once that save folder can be written again, it can be finished or put back."
TOO_NEW = ("a newer NMS Save Vault or NMS Savecraft changed this vault in a way this app cannot "
           "write yet; an update of this app can")


@dataclass
class _Open:
    """One open op as recovery sees it."""

    record: opjournal.OpRecord
    targets: list[OpTarget]
    states: list[str]                  # per target: pre / post / torn / other
    problem: str = ""                  # why it cannot be acted on (a damaged record, ...)
    damaged: bool = False              # the record itself: only leaving it can end the op

    @property
    def state(self) -> str:
        if self.problem or "other" in self.states:
            return "other"
        if all(s == "pre" for s in self.states):
            return "pre"
        if all(s == "post" for s in self.states):
            return "post"
        return "torn"


#: What an interrupted op of each kind is called when recovery says it settled one.
_WHAT = {
    "panic_restore": "A restore of the whole folder",
    "undo": "An undo",
    "place": "A move of a save", "place_into_empty": "A move of a save",
    "restore_older": "A restore of an older save", "swap": "A swap of two saves",
    "promote": "A change of the save the game loads", "keep": "Keeping a copy of a save",
    account.KIND: "A change to the account data",
    account.RESTORE_KIND: "A restore of the account data",
    "index_repair": "A repair of the Xbox save index",
    "xbox_account_data": "Giving an Xbox account the backup's account data",
}
_settled: list[tuple[str, str]] = []       # (the vault, what was said)


def _vault_key(ctx: OpContext) -> str:
    return os.path.normcase(os.path.abspath(str(ctx.vault.root)))


def take_settled(ctx: OpContext) -> list[str]:
    """What recovery settled by itself in ``ctx``'s vault since the last call (an op cut off
    before it changed anything, ended; one cut off after it was written, finished), each said
    once, for the front end to show (GGF 2026-11-28: never settled in silence)."""
    key = _vault_key(ctx)
    out = [text for vault, text in _settled if vault == key]
    _settled[:] = [(vault, text) for vault, text in _settled if vault != key]
    return out


#: How an app sharing the vault is named to the owner, by its id.
_APP_NAMES = {"nms-savecraft": "NMS Savecraft"}


def _subject(rec: opjournal.OpRecord | None) -> str:
    """How an interrupted op's sentence starts, before its slots: "A move into" for NMS Save
    Vault's own, "NMS Savecraft's change to" for another app's, "A change to" when unknown."""
    from ..appinfo import app_of, change_by

    if rec is None:
        return "A change to"
    first = rec.events[0] if rec.events else {}
    words = change_by(app_of(first.get("app")))
    return "A move into" if words == "the move" else f"{words} to"


def _what(rec: opjournal.OpRecord) -> str:
    """What an interrupted op was, in the owner's words: another app's change to a save is a
    change it made, never "a move" (GGF's G62 test, 2026-11-28: a Savecraft edit is a place)."""
    from ..appinfo import app_of
    first = rec.events[0] if rec.events else {}
    app = app_of(first.get("app"))
    if app not in ("nms-save-vault", "unknown"):
        name = _APP_NAMES.get(app, app)
        if rec.kind in account.KINDS:
            return f"A change {name} made to the account data"
        return f"A change {name} made to a save"
    return _WHAT.get(rec.kind or "", "A change to your saves")


def _say(ctx: OpContext, rec: opjournal.OpRecord, how: str) -> None:
    what = _what(rec)
    when = f" (started {_local(rec.started).replace('T', ' ')})" if rec.started else ""
    if how == "kept":
        _settled.append((_vault_key(ctx), f"{what}{when} was not done: the account data changed "
                        "after the restore (the game ran). The account data was left as it is."))
    elif how == "ended":
        _settled.append((_vault_key(ctx), f"{what}{when} was stopped before it changed anything: the program "
                        "was closed or the computer went off. Nothing was changed."))
    else:
        _settled.append((_vault_key(ctx), f"{what}{when} was stopped after everything was written: the program "
                        "was closed or the computer went off. It was finished now."))


def pending_recovery(ctx: OpContext) -> list[RecoveryItem]:
    """The interrupted ops the owner must decide on, after the automatic cases are dealt
    with. Empty while another operation holds the live-op lock (it is running, not
    interrupted)."""
    items: list[RecoveryItem] = []
    try:
        with opjournal.liveop_lock(ctx, timeout=0):
            items = _pending(ctx)
    except (LiveOpBusy, RuntimeError):
        return []
    return items + _missing_vaults(ctx)


def resolve_recovery(ctx: OpContext, op_id: str, choice: Choice,
                     confirmed: Iterable[str] = frozenset()) -> OpOutcome:
    """Apply the owner's choice to one open op of this machine. When the game cannot be
    checked, the owner confirms ``GAME_STATE_UNKNOWN`` first (as for a move)."""
    try:
        with opjournal.liveop_lock(ctx, timeout=LIVEOP_TIMEOUT):
            out = _resolve(ctx, op_id, choice, frozenset(confirmed))
            if ctx.game_probe() is False:
                _settle_followers(ctx)          # a restore's account data ends with it
            return out
    except LiveOpBusy:
        return refused(op_id, "BUSY", "Another operation is still running. Try again in a moment.")


def _pending(ctx: OpContext) -> list[RecoveryItem]:
    items = []
    game_free = ctx.game_probe() is False
    newer = too_new(ctx)
    for rec in opjournal.read_ops(ctx).values():
        if not rec.open:
            continue
        if rec.machine != ctx.machine_id:
            items.append(_item(rec, "other_machine", "none", ()))
            continue
        if newer:                       # this core writes nothing there, not even a recovery
            items.append(_unusable(rec, TOO_NEW, ()))
            continue
        if account.is_follower(rec):            # settled with its restore, below
            continue
        if rec.status == "preparing":                 # nothing live can have changed
            append_quietly(ctx, rec.op_id, "abandoned", {"reason": "not_started"})
            opjournal.remove_marker(ctx, rec.op_id)
            _say(ctx, rec, "ended")
            continue
        if rec.kind == XBOX_ACCOUNT:            # an Xbox account's data from a backup (gap 4)
            if game_free:
                item = _xbox_account_pending(ctx, rec)
                if item is not None:
                    items.append(item)
                continue
            items.append(RecoveryItem(rec.op_id, rec.kind, (), "complete", "forward",
                                      ("forward", "leave"), XBOX_ACCOUNT_TEXT + " " + GAME_TEXT,
                                      _local(rec.started)))
            continue
        if rec.kind == INDEX_REPAIR:            # one file, the Xbox index
            item = _index_repair_pending(ctx, rec)
            if item is not None:
                items.append(item)
            continue
        if rec.kind in account.KINDS:           # an account's data, not a slot (14 B)
            item = _account_pending(ctx, rec, game_free)
            if item is not None:
                items.append(item)
            continue
        op = _open(ctx, rec)
        if rec.status == "validated" and not op.problem:
            # Only a slot that still holds exactly what was written is finished by itself;
            # one that changed since (the game ran) is the owner's to decide.
            if game_free and _is_post(op):
                if _finish_validated(ctx, op).status == "done":
                    _say(ctx, rec, "finished")
                    continue
        elif rec.status == "writing" and op.state == "pre" and game_free:
            if _back(ctx, op, recovered=False).status == "rolled_back":
                append_quietly(ctx, rec.op_id, "abandoned", {"reason": "not_started"})
                opjournal.remove_marker(ctx, rec.op_id)
                _say(ctx, rec, "ended")
                continue
            log.warning("op %s: the temporary files could not be removed", rec.op_id)
            items.append(_item(rec, "failed", "back", ("back", "leave")))
            continue
        items.append(_classify(ctx, op, game_free))
    if game_free:
        _settle_followers(ctx)
    items += _unsettled_followers(ctx, game_free)
    _drop_stale_markers(ctx)
    return items


def _unsettled_followers(ctx: OpContext, game_free: bool) -> list[RecoveryItem]:
    """A restore's account data that recovery could not settle by itself (it changed since,
    or could not be put back) is the owner's to decide, like any account write: listed, never
    left blocking the account unseen (core review C1)."""
    items = []
    ops = opjournal.read_ops(ctx)
    for rec in ops.values():
        if not rec.open or rec.machine != ctx.machine_id or not account.is_follower(rec):
            continue
        if rec.status == "preparing" or account.still_running(rec):
            continue                    # not begun (blocks nothing), or its restore runs
        lead = _lead_of(ops, rec)
        if lead is not None and lead.open:
            continue                    # settled with its restore, listed above
        if rec.kind == XBOX_ACCOUNT:
            item = (_xbox_account_pending(ctx, rec) if game_free else RecoveryItem(
                rec.op_id, rec.kind, (), "complete", "forward", ("forward", "leave"),
                XBOX_ACCOUNT_TEXT + " " + GAME_TEXT, _local(rec.started)))
        else:
            item = _account_pending(ctx, rec, game_free, auto=False)
        if item is not None:
            items.append(item)
    return items


def _lead_of(ops: dict, rec: opjournal.OpRecord) -> opjournal.OpRecord | None:
    """The restore an account follower was journaled ahead of: the first whole-folder restore
    of this machine, of the same account folder, that started after it (never another
    folder's: core review C2). None: it never started."""
    own = _follower_ref(rec)
    leads = [r for r in ops.values() if r.kind == "panic_restore" and r.machine == rec.machine
             and r.started >= rec.started and r.op_id != rec.op_id
             and own is not None and any(t.ref == own for t in r.targets)]
    return min(leads, key=lambda r: r.started) if leads else None


def _follower_ref(rec: opjournal.OpRecord) -> LiveRef | None:
    """The account folder a follower writes: a Steam one names it, an Xbox one its target."""
    ref = opjournal.account_ref(rec)
    if ref is None and rec.targets:
        ref = rec.targets[0].ref
    return ref


def _settle_followers(ctx: OpContext) -> None:
    """Each open account follower whose restore has come to an end ends the same way: its
    account data written when the restore went through, as it was when it did not; and said.
    One whose restore is still open waits for it."""
    ops = opjournal.read_ops(ctx)
    for rec in ops.values():
        if not rec.open or rec.machine != ctx.machine_id or not account.is_follower(rec):
            continue
        if account.still_running(rec):
            continue                    # its restore runs now, in this app or another (C5)
        lead = _lead_of(ops, rec)
        if lead is not None and lead.open:
            continue
        restored = lead is not None and lead.status == "done"
        try:
            how = (_settle_xbox_follower(ctx, rec, restored) if rec.kind == XBOX_ACCOUNT
                   else account.settle_follower(ctx, rec, restored))
        except Exception as exc:  # noqa: BLE001 - one follower never stops recovery (C6)
            log.warning("op %s: the account data of a restore was not settled: %r",
                        rec.op_id, exc)
            continue
        if how is not None:
            _say(ctx, rec, how)


def _classify(ctx: OpContext, op: _Open, game_free: bool) -> RecoveryItem:
    rec = op.record
    if op.problem:          # a damaged record can only be left; a folder that is off waits
        item = (_unusable(rec, op.problem, ("leave",), LEAVE_TEXT) if op.damaged
                else _unusable(rec, op.problem, (), WAIT_TEXT))
    elif op.state == "other":                    # the game or another tool wrote the slot since
        item = _item(rec, "superseded", "leave", ("leave",))
    elif rec.status == "failed":
        item = _item(rec, "failed", "back", ("back", "leave"))
    elif rec.status == "validated" or op.state == "post":
        item = _item(rec, "complete", "forward", ("forward", "back"))
    elif op.state == "pre":
        item = _item(rec, "not_started", "back", ("back",))
    else:
        item = _item(rec, "torn", "forward" if _can_forward(ctx, op) else "back",
                     ("forward", "back"))
    if not game_free:
        item = RecoveryItem(item.op_id, item.kind, item.labels, item.state, item.recommended,
                            item.choices, f"{item.text} {GAME_TEXT}", item.started)
    return item


def _resolve(ctx: OpContext, op_id: str, choice: Choice,
             confirmed: frozenset[str] = frozenset()) -> OpOutcome:
    rec = opjournal.read_ops(ctx).get(op_id)
    if rec is None or not rec.open or rec.machine != ctx.machine_id:
        return refused(op_id, "NOT_OPEN", "That change is not waiting to be finished here.")
    if too_new(ctx):
        return refused(op_id, "VAULT_TOO_NEW", warning("VAULT_TOO_NEW").text)
    probe = ctx.game_probe()
    if probe is True:
        return refused(op_id, "GAME_RUNNING", GAME_TEXT)
    if probe is None and "GAME_STATE_UNKNOWN" not in confirmed:
        w = game_warning(ctx)
        return refused(op_id, "GAME_STATE_UNKNOWN", w.text if w else GAME_TEXT)
    if rec.kind == XBOX_ACCOUNT:
        if choice == "leave":
            append_quietly(ctx, op_id, "abandoned", {"reason": "user_left"})
            opjournal.remove_marker(ctx, op_id)
            return OpOutcome(op_id, "rolled_back", "The account data is left as it is now.", (),
                             None, "n/a", None)
        item = _xbox_account_pending(ctx, rec)
        if item is None:
            return OpOutcome(op_id, "done", "The account data from the backup is in place.", (),
                             None, "n/a", None)
        return refused(op_id, "SLOT_CHANGED", item.text)
    if rec.kind == INDEX_REPAIR:
        if choice != "leave":
            return refused(op_id, "NOT_OFFERED", "That repair can only be left as it is.")
        append_quietly(ctx, op_id, "abandoned", {"reason": "user_left"})
        opjournal.remove_marker(ctx, op_id)
        return OpOutcome(op_id, "rolled_back", "The save index is left as it is now; the "
                         "damaged one is in the vault (damaged-index).", (), None, "n/a", None)
    if rec.kind in account.KINDS:
        return _account_resolve(ctx, rec, choice)
    op = _open(ctx, rec)
    if op.problem and not op.damaged:
        return refused(op_id, "TARGET_UNAVAILABLE",
                       f"{_labels(rec)} cannot be written now: {op.problem}. {WAIT_TEXT}")
    if op.problem and choice != "leave":
        return refused(op_id, "DAMAGED", f"The record of that move cannot be used: {op.problem}")
    if rec.status == "preparing":
        append_quietly(ctx, op_id, "abandoned", {"reason": "not_started"})
        opjournal.remove_marker(ctx, op_id)
        return OpOutcome(op_id, "rolled_back", "Nothing had been written.", (), None, "n/a", None)
    if choice == "leave":
        return _leave(ctx, op)
    # A slot that is neither the op's pre nor its post image holds someone else's save (the
    # game played it): it is never rolled back over, and nothing in it is deleted. Only
    # "leave" is offered; it keeps what the slot holds in the vault.
    if op.state == "other":
        return refused(op_id, "SLOT_CHANGED", TEXTS["superseded"].format(what=_subject(rec),
                                                                          labels=_labels(rec)))
    if choice == "forward" and rec.status == "failed":
        return refused(op_id, "NOT_OFFERED", "That move can only be put back or left.")
    if choice == "forward":
        return _forward(ctx, op)
    return _back(ctx, op, recovered=True)


# --- an Xbox account's data from a backup (classic._give_missing_xbox_account_data) ----------

XBOX_ACCOUNT = "xbox_account_data"
XBOX_ACCOUNT_TEXT = ("A restore was interrupted while it gave an Xbox account the backup's "
                     "account data. Finish it (recommended).")
XBOX_ACCOUNT_OTHER = ("A restore was interrupted while it gave an Xbox account the backup's "
                      "account data, and that account data has changed since. It is left as "
                      "it is.")


def _settle_xbox_follower(ctx: OpContext, rec: opjournal.OpRecord,
                          restored: bool) -> str | None:
    """An Xbox account's data journaled ahead of its restore ends as the restore did: given
    when the restore went through ("finished"), never written when it did not ("ended")."""
    from .classic import _give_missing_xbox_account_data, settle_xbox_account
    first = rec.events[0]
    folder = Path(first["folder"])
    if not folder.is_dir():
        return None                     # waits for its drive
    if rec.status == "writing":
        (t,) = (rec.last("writing") or {})["targets"]
        state = settle_xbox_account(t["xbox_account"])    # its own unlisted blobs out on "pre"
        if state == "post":
            append_quietly(ctx, rec.op_id, "done", {"oplog": False, "lineage": False,
                                                    "recovered": True})
            opjournal.remove_marker(ctx, rec.op_id)
            return "finished"
        if state == "other":
            return None
    if not restored:
        append_quietly(ctx, rec.op_id, "abandoned", {"reason": "not_started"})
        opjournal.remove_marker(ctx, rec.op_id)
        return "ended"
    _give_missing_xbox_account_data(ctx, first["entry"], folder, None, op_id=rec.op_id)
    after = opjournal.read_ops(ctx).get(rec.op_id)
    return "finished" if after is not None and not after.open else None


def _xbox_account_pending(ctx: OpContext, rec: opjournal.OpRecord) -> RecoveryItem | None:
    """Finish (index written: the mirror from it) or end (no record: its unlisted blobs out)
    a cut-off write by itself; None when settled. Changed since: only leaving it."""
    from .classic import settle_xbox_account
    try:
        (t,) = (rec.last("writing") or {})["targets"]
        target = t["xbox_account"]
        if not Path(target["folder"]).is_dir():
            return RecoveryItem(rec.op_id, rec.kind, (), "unusable", "none", (),
                                "A restore was interrupted while it gave an Xbox account its "
                                f"account data, and its folder cannot be found now. {WAIT_TEXT}",
                                _local(rec.started))
        state = settle_xbox_account(target)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        log.warning("op %s: the Xbox account data write cannot be settled: %r", rec.op_id, exc)
        return RecoveryItem(rec.op_id, rec.kind, (), "unusable", "leave", ("leave",),
                            "A restore was interrupted while it gave an Xbox account its account "
                            "data, and that cannot be finished now.", _local(rec.started))
    if state == "post":
        append_quietly(ctx, rec.op_id, "done", {"oplog": False, "lineage": False,
                                                "recovered": True})
        _say(ctx, rec, "finished")
    elif state == "pre":
        append_quietly(ctx, rec.op_id, "abandoned", {"reason": "not_started"})
        _say(ctx, rec, "ended")
    else:
        return RecoveryItem(rec.op_id, rec.kind, (), "superseded", "leave", ("leave",),
                            XBOX_ACCOUNT_OTHER, _local(rec.started))
    opjournal.remove_marker(ctx, rec.op_id)
    return None


# --- the repair of a damaged Xbox index (classic.repair_damaged_index) -----------------------

INDEX_REPAIR = "index_repair"
INDEX_REPAIR_TEXT = ("A repair of {label}'s damaged save index was interrupted, and the index "
                     "has changed since. The damaged one and the whole folder as it was are in "
                     "the vault (damaged-index).")


def _index_repair_pending(ctx: OpContext, rec: opjournal.OpRecord) -> RecoveryItem | None:
    """A repair cut off after its record of the write: the index as repaired finishes it (the
    one file was replaced whole), the index as it was ends it; anything else is the owner's,
    and only leaving it is offered. None when it was settled here."""
    try:
        (t,) = (rec.last("writing") or {})["targets"]
        pre, post = t["index"]["pre"], t["index"]["post"]
        folder = Path(t["index"]["folder"])
        target = target_from_json((rec.events[0] or {})["targets"][0])
        label = account_label(ctx, LiveRef(target.platform, target.account_key,
                                           target.instance))
    except (KeyError, TypeError, ValueError, IndexError):
        return RecoveryItem(rec.op_id, rec.kind, (), "unusable", "leave", ("leave",),
                            "A repair of a save index was interrupted; its record cannot be "
                            "used. The damaged index is in the vault (damaged-index).",
                            _local(rec.started))
    if not folder.is_dir():             # a drive not connected: it waits, never guessed
        return RecoveryItem(rec.op_id, rec.kind, (label,), "unusable", "none", (),
                            f"A repair of {label}'s save index was interrupted and cannot be "
                            f"checked now: its folder cannot be found. {WAIT_TEXT}",
                            _local(rec.started))
    try:
        now = safety.sha256_file(folder / "containers.index")
    except OSError:
        now = ""
    if now == post:
        append_quietly(ctx, rec.op_id, "done", {"oplog": False, "lineage": False,
                                                "recovered": True})
        opjournal.remove_marker(ctx, rec.op_id)
        _say(ctx, rec, "finished")
        return None
    if now == pre:
        append_quietly(ctx, rec.op_id, "abandoned", {"reason": "not_started"})
        opjournal.remove_marker(ctx, rec.op_id)
        _say(ctx, rec, "ended")
        return None
    return RecoveryItem(rec.op_id, rec.kind, (label,), "superseded", "leave", ("leave",),
                        INDEX_REPAIR_TEXT.format(label=label), _local(rec.started))


# --- an account's data (14 B) --------------------------------------------------------------

ACCOUNT_TEXTS = {
    "not_started": "A change to {label} was stopped before anything was written. Nothing "
                   "changed.",
    "complete": "A change to {label} was interrupted after it was written. Finish it "
                "(recommended) or put it back.",
    "torn": "A change to {label} was interrupted half-way. Put it back (recommended) or leave "
            "it as it is.",
    "superseded": "A change to {label} was interrupted, and the account data changed since. "
                  "What it held before is in the vault.",
    "failed": "A change to {label} failed and could not be put back by itself. Put it back "
              "(recommended).",
    "unusable": "A change to an account's data was interrupted and cannot be put back now: its "
                "record or its folder cannot be used.",
}


def _account_name(ctx: OpContext, rec: opjournal.OpRecord) -> str:
    ref = account._account_of(rec)
    try:
        name = account_label(ctx, ref) if ref is not None else ""
    except TargetError:
        name = ""
    return f"{name}'s account data" if name else "an account's data"


def _account_pending(ctx: OpContext, rec: opjournal.OpRecord,
                     game_free: bool, *, auto: bool = True) -> RecoveryItem | None:
    """The item an open account write waits as; None when it was settled here (both files
    as written: finished; both as they were: ended). ``auto=False``: never settled here
    (a restore's account data its own settling gave up on), only offered."""
    found = account.stopped(ctx, rec)
    label = _account_name(ctx, rec)

    def item(state: str, recommended: str, choices: tuple[str, ...]) -> RecoveryItem:
        text = ACCOUNT_TEXTS[state].format(label=label)
        if not game_free and state != "unusable":
            text = f"{text} {GAME_TEXT}"
        return RecoveryItem(rec.op_id, rec.kind, (label,), state, recommended,  # type: ignore[arg-type]
                            choices, text, _local(rec.started))

    if found.state == "unavailable":     # its folder cannot be written now: it waits (R22-1)
        return RecoveryItem(rec.op_id, rec.kind, (label,), "unusable", "none", (),
                            f"A change to {label} was interrupted and cannot be finished or put "
                            f"back now: {found.problem}. {WAIT_TEXT}", _local(rec.started))
    if found.state == "unusable":
        return item("unusable", "leave", ("leave",))
    if found.state == "other":          # the game wrote it since: only leaving (R22-6)
        return item("superseded", "leave", ("leave",))
    if rec.status == "failed":
        return item("failed", "back", ("back", "leave"))
    if found.state == "post":
        if game_free and auto and account.finish_stopped(ctx, rec, found):
            _say(ctx, rec, "finished")
            return None
        return item("complete", "forward", ("forward", "back"))
    if found.state == "pre":
        if game_free and auto:
            append_quietly(ctx, rec.op_id, "abandoned", {"reason": "not_started"})
            opjournal.remove_marker(ctx, rec.op_id)
            _say(ctx, rec, "ended")
            return None
        return item("not_started", "back", ("back",))
    if found.state == "torn":
        return item("torn", "back", ("back", "leave"))
    return item("superseded", "leave", ("leave",))


def _account_resolve(ctx: OpContext, rec: opjournal.OpRecord, choice: Choice) -> OpOutcome:
    op_id = rec.op_id
    label = _account_name(ctx, rec)
    if rec.status == "preparing":
        append_quietly(ctx, op_id, "abandoned", {"reason": "not_started"})
        opjournal.remove_marker(ctx, op_id)
        return OpOutcome(op_id, "rolled_back", "Nothing had been written.", (), None, "n/a", None)
    if choice == "leave":
        append_quietly(ctx, op_id, "abandoned", {"reason": "user_left"})
        opjournal.remove_marker(ctx, op_id)
        return OpOutcome(op_id, "rolled_back", f"{label[:1].upper()}{label[1:]} is left as it is "
                         f"now; what it held before is in the vault.", (), None, "n/a", None)
    found = account.stopped(ctx, rec)
    if found.state == "unavailable":
        return refused(op_id, "TARGET_UNAVAILABLE", f"{label[:1].upper()}{label[1:]} cannot be "
                       f"written now: {found.problem}. {WAIT_TEXT}")
    if found.state == "unusable":
        return refused(op_id, "DAMAGED", "The record of that change cannot be used.")
    if found.state == "other":
        return refused(op_id, "SLOT_CHANGED", ACCOUNT_TEXTS["superseded"].format(label=label))
    if choice == "forward":
        if found.state != "post":
            return refused(op_id, "NOT_OFFERED", "That change can only be put back or left.")
        if not account.finish_stopped(ctx, rec, found):
            return refused(op_id, "SLOT_CHANGED", ACCOUNT_TEXTS["superseded"].format(label=label))
        return OpOutcome(op_id, "done", f"The change to {label} is finished.", (), None, "n/a",
                         None)
    if account.put_back_stopped(ctx, op_id, found):
        return OpOutcome(op_id, "rolled_back", f"{label[:1].upper()}{label[1:]} is as it was "
                         f"before the change.", (), None, "n/a", None)
    return OpOutcome(op_id, "failed", f"{label[:1].upper()}{label[1:]} could not be put back; "
                     f"the vault holds it as it was.", (), None, "n/a", None, "ROLLBACK_FAILED")


# --- the three ways out ----------------------------------------------------------------------


def _forward(ctx: OpContext, op: _Open) -> OpOutcome:
    """Finish the write: the post bytes re-derived from the source must hash exactly to the
    record; only what is not yet post is written; then the usual check and records."""
    rec = op.record
    try:
        for wt in op.targets:
            _rederive(ctx, wt)
        merged: dict = {}
        for wt in op.targets:                 # a plan shared by two slots needs both payloads
            if wt.xbox is not None:
                merged.setdefault(wt.folder, {}).update(wt.payload)
        done: set = set()
        for wt, state in zip(op.targets, op.states):
            if wt.steam is not None:
                _forward_steam(wt)
            elif plan_key(wt) in done:
                continue
            elif state != "post" or msstore.pair_index_state(wt.xbox) != "post":
                if msstore.pair_index_state(wt.xbox) == "pre":
                    msstore.apply_pair(wt.xbox, merged[wt.folder])
                else:
                    msstore.complete_pair(wt.xbox, merged[wt.folder])
                done.add(plan_key(wt))
        for wt in op.targets:
            validate(wt, steamwrite.op_tag(rec.op_id))
    except (LiveOpError, SourceUnreadable, msstore.IndexChanged, OSError, ValueError) as exc:
        log.warning("op %s: could not be finished: %s", rec.op_id, exc)
        return refused(rec.op_id, "FORWARD_FAILED",
                           f"The move could not be finished ({exc}). Put the slot back instead.")
    opjournal.append(ctx, rec.op_id, "recovered", {"choice": "forward"})
    opjournal.append(ctx, rec.op_id, "validated", {"targets": [
        {"target": opjournal.target_json(wt.rt.target), "ok": True} for wt in op.targets]})
    return _finish_validated(ctx, op)


def _is_post(op: _Open) -> bool:
    """Every file (Steam) or the index and the xgs copies (Xbox) of every target is the
    recorded post-image."""
    for wt in op.targets:
        if wt.steam is not None:
            if any(_sha_of(wt.folder / f.name) != f.sha256 for f in wt.steam.files):
                return False
        elif (msstore.pair_index_state(wt.xbox) != "post"
              or set(msstore.pair_xgs_states(wt.xbox).values()) - {"post"}
              or not _blobs_written(wt.xbox)):
            return False
    return bool(op.targets)


def _blobs_written(plan) -> bool:
    """Every new blob (data and meta) of the Xbox plan is on disk as written: finalize then
    removes the old ones they replace (REVIEW_CORE CORE-02)."""
    return all(_sha_of(plan.folder / b.dir_name / b.data_name) == b.data_sha256
               and _sha_of(plan.folder / b.dir_name / b.meta_name) == b.meta_sha256
               for b in plan.blobs)


def _finish_validated(ctx: OpContext, op: _Open) -> OpOutcome:
    rec = op.record
    try:
        for wt in once_per_plan(op.targets):
            finalize(wt)
    except Exception as exc:  # noqa: BLE001 - the op stays open; said so
        log.warning("op %s: could not be finalized: %s", rec.op_id, exc)
        return refused(rec.op_id, "FINALIZE_FAILED",
                       f"The move is written, but cleaning up failed ({exc}).")
    first = rec.events[0]
    warnings = finish(ctx, rec.op_id, rec.kind, first.get("undo_of"), op.targets,
                         first.get("confirmed", ()), first.get("note", ""),
                         [v for v in first.get("made", ()) if isinstance(v, str)])
    return OpOutcome(rec.op_id, "done", f"The move into {_labels(rec)} is finished.",
                     tuple(warnings), None, "pending", None)


def _back(ctx: OpContext, op: _Open, *, recovered: bool) -> OpOutcome:
    """The exact rollback of 2.9.2 from the recorded pre-image."""
    rec = op.record
    problems = []
    for wt in once_per_plan(list(reversed(op.targets))):
        try:
            rollback_target(ctx, wt)
        except Exception as exc:  # noqa: BLE001 - reported; the op stays open
            problems.append(f"{wt.rt.label}: {exc}")
    if problems:
        return OpOutcome(rec.op_id, "failed", "The slot could not be put back: "
                         + "; ".join(problems), (), None, "n/a", "; ".join(problems),
                         "ROLLBACK_FAILED")
    if recovered:
        first = rec.events[0]
        opjournal.append(ctx, rec.op_id, "recovered", {"choice": "back"})
        opjournal.append(ctx, rec.op_id, "rolled_back", {"stage": "recovery", "error": None,
                                                         "restored": True})
        try:
            record_oplog(ctx, rec.op_id, rec.kind, first.get("undo_of"), op.targets,
                            "rolled_back", first.get("confirmed", ()), first.get("note", ""),
                            "interrupted")
            record_lineage(ctx, rec.op_id, rec.kind, first.get("undo_of"), op.targets,
                              "rolled_back", first.get("note", ""))
        except Exception as exc:  # noqa: BLE001 - history only
            log.warning("op %s: the rollback was not recorded: %s", rec.op_id, exc)
        opjournal.remove_marker(ctx, rec.op_id)
    return OpOutcome(rec.op_id, "rolled_back", f"{_labels(rec)} is as it was before the move.",
                     (), None, "n/a", None)


def _keep_current(ctx: OpContext, op: _Open) -> OpOutcome | None:
    """Put what the target slots hold now into the vault when it is not there yet. None when
    kept; else the refusal (nothing was changed)."""
    rec = op.record
    for wt in op.targets:
        try:
            now = read_account(ctx, resolve_account(ctx, wt.rt.target.ref)).slots[wt.rt.target.slot]
            members = [LiveMember(wt.rt.target, m.position, m.vid) for m in now.present
                       if not ctx.locator.is_durable(m.vid)]
            if members:
                ctx.locator.preserve(members, op_id=rec.op_id, reason="recovery")
        except Exception as exc:  # noqa: BLE001 - the op is left as it is, said so
            return refused(rec.op_id, "PRESERVE_FAILED",
                           f"What {wt.rt.label} holds now could not be kept in the vault "
                           f"({exc}). Nothing was changed.")
    return None


def _leave(ctx: OpContext, op: _Open) -> OpOutcome:
    """Keep the slots as they are now: what they hold is kept in the vault when it is not
    there yet; the op ends (superseded). The save the op replaced is in the vault already."""
    rec = op.record
    kept = _keep_current(ctx, op)
    if kept is not None:
        return kept
    for wt in op.targets:
        if wt.steam is not None:
            steamwrite.sweep(wt.folder, steamwrite.op_tag(rec.op_id))
    opjournal.append(ctx, rec.op_id, "abandoned", {"reason": "superseded"})
    opjournal.remove_marker(ctx, rec.op_id)
    return OpOutcome(rec.op_id, "rolled_back",
                     f"{_labels(rec)} is left as it is now; it is kept in the vault.", (), None,
                     "n/a", None)


# --- reading an open op back -------------------------------------------------------------------


def _open(ctx: OpContext, rec: opjournal.OpRecord) -> _Open:
    writing = rec.last("writing")
    if writing is None:
        return _Open(rec, [], [], "")
    targets, states = [], []
    try:
        slots = [target_from_json(t["target"]).slot for t in writing["targets"]
                 if "xbox" in t]                  # one plan may cover several slots
        for t in writing["targets"]:
            wt = _target(ctx, rec.op_id, t, slots, rec.kind)
            targets.append(wt)
            states.append(_state(wt, rec.op_id, (rec.last("failed") or {}).get("settled")))
    except (KeyError, TypeError, ValueError, TargetError) as exc:
        log.warning("op %s: its write-ahead record cannot be used: %r", rec.op_id, exc)
        if isinstance(exc, TargetError):    # the folder, for now: switched off, gone, ...
            return _Open(rec, targets, states, exc.detail)
        return _Open(rec, targets, states, "its record is damaged", damaged=True)
    set_containment(targets)          # no baseline was journaled: the folder as it is now
    return _Open(rec, targets, states)


def _target(ctx: OpContext, op_id: str, t: dict, slots: Iterable[int] = (),
            kind: str = "") -> OpTarget:
    target = target_from_json(t["target"])
    rt = resolve_target(ctx, target)
    load = t["load"]
    post = {p: opjournal.member_write_from_json(v) for p, v in t["post"].items()}
    writes = (PlannedMember(post[load], b""), PlannedMember(post[pairmeta.other(load)], b""))
    source = opjournal.pair_source_from_json(t["source"])
    before = _before(target, t["pre"], t.get("pre_newer"))
    stand_in = LoadedSource(SourcePair(target.platform, load, None, None), {}, t.get("name", ""),
                            0, 0, 0, None, "")
    wt = OpTarget(TargetPlan(target, rt.label, rt.cloud_mode, before.state, (), (), source),
                    rt, stand_in, before, writes=writes, stamped=kind != "panic_restore")
    wt.snapshot_id = t["snapshot_id"]
    wt.preserved = [opjournal.location_from_json(p["location"]) for p in t["preserved"]]
    if "steam" in t:
        wt.steam = opjournal.steam_plan_from_json(t["steam"], rt.folder, slot=target.slot,
                                                  op_id=op_id)
    else:
        wt.xbox = opjournal.xbox_plan_from_json(t["xbox"], rt.folder, slot=target.slot,
                                                slots=slots)
    return wt


def _before(target: LiveTarget, pre: dict, newer: str | None) -> SlotNow:
    members = {}
    for pos in ("A", "B"):
        d = pre.get(pos)
        if d:
            snap = MetaSnap(d.get("play_time", 0), d.get("meta_ts", 0), "meta", d.get("name", ""),
                            "", 0, 0, 0, 0, 0, 0, 0, "", True, 0.0)
            members[pos] = MemberNow(pos, d["vid"], d.get("pid") or "", snap, True, None)
    state = "occupied" if members else "empty"
    return SlotNow(target, state, members.get("A"), members.get("B"), newer, ())


_NOT_KEPT = object()


def _settled_as(settled: dict | None, target, name: str, now_sha: str | None) -> bool:
    """Whether the file ``name`` of ``target`` still holds what it held when the op failed
    (its own damaged output). Records written before files were keyed by account name the
    slot alone; those are read too."""
    if not isinstance(settled, dict):  # none, or a damaged record: nothing is taken as its own
        return False
    held = settled.get(settled_key(target, name), _NOT_KEPT)
    if held is _NOT_KEPT:
        held = settled.get(f"{target.slot}/{name}", _NOT_KEPT)
    return held is not _NOT_KEPT and held == now_sha


def _state(wt: OpTarget, op_id: str, settled: dict | None = None) -> str:
    """pre / post / torn / other for one target. ``settled``: what a failed op's files held
    when it failed; a file still so is the op's own damaged output, not someone's save."""
    if wt.steam is not None:
        posts = {f.name: f.sha256 for f in wt.steam.files}
        kinds = set()
        for name, pre in wt.steam.pre.items():
            now = steamwrite.file_state(wt.folder / name)
            now_sha = now.sha256 if now else None
            pre_sha = pre.sha256 if pre else None
            if pre_sha == posts.get(name) and now_sha == pre_sha:
                continue                                  # unchanged by the write either way
            own = _settled_as(settled, wt.rt.target, name, now_sha)
            kinds.add("pre" if now_sha == pre_sha else "post" if now_sha == posts.get(name) or own
                      else "other")
        return _combine(kinds)
    msstore.sweep_pair_temp(wt.xbox)    # a cut-off write's temporary files (under the lock)
    index = msstore.pair_index_state(wt.xbox)
    # A save the write leaves as it was (the restore puts back the very bytes it holds) reads
    # as written whatever happened: only the copies the write changes tell pre from post
    # (the kill tests, 2026-11-28: an Xbox restore killed before it wrote was "changed since").
    post = {b.identifier: (b.data_sha256, b.meta_sha256) for b in wt.xbox.blobs}
    mirror = {state for ident, state in msstore.pair_xgs_states(wt.xbox).items()
              if tuple(wt.xbox.pre_xgs.get(ident) or ("", "")) != post.get(ident)}
    if index == "other" or "other" in mirror:
        return "other"
    if index == "pre":
        return "pre" if mirror <= {"pre"} else "other"     # xgs is written after the index
    return "post" if mirror <= {"post"} else "torn"


def _combine(kinds: set[str]) -> str:
    if "other" in kinds:
        return "other"
    if kinds <= {"pre"}:
        return "pre"
    if kinds == {"post"}:
        return "post"
    return "torn"


def _rederive(ctx: OpContext, wt: OpTarget) -> None:
    """The post bytes again, from the source (or its preserved copy), stamped with the
    recorded time: they must hash exactly to the record."""
    source = wt.tp.source
    try:
        src = load_source(ctx, source)
    except SourceUnreadable:
        if source.prefer is None:
            raise
        src = load_source(ctx, PairSource(source.vid_a, source.vid_b, source.load, None))
    now = int(wt.writes[0].write.disk_time)
    # A transfer (F6) wrote the source's metas converted for this platform: derive them the
    # same way, even if the record changes later (the op already started).
    try:
        written = transfer.adapt(src, wt.rt.target.platform)
    except convert.ConvertUnsupported as exc:
        raise LiveOpError(f"the move cannot be written again exactly as recorded ({exc})") from exc
    planned = pairmeta.compute(written.pair, wt.rt, now, stamped=wt.stamped)
    for got, recorded in zip(planned, wt.writes):
        g, r = got.write, recorded.write
        if (g.position, g.vid, g.meta_disk_sha256) != (r.position, r.vid, r.meta_disk_sha256):
            raise LiveOpError("the move cannot be written again exactly as recorded")
    wt.src, wt.writes = written, planned
    slot = wt.rt.target.slot
    if wt.steam is not None:
        triples = [(pm.write, src.data[pm.write.vid], pm.meta_disk) for pm in planned]
        wt.payload = steamwrite.payload_of(triples, slot)
    else:
        wt.payload = {identifier(slot, pm.write.position): (src.data[pm.write.vid], pm.meta_disk)
                      for pm in planned}


def _forward_steam(wt: OpTarget) -> None:
    """Stage and swap only the names that are not post yet, then put every planned mtime."""
    plan = wt.steam
    todo = tuple(f for f in plan.files if _sha_of(plan.folder / f.name) != f.sha256)
    if todo:
        sub = steamwrite.SteamWritePlan(
            plan.folder, todo, {f.name: steamwrite.file_state(plan.folder / f.name) for f in todo},
            plan.op_tag)
        steamwrite.sweep(plan.folder, plan.op_tag)
        steamwrite.stage(sub, wt.payload)
        steamwrite.swap(sub)
    for f in plan.files:
        os.utime(plan.folder / f.name, (f.mtime, f.mtime))
    safety.fsync_dir(plan.folder)


def _can_forward(ctx: OpContext, op: _Open) -> bool:
    """Forward is recommended for a torn op when its source and preserved copies open."""
    try:
        for wt in op.targets:
            _rederive(ctx, wt)
            for loc in wt.preserved:
                ctx.locator.open(loc.vid, loc)
    except Exception:  # noqa: BLE001 - then going back is the safer recommendation
        return False
    return True


# --- listing ---------------------------------------------------------------------------------


def _unusable(rec: opjournal.OpRecord, problem: str, choices: tuple[str, ...],
              then: str = "") -> RecoveryItem:
    text = " ".join(filter(None, (TEXTS["unusable"].format(what=_subject(rec),
                                                            labels=_labels(rec), problem=problem),
                                  then)))
    return RecoveryItem(rec.op_id, rec.kind, tuple(_target_labels(rec)), "unusable",
                        "leave" if choices else "none", choices, text, _local(rec.started))


def _item(rec: opjournal.OpRecord, state: str, recommended: str,
          choices: tuple[str, ...]) -> RecoveryItem:
    return RecoveryItem(rec.op_id, rec.kind, tuple(_target_labels(rec)), state,  # type: ignore[arg-type]
                        recommended, choices,
                        TEXTS[state].format(what=_subject(rec), labels=_labels(rec)),  # type: ignore[arg-type]
                        _local(rec.started))


def _missing_vaults(ctx: OpContext) -> list[RecoveryItem]:
    """Markers of ops whose vault is not this one: one that cannot be reached (a removed
    drive), or one that is there and still holds the op open (an app wrote through it while
    the chosen vault could not be reached, review R7-3). Only that vault can settle them."""
    out = []
    for marker in opjournal.list_markers(ctx.host):
        if marker.vault_id == ctx.store.vault_id:
            continue
        labels = ", ".join(marker.labels) or "a live slot"
        organizer = Path(marker.vault_root) / "organizer"
        if organizer.is_dir() and _vault_id_at(organizer) not in (None, marker.vault_id):
            organizer = None            # another vault stands there now (R27-7): it is gone
        if organizer is not None and organizer.is_dir():
            if _writing_now(Path(marker.vault_root)):
                continue                # a write running through it now is not interrupted
            try:
                rec = opjournal.fold(opjournal.read_events(organizer / opjournal.OPS)).get(
                    marker.op_id)
            except (OSError, ValueError, KeyError):
                rec = None              # it cannot be read here: told, never taken as settled
            if rec is not None and not rec.open:
                continue                # settled there; that vault drops its own marker
            text = TEXTS["vault_elsewhere"].format(labels=labels)
        else:
            text = TEXTS["vault_missing"].format(what=_subject(None), labels=labels)
        out.append(RecoveryItem(marker.op_id, "", marker.labels, "vault_missing", "none", (),
                                text, _local(marker.utc)))
    return out


def _vault_id_at(organizer: Path) -> str | None:
    """The id of the vault whose organizer folder is ``organizer``; None when it cannot be
    read (then it is taken for the marker's)."""
    try:
        doc = json.loads((organizer / "organizer.json").read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return None
    found = doc.get("vault_id") if isinstance(doc, dict) else None
    return found if isinstance(found, str) else None


def _writing_now(vault_root: Path) -> bool:
    """Whether a write runs through the vault at ``vault_root`` right now (its live-op lock
    is held; review R26-5)."""
    try:
        with safety.exclusive_lock(liveop_lock_path(vault_root), timeout=0.05):
            return False
    except (safety.LockTimeout, RuntimeError):     # held elsewhere, or by this thread
        return True
    except OSError:
        return False


def _drop_stale_markers(ctx: OpContext) -> None:
    """A marker of this vault whose op is closed is left over from a crash after ``done``."""
    ops = opjournal.read_ops(ctx)
    for marker in opjournal.list_markers(ctx.host):
        rec = ops.get(marker.op_id)
        if marker.vault_id == ctx.store.vault_id and rec is not None and not rec.open:
            opjournal.remove_marker(ctx, marker.op_id)


def _labels(rec: opjournal.OpRecord) -> str:
    return ", ".join(_target_labels(rec)) or "a live slot"


def _target_labels(rec: opjournal.OpRecord) -> list[str]:
    return [slot_label(t.platform, t.slot, account_key=t.account_key) for t in rec.targets]


def _local(utc: str) -> str:
    try:
        moment = datetime.strptime(utc[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return utc
    return moment.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def _sha_of(path: Path) -> str | None:
    state = steamwrite.file_state(path)
    return state.sha256 if state else None
