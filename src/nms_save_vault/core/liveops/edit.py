"""An edit of a live save: its content changed, then placed like any other version.

The save the game loads from a slot is read, the edits are made and proven
(:func:`saveedit.rebuild`), and the result is kept in the vault first, as a one-slot extract
labelled "edited by <app>: <what>" (GGF, 2026-11-08: an existing entry kind, so every NMS Save
Vault release can read the vault). The slot's other member goes into that extract as it is.
The plan is then an ordinary place of that extract into the same slot: the same preserve,
snapshot, journal, validation, rollback and undo as every live write. The plan names the
edited version as made by the operation (``PlacePlan.made``), so the records say who made it.

Nothing is kept in the vault for an edit that could not be written now (the game running, an
interrupted operation waiting, a vault that cannot be written); a plan the planner blocks for
another reason (no room in the vault) leaves its edited version there, which is harmless.

Steam and Xbox (Game Pass) saves alike (GGF 2026-12-01). An Xbox edit is kept as the slot's
two records (``Slot<N>Auto`` / ``Slot<N>Manual``, data and meta, as the game's second copy
``xgs`` holds them) and written like any Xbox version: one new containers.index, the xgs copy
mirrored. Several slots change together only on one platform: a change across Steam and Xbox
is refused.
"""
from __future__ import annotations

import dataclasses
import hashlib
import shutil
import tempfile
from collections.abc import Iterable, Sequence
from pathlib import Path

from .. import gameversion, meta, msstore, slotmap
from ..organizer.locator import Location
from ..organizer.model import LiveTarget, StoreRef, store_of
from ..saveedit import EditRefused, rebuild
from ..savepatch import Edit
from ..store import CaptureScope
from .context import OpContext
from .model import PairSource, PlacePlan
from .planner import (SourceUnreadable, _plan, _plan_warnings, _slot_warnings, classify,
                      durable, game_warning, load_source, plan_place, recovery_pending,
                      vault_problem)
from .slots import read_account
from .steamwrite import file_names
from .targets import resolve_account, resolve_target

__all__ = ["EditRefused", "plan_edit", "plan_edits"]


def _sha256_text(value: object) -> str:
    """``value`` as a SHA-256 in lower-case hex; ValueError for anything else."""
    if not isinstance(value, str) or len(value) != 64 or any(
            c not in "0123456789abcdefABCDEF" for c in value):
        raise ValueError("expected must be a SHA-256 in hex (64 characters)")
    return value.lower()


def plan_edit(ctx: OpContext, target: LiveTarget, edits: Iterable[Edit], *,
              what: str, expected: str | None = None) -> PlacePlan:
    """The plan to put the save in ``target`` back with ``edits`` made. ``what`` says what the
    edit does, for the vault's label ("rename ship 'Ark'"). Run it with ``execute`` as any
    plan. The edited version is in the vault before this returns. Raises
    :class:`EditRefused` (also when the edit could not be written now: the game running, an
    interrupted operation waiting) and ``savepatch.PatchRefused``."""
    _gates(ctx, [target])
    source, new_vid, base = _stage(ctx, target, edits, what, expected)
    plan = plan_place(ctx, source, target)
    _still(ctx, target, base)
    return _no_twin(dataclasses.replace(plan, made=(new_vid,)))


def _still(ctx: OpContext, target: LiveTarget, base: dict) -> None:
    """The slot still holds ``base`` (each member's version as the edit was staged): the save
    the edit was made from, and the other member, which is written back as it was. Making
    the edit takes a while (a big save is compressed in pure Python); a save placed in the
    slot meanwhile (by NMS Save Vault, a sync) would else be replaced."""
    now = read_account(ctx, resolve_account(ctx, target.ref)).slots[target.slot]
    if {m.position: m.vid for m in now.present} != base:
        raise EditRefused(f"{resolve_target(ctx, target).label} changed while the edit was "
                          f"made (the game or another app saved it); read it again and make "
                          f"the change again")


#: What a placement says that an edit, which changes a slot's own save where it is, does not:
#: no second copy of its playthrough (TWIN_LIVE), nothing taken out of the slot (the pin and
#: expedition notes), and the slot's other save written back as it is (STALE_SOURCE_MIXED;
#: MIXED_SLOT says the slot holds two playthroughs).
_NOT_FOR_EDITS = frozenset({"TWIN_LIVE", "PINNED", "EXPEDITION_ACTIVE", "EXPEDITION_SOURCE",
                            "STALE_SOURCE_MIXED"})


def _no_twin(plan: PlacePlan) -> PlacePlan:
    """The plan of an edit without what only a placement says (:data:`_NOT_FOR_EDITS`)."""
    return dataclasses.replace(
        plan, warnings=tuple(w for w in plan.warnings if w.code not in _NOT_FOR_EDITS),
        confirmations=plan.confirmations - _NOT_FOR_EDITS)


def plan_edits(ctx: OpContext, edits: Sequence[tuple[LiveTarget, Iterable[Edit], str | None]],
               *, what: str, slot_whats: Sequence[str] | None = None) -> PlacePlan:
    """The plan to edit several slots as one operation (a move between two saves takes
    from one and puts into the other): ``edits`` holds (slot, its edits, the SHA-256 of the
    version they were made from or None). Each edited version is in the vault before this
    returns; then all are written together, rolled back together when one fails, and undone
    together. ``slot_whats``: what each slot's edited version is labelled with in the vault
    (default ``what`` for all). Raises as :func:`plan_edit` does, and ``EditRefused`` for a
    slot named twice."""
    targets = [t for t, _e, _x in edits]
    if not targets:
        raise EditRefused("nothing to edit")
    whats = [what] * len(targets) if slot_whats is None else (
        [] if isinstance(slot_whats, str) else list(slot_whats))
    if len(whats) != len(targets) or not all(isinstance(w, str) for w in whats):
        raise EditRefused("slot_whats needs one text for each slot")
    if len({(t.platform, t.account_key, t.slot, t.instance) for t in targets}) != len(targets):
        raise EditRefused("a slot is named twice")
    _gates(ctx, targets)
    staged = [(t, _stage(ctx, t, e, w, x)) for (t, e, x), w in zip(edits, whats)]
    parts, warnings, labels = [], [], []
    for target, (source, _vid, base) in staged:
        _still(ctx, target, base)
        rt = resolve_target(ctx, target)
        now = read_account(ctx, resolve_account(ctx, target.ref))
        slot = now.slots[target.slot]
        try:
            src = load_source(ctx, source)
        except SourceUnreadable:
            raise EditRefused(f"{rt.label}: the edited version cannot be read back") from None
        kind = classify(src, slot)
        warnings += _plan_warnings(ctx, src, target.ref, now)
        warnings += _slot_warnings(ctx, src, now, slot, kind, rt.label,
                                   {m.vid: durable(ctx, m.vid) for m in slot.present})
        parts.append((rt, now, slot, src, source))
        labels.append(rt.label)
    plan = _plan(ctx, "place", parts, warnings, f"Change {' and '.join(labels)} together",
                 source=None)
    return _no_twin(dataclasses.replace(plan, made=tuple(vid for _t, (_s, vid, _b) in staged)))


def _gates(ctx: OpContext, targets: list[LiveTarget]) -> None:
    for target in targets:
        if target.platform not in ("steam", "xbox"):
            raise EditRefused(f"{target.platform} saves cannot be edited")
    if len({t.platform for t in targets}) > 1:
        raise EditRefused("saves on Steam and Xbox are not changed together")
    if ctx.versions is None:
        raise EditRefused("the vault has not been upgraded yet: open it once in NMS Save "
                          "Vault and upgrade it (Tools > Vault upgrade) first")
    for target in targets:
        resolve_target(ctx, target)
    for gate in (vault_problem(ctx), game_warning(ctx),
                 recovery_pending(ctx, [t.ref for t in targets])):
        if gate is not None and gate.severity == "block":
            raise EditRefused(gate.text)


def _stage(ctx: OpContext, target: LiveTarget, edits: Iterable[Edit], what: str,
           expected: str | None, *, alone: bool = False,
           meta_hook=None) -> tuple[PairSource, str, dict]:
    """The slot's save with ``edits`` made, kept in the vault as a one-slot extract: the pair
    to place, the edited version's id, and each member's version as it was staged.
    ``alone``: the extract holds the edited save only, not the slot's other member (a
    duplicate: the other carries the original's identity). ``meta_hook(plain) -> plain``
    changes the rebuilt meta before it is encrypted (Steam only)."""
    rt = resolve_target(ctx, target)
    account = resolve_account(ctx, target.ref)
    now = read_account(ctx, account).slots[target.slot]
    if now.newer is None or now.member(now.newer) is None:
        raise EditRefused(f"{rt.label} holds no save to edit")
    loaded = now.member(now.newer)
    if not loaded.valid:
        raise EditRefused(f"{rt.label}: the save the game loads cannot be read")
    if target.platform == "xbox":
        if meta_hook is not None:
            raise EditRefused("this change is made to Steam saves only")
        entry, new_vid = _stage_xbox(ctx, target, rt, now, loaded, edits, what, expected, alone)
    else:
        entry, new_vid = _stage_steam(ctx, target, rt, now, loaded, edits, what, expected, alone,
                                      meta_hook)
    pair = {} if alone else {m.position: m.vid for m in now.present}
    pair[loaded.position] = new_vid
    source = PairSource(pair.get("A"), pair.get("B"), loaded.position,
                        Location(new_vid, "store", StoreRef(entry.id), target.slot,
                                 loaded.position, target.platform, True))
    return source, new_vid, {m.position: m.vid for m in now.present}


def _checked(rt, loaded, data: bytes, expected: str | None) -> None:
    """The bytes read are the version the scan saw, and the one the app read (``expected``)."""
    if hashlib.sha256(data).hexdigest() != loaded.vid:
        raise EditRefused(f"{rt.label} changed while it was read; try again")
    if expected is not None and loaded.vid != _sha256_text(expected):
        # the edits name places in the version the app read; in another they mean other things
        raise EditRefused(f"{rt.label} changed since it was read (the game or another app "
                          f"saved it); read it again and make the change again")


def _edited(ctx: OpContext, target: LiveTarget, loaded, platform: str, data: bytes,
            meta_bytes: bytes, edits: Iterable[Edit]):
    out = rebuild(platform, data, meta_bytes, edits,
                  guard=gameversion.guard_for(target.platform, target.account_key))
    new_vid = hashlib.sha256(out.data).hexdigest()
    if new_vid == loaded.vid:
        raise EditRefused("the edits change nothing")
    return out, new_vid


def _keep(ctx: OpContext, target: LiveTarget, loaded, stage: Path, what: str):
    """The staged folder kept in the vault as the edit's one-slot extract."""
    return ctx.versions.add_from_folder(
        stage, kind="extract", label=f"edited by {ctx.app().split(' ')[0]}: {what}"[:120],
        source={"type": "folder", "name": "edit",       # "store": names the id (extract-gog-)
                "store": store_of(target.platform, target.account_key)},
        scope=CaptureScope(slots=(target.slot,)),
        origin={"made_by": ctx.app(), "edit_of": loaded.vid, "what": what[:200]},
        reason="edit")


def _stage_xbox(ctx: OpContext, target: LiveTarget, rt, now, loaded, edits: Iterable[Edit],
                what: str, expected: str | None, alone: bool):
    """The Xbox edit kept as the slot's records, laid out as the game's xgs copy holds them
    (``<identifier>/data`` and ``/meta``, the meta as stored: Xbox metas are not encrypted)."""
    view = msstore.scan(rt.folder).slots[target.slot]
    members = {mv.label: mv for mv in view.present_members}
    mv = members.get(loaded.position)
    if mv is None:
        raise EditRefused(f"{rt.label} changed while it was read; try again")
    data = Path(mv.data_path).read_bytes()
    _checked(rt, loaded, data, expected)
    out, new_vid = _edited(ctx, target, loaded, "xbox", data, Path(mv.meta_path).read_bytes(),
                           edits)
    stage = Path(tempfile.mkdtemp(prefix="nmsvault-edit-"))
    try:
        folder = stage / "xgs" / "edit"         # an xgs account folder, as the store reads one
        for member in now.present:
            if member.position != loaded.position and alone:
                continue
            ident = folder / f"Slot{target.slot}{'Auto' if member.position == 'A' else 'Manual'}"
            ident.mkdir(parents=True)
            if member.position == loaded.position:
                (ident / "data").write_bytes(out.data)
                (ident / "meta").write_bytes(out.meta)
            else:
                other = members.get(member.position)
                if other is None or hashlib.sha256(
                        Path(other.data_path).read_bytes()).hexdigest() != member.vid:
                    raise EditRefused(f"{rt.label} changed while it was read; try again")
                shutil.copyfile(other.data_path, ident / "data")
                shutil.copyfile(other.meta_path, ident / "meta")
        entry = _keep(ctx, target, loaded, folder, what)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return entry, new_vid


def _stage_steam(ctx: OpContext, target: LiveTarget, rt, now, loaded, edits: Iterable[Edit],
                 what: str, expected: str | None, alone: bool, meta_hook):
    data_name, meta_name = file_names(target.slot, loaded.position)
    data = (rt.folder / data_name).read_bytes()
    _checked(rt, loaded, data, expected)
    ordinal = slotmap.storage_ordinal(slotmap.file_no(target.slot,
                                                      slotmap.member_index(loaded.position)))
    blob = (rt.folder / meta_name).read_bytes()
    # Only a meta keyed for this slot is known to be this save's: one keyed for another slot
    # was moved here by hand, perhaps from another save, and the game does not read it.
    if not meta.is_valid_for(blob, ordinal):
        raise EditRefused(f"{rt.label}: its files were made for another slot (moved by "
                          "hand?), so it is not changed")
    out, new_vid = _edited(ctx, target, loaded, "steam", data, meta.decrypt(blob, ordinal), edits)
    plain = out.meta if meta_hook is None else meta_hook(out.meta)

    stage = Path(tempfile.mkdtemp(prefix="nmsvault-edit-"))
    try:
        for member in now.present:
            names = file_names(target.slot, member.position)
            if member.position == loaded.position:
                (stage / names[0]).write_bytes(out.data)
                (stage / names[1]).write_bytes(meta.encrypt(plain, ordinal))
            elif alone:
                continue
            else:
                for name in names:
                    shutil.copyfile(rt.folder / name, stage / name)
        entry = _keep(ctx, target, loaded, stage, what)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return entry, new_vid
