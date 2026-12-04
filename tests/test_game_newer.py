"""The game-version guard (D5), as the owner set it on 2026-12-04: every write changes only a
small part of a save and copies the rest as it is, so a save from a game version this app was
not tested with - older than 7.00 (BaseVersion 4222) or newer than the newest it knows - is
written with a warning, not refused. Refused still: a save going into a game that may be too
old to load it (one game's newer save into another game whose known version is older), and a
meta format newer than the app knows (its layout is not known). Synthetic metas with a bumped
BaseVersion / meta format."""
from __future__ import annotations

import pytest

from nms_save_vault.core import gameversion, formats
from nms_save_vault.core import store as vstore
from nms_save_vault.core.liveops import PairSource, execute
from nms_save_vault.core.liveops.planner import (
    eviction_picker, plan_keep, plan_place, plan_promote, plan_swap)
from nms_save_vault.core.liveops.panic import plan_panic_restore
from nms_save_vault.core.organizer.locator import Location
from nms_save_vault.core.organizer.model import LiveRef, StoreRef

from .conftest import steam_save
from .liveops_support import STEAM_ACCOUNT, STEAM_ACCOUNT_2, T0, steam_world

LIVE = LiveRef("steam", STEAM_ACCOUNT)
OTHER = LiveRef("steam", STEAM_ACCOUNT_2)
KNOWN_BV = gameversion.KNOWN["steam"].base_version
NEWER_BV = KNOWN_BV + 1
NEWER_ID = 0x4E45574552000001
FORMAT_TEXT = ("This save was written by a newer game version than this app knows. "
               "Update the app before moving it.")


@pytest.fixture
def world(tmp_path):
    return steam_world(tmp_path)


def _in_vault(world, base_version: int) -> PairSource:
    """A save of ``base_version``, held by a vault backup of the other Steam account (slot 7)."""
    steam_save(world.other, 7, 0, "FromTheFuture", 500, NEWER_ID, T0 + 900, extra="future",
               base_version=base_version)
    store = vstore.open_store(world.vault_root, live_roots=[world.live, world.other])
    entry = store.add_from_live(world.other, platform="steam", account_key=world.other.name,
                                kind="full", label="future backup", scope=vstore.CaptureScope())
    world.refresh()
    member = store.entry(entry.id).member(7, "A")
    return PairSource(member.vid, None, "A", Location(member.vid, "store", StoreRef(entry.id), 7,
                                                      "A", "steam", True))


def codes(items) -> set[str]:
    return {w.code for w in items}


def test_the_known_format_is_recorded_per_platform_with_the_container_kind():
    for platform in ("steam", "xbox", gameversion.GOG):
        known = gameversion.KNOWN[platform]
        assert known.meta_format == formats.META_FORMAT_4 and known.base_version >= 4228
        assert known.containers
    assert not gameversion.newer("steam", formats.META_FORMAT_4, KNOWN_BV)
    assert gameversion.newer("steam", formats.META_FORMAT_4, KNOWN_BV + 1)
    assert gameversion.newer("steam", formats.META_FORMAT_4 + 1, 0)
    assert not gameversion.newer("unknown-platform", 9999, 9999)


def test_the_status_of_a_version_says_known_older_newer_or_unsupported():
    """7.00 is BaseVersion 4222 (6.45.1 was 4221: F:/NMS-Unpack builds/releases.json)."""
    assert gameversion.OLDEST == 4222
    status = gameversion.status
    assert status("steam", formats.META_FORMAT_4, 4222) == "known"
    assert status("steam", formats.META_FORMAT_4, KNOWN_BV) == "known"
    assert status("steam", formats.META_FORMAT_4, 4221) == "older"
    assert status("steam", formats.META_FORMAT_3, 4100) == "older"
    assert status("steam", formats.META_FORMAT_4, KNOWN_BV + 1) == "newer"
    assert status("steam", formats.META_FORMAT_4 + 1, KNOWN_BV) == "unsupported"
    assert status("steam", formats.META_FORMAT_4 + 1, 0) == "unsupported"


def test_xbox_knows_7_16_s_saves():
    """The Xbox app updated to 7.16.0.0 on 2026-12-03; the owner's Xbox saves from it are
    BaseVersion 4236, meta format 2004, and decode (the rule: an Xbox save from the new game
    that decodes, DESIGN.md)."""
    assert gameversion.KNOWN["xbox"].base_version == 4236
    assert gameversion.status("xbox", formats.META_FORMAT_4, 4236) == "known"


def test_steam_and_gog_know_7_16_s_saves():
    for platform in ("steam", gameversion.GOG):
        assert gameversion.status(platform, formats.META_FORMAT_4, 4236) == "known"
        assert gameversion.status(platform, formats.META_FORMAT_4, 4237) == "newer"


def test_a_newer_save_is_placed_with_a_warning_and_copied_as_it_is(world):
    source = _in_vault(world, NEWER_BV)
    plan = plan_place(world.ctx, source, LIVE.target(4))
    assert not plan.blocked
    (warn,) = [w for w in plan.warnings if w.code == "UNTESTED_NEWER"]
    assert warn.severity == "warn" and "newer version of No Man's Sky" in warn.text
    assert "UNTESTED_NEWER" not in plan.confirmations
    outcome = execute(world.ctx, plan, plan.confirmations)
    assert outcome.status == "done"
    kept = (world.other / "save13.hg").read_bytes()            # the other account's slot 7 A
    assert (world.live / "save7.hg").read_bytes() == kept        # into slot 4 A, byte for byte


def test_a_save_older_than_7_00_is_placed_with_a_warning(world):
    plan = plan_place(world.ctx, _in_vault(world, 4221), LIVE.target(4))
    assert not plan.blocked
    (warn,) = [w for w in plan.warnings if w.code == "UNTESTED_OLDER"]
    assert warn.severity == "warn" and "7.00" in warn.text


def test_a_save_of_a_tested_version_carries_no_version_warning(world):
    for bv in (4222, KNOWN_BV):
        plan = plan_place(world.ctx, _in_vault(world, bv), LIVE.target(4))
        assert not codes(plan.warnings) & {"UNTESTED_NEWER", "UNTESTED_OLDER", "GAME_TOO_OLD"}
        assert not plan.blocked


def test_the_picker_offers_every_slot_for_a_newer_source(world):
    picker = eviction_picker(world.ctx, _in_vault(world, NEWER_BV))
    assert "UNTESTED_NEWER" in codes(picker.warnings)
    assert not any(c.blocked in ("GAME_NEWER", "GAME_TOO_OLD") for c in picker.candidates)


def test_a_newer_save_in_the_slot_can_be_replaced_it_is_kept_in_the_vault(world):
    steam_save(world.live, 1, 0, "Main", 7200, 0xDD5AFE0001AAAA01, T0 + 100,
               extra="main-a" + world.live.name, base_version=NEWER_BV)
    world.refresh()
    plan = plan_place(world.ctx, world.polestar(), LIVE.target(1))
    assert not codes(plan.blocked) & {"GAME_NEWER", "GAME_TOO_OLD"}


def test_swap_and_promote_of_a_newer_save_warn(world):
    steam_save(world.live, 2, 0, "Second", 600, 0x0123456789ABCDEF, T0 + 10,
               extra="second-a" + world.live.name, base_version=NEWER_BV)
    world.refresh()
    swap = plan_swap(world.ctx, LIVE.target(1), LIVE.target(2))
    assert not codes(swap.blocked) & {"GAME_NEWER", "GAME_TOO_OLD"}
    assert "UNTESTED_NEWER" in codes(swap.warnings)
    steam_save(world.live, 1, 1, "Main", 7100, 0xDD5AFE0001AAAA01, T0 + 50,
               extra="main-b" + world.live.name, base_version=NEWER_BV)
    world.refresh()
    promote = plan_promote(world.ctx, LIVE.target(1), "B")
    assert not codes(promote.blocked) & {"GAME_NEWER", "GAME_TOO_OLD"}
    assert "UNTESTED_NEWER" in codes(promote.warnings)


def test_a_newer_meta_format_is_still_refused(world):
    steam_save(world.live, 2, 0, "Second", 600, 0x0123456789ABCDEF, T0 + 10,
               extra="second-a" + world.live.name, meta_format=formats.META_FORMAT_4 + 1)
    world.refresh()
    swap = plan_swap(world.ctx, LIVE.target(1), LIVE.target(2))
    (block,) = [w for w in swap.blocked if w.code == "GAME_NEWER"]
    assert block.text == FORMAT_TEXT == gameversion.GAME_NEWER_TEXT


def test_a_whole_folder_restore_over_a_newer_save_is_not_refused(world):
    store = vstore.open_store(world.vault_root, live_roots=[world.live, world.other])
    backup = store.add_from_live(world.live, platform="steam", account_key=world.live.name,
                                 kind="full", label="mine", scope=vstore.CaptureScope())
    steam_save(world.live, 1, 0, "Main", 7200, 0xDD5AFE0001AAAA01, T0 + 100,
               extra="main-a" + world.live.name, base_version=NEWER_BV)
    world.refresh()
    plan = plan_panic_restore(world.ctx, LIVE, backup.id)
    assert not codes(plan.blocked) & {"GAME_NEWER", "GAME_TOO_OLD"}


def test_keeping_a_copy_of_a_newer_save_is_allowed(world):
    steam_save(world.live, 1, 0, "Main", 7200, 0xDD5AFE0001AAAA01, T0 + 100,
               extra="main-a" + world.live.name, base_version=NEWER_BV)
    world.refresh()
    assert not codes(plan_keep(world.ctx, LIVE.target(1)).blocked) & {"GAME_NEWER",
                                                                     "GAME_TOO_OLD"}


def test_the_organizer_marks_a_newer_save(world):
    steam_save(world.live, 1, 0, "Main", 7200, 0xDD5AFE0001AAAA01, T0 + 100,
               extra="main-a" + world.live.name, base_version=NEWER_BV)
    world.refresh()
    from nms_save_vault.ui.organizer import detail, table

    model = world.ctx.readmodel
    line = next(l for l in model.lines() if "newer" in l.flags)
    assert "NEWER GAME VERSION" in table.state_words(line)
    row = next(r for r in model.versions(line.pid) if "newer" in r.flags)
    words = detail._version_state(row)
    assert "newer game version" in words and "cannot be moved" not in words


def test_an_xbox_meta_is_judged_by_its_own_fields():
    import struct

    from .conftest import xbox_meta

    meta = bytearray(xbox_meta("x", "", play=1, size=1, pid=1, ts=1))
    struct.pack_into("<I", meta, 0, gameversion.KNOWN["xbox"].base_version)
    assert gameversion.status_plain("xbox", bytes(meta)) == "known"
    assert not gameversion.newer_plain("xbox", bytes(meta))
    struct.pack_into("<I", meta, 0, gameversion.KNOWN["xbox"].base_version + 1)
    assert gameversion.status_plain("xbox", bytes(meta)) == "newer"
    assert gameversion.newer_plain("xbox", bytes(meta))
    assert gameversion.status_plain("xbox", b"garbage") is None     # not a meta: no status
    assert not gameversion.newer_plain("xbox", b"garbage")
