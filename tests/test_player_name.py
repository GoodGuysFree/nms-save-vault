"""The player's own name, for display only (GGF 2026-11-30, NMS Savecraft's request: its
Unlocks page puts it in place of a title's %NAME%, as the game does). The rule is game-data
research's: the UID of the save's platform in ``UsedDiscoveryOwnersV2``, then the newest
discovery record of that UID with a name, else the newest such base, else settlement. Every
name here is made up."""
from __future__ import annotations

import copy

import pytest

from nms_save_vault.core import api
from nms_save_vault.core.hashname import key

ME_ST, ME_XB, OTHER = "76500000000000001", "2535400000000001", "76500000000000999"


def _owner(uid, name, ts, ptk="ST"):
    return {key("UID"): uid, key("USN"): name, key("TS"): ts, key("PTK"): ptk, key("LID"): ""}


def _record(uid, name, ts, ptk="ST"):
    return {key("DD"): {key("DT"): "Planet"}, key("OWS"): _owner(uid, name, ts, ptk)}


def _save(*, owners=(("ST", ME_ST),), records=(), bases=(), settlements=(), exp_bases=()):
    def psd(base_list, settlement_list):
        return {key("PersistentPlayerBases"): [{key("Owner"): _owner(*b)} for b in base_list],
                key("SettlementStatesV2"): [{key("Owner"): _owner(*s)} for s in settlement_list]}

    return {
        key("CommonStateData"): {key("UsedDiscoveryOwnersV2"): [
            {key("UID"): uid, key("PTK"): ptk, key("USN"): "", key("LID"): "", key("TS"): 0}
            for ptk, uid in owners]},
        key("DiscoveryManagerData"): {key("DiscoveryData-v1"): {key("Store"): {
            key("Record"): [_record(*r) for r in records]}}},
        key("BaseContext"): {key("PlayerStateData"): psd(bases, settlements)},
        key("ExpeditionContext"): {key("PlayerStateData"): psd(exp_bases, ())},
    }


def test_the_name_is_the_newest_own_discovery_record_s():
    root = _save(records=[(ME_ST, "Old Name", 100), (ME_ST, "New Name", 300),
                          (OTHER, "Someone Else", 900), (ME_ST, "", 950)])
    assert api.player_name(root, "steam") == "New Name"


def test_the_player_is_the_uid_of_the_save_s_platform():
    root = _save(owners=[("ST", ME_ST), ("XB", ME_XB)],
                 records=[(ME_ST, "Steam Name", 100, "ST"), (ME_XB, "Xbox Name", 200, "XB")])
    assert api.player_name(root, "steam") == "Steam Name"
    assert api.player_name(root, "ST") == "Steam Name"
    assert api.player_name(root, "xbox") == "Xbox Name"
    assert api.player_name(root, "XB") == "Xbox Name"
    assert api.player_name(root, "gog") is None                # two entries, none of GOG's


def test_a_single_entry_is_the_player_whatever_its_platform():
    root = _save(owners=[("GX", ME_ST)], records=[(ME_ST, "Gog Name", 100, "GX")])
    assert api.player_name(root, "gog") == "Gog Name"
    assert api.player_name(root, "GX") == "Gog Name"
    assert api.player_name(root, "steam") == "Gog Name"


def test_without_a_named_record_the_newest_own_base_names_the_player():
    root = _save(records=[(OTHER, "Someone Else", 900)],
                 bases=[(ME_ST, "Base Name", 100), (OTHER, "Visitor", 999)],
                 exp_bases=[(ME_ST, "Expedition Base Name", 200)],
                 settlements=[(ME_ST, "Settlement Name", 500)])
    assert api.player_name(root, "steam") == "Expedition Base Name"


def test_then_the_newest_own_settlement():
    root = _save(bases=[(ME_ST, "", 100)],
                 settlements=[(ME_ST, "First Settler", 100), (ME_ST, "Later Settler", 200),
                              (OTHER, "Someone Else", 300)])
    assert api.player_name(root, "steam") == "Later Settler"


def test_none_when_nothing_names_the_player():
    assert api.player_name(_save(records=[(OTHER, "Someone Else", 1)]), "steam") is None
    assert api.player_name(_save(owners=()), "steam") is None
    assert api.player_name({}, "steam") is None
    assert api.player_name({key("PlayerStateData"): {}}, "steam") is None   # pre-context save


def test_a_record_s_name_that_is_not_text_is_passed_over():
    root = _save(records=[(ME_ST, "Real Name", 100), (ME_ST, 12345, 200), (ME_ST, None, 300)])
    assert api.player_name(root, "steam") == "Real Name"


def test_reading_the_name_changes_nothing():
    root = _save(records=[(ME_ST, "Some Name", 100)], bases=[(ME_ST, "Some Name", 50)])
    before = copy.deepcopy(root)
    api.player_name(root, "steam")
    assert root == before


def test_an_unknown_platform_is_refused():
    with pytest.raises(ValueError, match="platform"):
        api.player_name(_save(), "Steam")


def test_the_name_stays_closed_to_get():
    """player_name is the one way to the name: the ownership fields stay closed to get."""
    root = _save(records=[(ME_ST, "Some Name", 100)])
    with pytest.raises(api.PrivacyError):
        api.get(root, "CommonStateData", "UsedDiscoveryOwnersV2")
