"""liveops.edit on Xbox and Game Pass (GGF 2026-12-01, NMS Savecraft's request): an edit of a
live Xbox save is kept in the vault and placed like any Xbox version - one new containers.index,
the game's second copy (xgs) mirrored, rolled back and undone exactly. Several Xbox slots
change together through one index; a change across Steam and Xbox is refused."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from nms_save_vault.core import msstore, savejson
from nms_save_vault.core.hashname import key as K
from nms_save_vault.core.liveops import FaultInjector, plan_undo
from nms_save_vault.core.liveops.duplicate import plan_duplicate
from nms_save_vault.core.liveops.edit import EditRefused, plan_edit, plan_edits
from nms_save_vault.core.liveops.execute import execute
from nms_save_vault.core.organizer.model import LiveRef
from nms_save_vault.core.savepatch import AddMember

from .liveops_support import STEAM_ACCOUNT, T0, XBOX_ACCOUNT, live_source, steam_world

XBOX = LiveRef("xbox", XBOX_ACCOUNT)
STEAM = LiveRef("steam", STEAM_ACCOUNT)
UNITS = [AddMember((), "Units", b"4242")]


def _body(name: str, tag: str) -> str:
    return '{"' + K("SaveName") + f'":"{name}","m":"{tag}"}}\x00'


def xbox_world(tmp_path, make_wgs_account):
    world = steam_world(tmp_path)
    acct = make_wgs_account(tmp_path / "SystemAppData", [
        ("AccountData", '{"acct":1}', "", "", 0, T0 + 0.5),
        ("Slot1Auto", _body("Xmain", "x1a"), "Xmain", "", 600, T0 + 10.5),
        ("Slot1Manual", _body("Xmain", "x1m"), "Xmain", "", 500, T0 + 5.5),
        ("Slot2Auto", _body("Xtwo", "x2a"), "Xtwo", "", 300, T0 + 20.5)])
    (acct.parent.parent / "xgs" / acct.name).mkdir(parents=True)
    msstore.mirror_xgs(acct)
    os.utime(acct / "containers.index", (T0, T0))
    world.sources.append(live_source(acct, platform_name="xbox"))
    world.refresh()
    return world, acct


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _contents(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): _sha(p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file()}


def _meaning(acct: Path) -> dict:
    """Each record's data and meta (blob names change on every write) and the xgs copy."""
    out = {}
    for c in msstore.parse_containers_index(acct)[1]:
        out[c.identifier] = (_sha(c.data_file.read_bytes()), _sha(c.meta_file.read_bytes()))
    twin = acct.parent.parent / "xgs" / acct.name
    for p in sorted(twin.rglob("*")):
        if p.is_file():
            out["xgs/" + p.relative_to(twin).as_posix()] = _sha(p.read_bytes())
    return out


def _units(acct: Path, slot: int):
    view = msstore.scan(acct).slots[slot]
    return savejson.decode_save(Path(view.newest.data_path).read_bytes()).root.get(K("Units"))


def test_an_xbox_edit_goes_live_mirrored_and_undoes(tmp_path, make_wgs_account):
    world, acct = xbox_world(tmp_path, make_wgs_account)
    before = _meaning(acct)
    plan = plan_edit(world.ctx, XBOX.target(1), UNITS, what="add units")
    outcome = execute(world.ctx, plan, plan.confirmations)
    assert outcome.status == "done", outcome
    assert _units(acct, 1) == 4242
    view = msstore.scan(acct).slots[1]
    assert view.newest.label == "A" and _sha(Path(view.a.data_path).read_bytes()) == plan.made[0]
    twin = acct.parent.parent / "xgs" / acct.name
    assert (twin / "Slot1Auto" / "data").read_bytes() == Path(view.a.data_path).read_bytes()
    assert (twin / "Slot1Auto" / "meta").read_bytes() == Path(view.a.meta_path).read_bytes()
    assert _meaning(acct)["Slot2Auto"] == before["Slot2Auto"]          # only slot 1 changed
    staged = [e for e in world.ctx.versions.entries() if e.reason == "edit"]
    assert len(staged) == 1 and staged[0].kind == "extract" and staged[0].id.startswith(
        "extract-xbox-")
    assert plan.made[0] in {m.vid for m in staged[0].members}

    world.refresh()
    undo = plan_undo(world.ctx, outcome.op_id)
    assert execute(world.ctx, undo, undo.confirmations).status == "done"
    after = _meaning(acct)
    for ident in ("Slot1Auto", "Slot1Manual"):       # the saves back byte for byte
        assert after[ident][0] == before[ident][0]
    assert after["xgs/Slot1Auto/data"] == before["xgs/Slot1Auto/data"]


def test_two_xbox_saves_change_together_and_undo_together(tmp_path, make_wgs_account):
    world, acct = xbox_world(tmp_path, make_wgs_account)
    before = _meaning(acct)
    plan = plan_edits(world.ctx, [(XBOX.target(1), UNITS, None), (XBOX.target(2), UNITS, None)],
                      what="move units")
    outcome = execute(world.ctx, plan, plan.confirmations)
    assert outcome.status == "done", outcome
    assert (_units(acct, 1), _units(acct, 2)) == (4242, 4242)
    world.refresh()
    undo = plan_undo(world.ctx, outcome.op_id)
    assert execute(world.ctx, undo, undo.confirmations).status == "done"
    after = _meaning(acct)
    assert {i: after[i][0] for i in ("Slot1Auto", "Slot1Manual", "Slot2Auto")} == {
        i: before[i][0] for i in ("Slot1Auto", "Slot1Manual", "Slot2Auto")}


def test_a_failed_xbox_edit_puts_everything_back(tmp_path, make_wgs_account):
    world, acct = xbox_world(tmp_path, make_wgs_account)
    root = tmp_path / "SystemAppData"
    before = _contents(root)

    def corrupt():                       # the new blob the index now names goes bad
        Path(msstore.scan(acct).slots[1].a.data_path).write_bytes(b"not the save")

    plan = plan_edit(world.ctx, XBOX.target(1), UNITS, what="add units")
    world.ctx.faults = FaultInjector(actions={"after_index": corrupt})
    outcome = execute(world.ctx, plan, plan.confirmations)
    assert outcome.status == "rolled_back", outcome
    assert _contents(root) == before


def test_an_xbox_edit_with_a_second_copy_that_differs_writes_nothing(tmp_path,
                                                                     make_wgs_account):
    world, acct = xbox_world(tmp_path, make_wgs_account)
    twin = acct.parent.parent / "xgs" / acct.name
    (twin / "Slot1Auto" / "data").write_bytes(b"the game's other copy")
    root = tmp_path / "SystemAppData"
    before = _contents(root)
    plan = plan_edit(world.ctx, XBOX.target(1), UNITS, what="add units")
    outcome = execute(world.ctx, plan, plan.confirmations)
    assert outcome.status != "done" and outcome.code == "XGS_MISMATCH", outcome
    assert _contents(root) == before


def test_a_change_across_steam_and_xbox_is_refused(tmp_path, make_wgs_account):
    world, _acct = xbox_world(tmp_path, make_wgs_account)
    with pytest.raises(EditRefused, match="Steam and Xbox"):
        plan_edits(world.ctx, [(STEAM.target(1), UNITS, None), (XBOX.target(1), UNITS, None)],
                   what="move units")


def test_an_xbox_save_is_still_not_duplicated(tmp_path, make_wgs_account):
    """A duplicate writes a new playthrough id into the meta: Steam's layout only."""
    world, _acct = xbox_world(tmp_path, make_wgs_account)
    with pytest.raises(EditRefused, match="Steam"):
        plan_duplicate(world.ctx, XBOX.target(1), XBOX.target(5), what="copy")
