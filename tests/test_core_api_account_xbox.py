"""Unlocks written to an Xbox (Game Pass) account's data (GGF 2026-12-02, NMS Savecraft's
request): read, added, kept in step with the game's second copy (xgs), undone, rolled back on
a failure and settled after a crash, as on Steam. The account data is one bare LZ4 block
whose meta (360 bytes) gives its size at 0x10; only that changes in the meta. Made-up account
data only."""
from __future__ import annotations

import hashlib
import os
import struct
import time
from pathlib import Path

import pytest

from nms_save_vault.core import api, lz4_block, msstore, testing
from nms_save_vault.core.liveops import FaultInjector, SimulatedCrash, account
from nms_save_vault.core.liveops.recovery import pending_recovery, take_settled

from .test_core_api_write import _session, savecraft, world  # noqa: F401 - fixtures

LISTS = {"UnlockedTitles": ["^T_A"], "UnlockedSpecials": [], "UnlockedSeasonRewards": [],
         "UnlockedTwitchRewards": [], "UnlockedPlatformRewards": []}


def xbox(world, *, account_data: bool = True) -> Path:
    root = world.tmp / "SystemAppData"
    acct = testing.write_xbox_save(root, 1, {"PlayerStateData": {"Units": 1}}, name="X",
                                   xgs=True)
    if account_data:
        acct = testing.write_xbox_account(root, {"Version": 4235, "UserSettingsData": LISTS},
                                          xgs=True)
    return acct


def record(acct: Path):
    return next(c for c in msstore.parse_containers_index(acct)[1]
                if c.identifier == "AccountData")


def twin_files(acct: Path) -> tuple[bytes, bytes]:
    d = acct.parent.parent / "xgs" / acct.name / "AccountData"
    return (d / "data").read_bytes(), (d / "meta").read_bytes()


def contents(acct: Path) -> dict:
    root = acct.parent.parent
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def titles(acct: Path) -> list:
    return api.get(api.read_account(acct), "UserSettingsData", "UnlockedTitles")


def _unlock(world, acct, faults=None):
    session = _session(world, acct)
    plan = session.plan_unlock(acct, {"UnlockedTitles": ["^T_NEW"]}, what="unlock a title")
    assert not plan.blocked, plan.blocked
    if faults is None:
        return session, session.write_account(plan, plan.confirmations)
    ctx = session._now()
    ctx.faults = faults
    return session, account.write_unlock(ctx, plan._plan, plan.confirmations)


def test_the_xbox_account_data_is_read(world):
    acct = xbox(world)
    assert titles(acct) == ["^T_A"]
    data = record(acct).data_file.read_bytes()
    assert data[:1] != b"{" and not lz4_block.is_chunked(data)        # one bare block


def test_unlocks_go_into_the_xbox_account_data_and_its_second_copy(world):
    acct = xbox(world)
    old_meta = record(acct).meta_file.read_bytes()
    _session_, done = _unlock(world, acct)
    assert done.status == "done", done.text
    assert titles(acct) == ["^T_A", "^T_NEW"]
    rec = record(acct)
    data, new_meta = rec.data_file.read_bytes(), rec.meta_file.read_bytes()
    assert data[:1] != b"{" and not lz4_block.is_chunked(data)
    raw = lz4_block.decompress_block(data, struct.unpack_from("<I", new_meta, 0x10)[0])
    assert raw.endswith(b"}\x00") and raw.count(b"\x00") == 1
    changed = {i - i % 4 for i in range(len(old_meta)) if old_meta[i] != new_meta[i]}
    assert changed == {0x10}                                  # the size, nothing else
    assert twin_files(acct) == (data, new_meta)
    # uploaded at the next launch: Modified (a record never uploaded stays Created)
    assert rec.sync_state in (msstore.BLOB_SYNC_MODIFIED, msstore.BLOB_SYNC_CREATED)


def test_an_xbox_unlock_is_undone(world):
    """Planned at once: the app's own index write is not Xbox syncing."""
    acct = xbox(world)
    old_meta = record(acct).meta_file.read_bytes()
    session, done = _unlock(world, acct)
    undo = session.plan_unlock_undo(done.op_id)
    assert not undo.blocked and undo.removes == (("UnlockedTitles", "^T_NEW"),)
    assert session.write_account(undo, undo.confirmations).status == "done"
    assert titles(acct) == ["^T_A"]
    assert record(acct).meta_file.read_bytes() == old_meta
    assert twin_files(acct)[1] == old_meta


def test_a_failed_xbox_unlock_puts_everything_back(world):
    acct = xbox(world)
    before = contents(acct)

    def corrupt():                       # the new blob the index now names goes bad
        record(acct).data_file.write_bytes(b"not the account data")

    _s, out = _unlock(world, acct, FaultInjector(actions={"after_index": corrupt}))
    assert out.status == "rolled_back", out
    assert contents(acct) == before


def test_an_xbox_unlock_cut_off_after_the_index_is_finished_at_the_next_start(world):
    acct = xbox(world)
    with pytest.raises(SimulatedCrash):
        _unlock(world, acct, FaultInjector({"after_index"}))
    ctx = _session(world, acct)._now()
    assert pending_recovery(ctx) == []
    assert take_settled(ctx)                                   # said, not done in silence
    assert titles(acct) == ["^T_A", "^T_NEW"]
    rec = record(acct)
    assert twin_files(acct) == (rec.data_file.read_bytes(), rec.meta_file.read_bytes())


def test_an_xbox_unlock_cut_off_before_the_index_leaves_nothing_behind(world):
    acct = xbox(world)
    before = contents(acct)
    with pytest.raises(SimulatedCrash):
        _unlock(world, acct, FaultInjector({"before_index"}))
    ctx = _session(world, acct)._now()
    assert pending_recovery(ctx) == []
    assert take_settled(ctx)
    assert contents(acct) == before and titles(acct) == ["^T_A"]


def test_an_xbox_unlock_waits_while_xbox_syncs(world):
    acct = xbox(world)
    now = time.time()
    os.utime(acct / "containers.index", (now, now))           # someone else wrote it just now
    plan = _session(world, acct).plan_unlock(acct, {"UnlockedTitles": ["^T_NEW"]}, what="x")
    assert [b.code for b in plan.blocked] == ["XBOX_SYNC_BUSY"]


def test_an_xbox_account_without_account_data_is_not_written(world):
    acct = xbox(world, account_data=False)
    assert api.read_account(acct) is None
    plan = _session(world, acct).plan_unlock(acct, {"UnlockedTitles": ["^T_NEW"]}, what="x")
    assert [b.code for b in plan.blocked] == ["NO_ACCOUNT_DATA"]
