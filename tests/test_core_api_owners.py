"""api.rehomed: a base record of one save (a corvette's layout) made the target save's player's,
the ids never leaving the core (GGF, 2026-11-09: the saves are one user's; ids stay inside)."""
from __future__ import annotations

import json

import pytest

from nms_save_vault.core import api
from nms_save_vault.core.testing import obfuscated

MINE = {"UID": "1001", "LID": "L1", "USN": "", "PTK": "ST"}
OLDER = {"UID": "1001", "LID": "L0", "USN": "me", "PTK": "ST"}
OTHER = {"UID": "2002", "LID": "L2", "USN": "them", "PTK": "XB"}


def base(kind: str, owner: dict, ts: int = 5, **more) -> dict:
    return {"BaseType": {"PersistentBaseTypes": kind}, "Owner": {**owner, "TS": ts},
            "UserData": 0, "Name": "", "LastEditedById": "", "LastEditedByUsername": "", **more}


def save(*bases: dict, expedition: tuple = ()) -> dict:
    root = {"BaseContext": {"PlayerStateData": {"PersistentPlayerBases": list(bases)}}}
    if expedition:
        root["ExpeditionContext"] = {"PlayerStateData": {"PersistentPlayerBases": list(expedition)}}
    return obfuscated(root)


def readable(raw: bytes) -> dict:
    back = json.loads(raw.decode("utf-8", "surrogateescape"))
    return {k: back[obfuscated({k: 0}).popitem()[0]] for k in
            ("Owner", "UserData", "LastEditedById", "LastEditedByUsername", "Name")}


def owner(record: dict) -> dict:
    return {k: record["Owner"][obfuscated({k: 0}).popitem()[0]] for k in ("UID", "LID", "USN", "PTK", "TS")}


def layout(**more) -> dict:
    return obfuscated(base("PlayerShipBase", OTHER, ts=1790000001, **more))


def test_a_base_from_another_save_takes_the_owner_the_target_s_own_bases_carry_most():
    target = save(base("HomePlanetBase", MINE), base("HomePlanetBase", MINE),
                  base("FreighterBase", OLDER), base("ExternalPlanetBase", OTHER),
                  base("ExternalPlanetBase", OTHER), base("ExternalPlanetBase", OTHER))
    got = readable(api.rehomed(layout(LastEditedById="x9", LastEditedByUsername="y9"), target))
    assert owner(got) == {**MINE, "TS": 1790000001}          # when it was made stays
    assert (got["LastEditedById"], got["LastEditedByUsername"]) == ("", "")
    assert (got["UserData"], got["Name"]) == (0, "")         # the rest as it was


def test_the_owner_of_the_target_s_platform_comes_first():
    """Review M6-5: a cross-save player keeps more bases of their old platform; a copy into a
    Steam save is the Steam player's."""
    target = save(base("HomePlanetBase", OTHER), base("HomePlanetBase", OTHER),
                  base("FreighterBase", MINE))
    assert owner(readable(api.rehomed(layout(), target, platform="steam")))["UID"] == "1001"
    assert owner(readable(api.rehomed(layout(), target, platform="xbox")))["UID"] == "2002"
    assert owner(readable(api.rehomed(layout(), target)))["UID"] == "2002"   # the most, else


def test_the_other_game_of_the_target_gives_the_owner_when_this_one_has_no_base_of_its_player():
    target = save(base("ExternalPlanetBase", OTHER), expedition=(base("HomePlanetBase", OLDER),))
    assert owner(readable(api.rehomed(layout(), target)))["LID"] == "L0"
    assert owner(readable(api.rehomed(layout(), target, "expedition")))["LID"] == "L0"


def test_a_target_with_no_base_of_its_player_is_refused():
    for target in (save(), save(base("ExternalPlanetBase", OTHER)),
                   save(base("HomePlanetBase", {**MINE, "UID": ""}))):
        with pytest.raises(api.EditRefused, match="no base of its player"):
            api.rehomed(layout(), target)


def test_an_app_reads_when_a_base_s_owner_block_was_made_and_nothing_else_of_it():
    record = obfuscated(base("PlayerShipBase", MINE, ts=1790000001))
    assert api.owner_time(record) == 1790000001
    assert api.owner_time(obfuscated({"Name": "x"})) is None
    with pytest.raises(api.PrivacyError):
        api.get(record, "Owner", "TS")                  # the block itself stays closed


def test_only_a_base_record_is_rehomed():
    with pytest.raises(api.EditRefused, match="not a base"):
        api.rehomed(obfuscated({"Name": "x"}), save(base("HomePlanetBase", MINE)))


def from_file(**more) -> dict:
    """A corvette's layout as a file carries it: no owner block, no field of the deny list."""
    record = base("PlayerShipBase", OTHER, ts=1, **more)
    for name in ("Owner", "LastEditedById", "LastEditedByUsername"):
        record.pop(name)
    return obfuscated(record)


def test_a_base_from_a_file_takes_the_owner_block_of_the_target_s_player_made_now():
    """For NMS Savecraft's corvette files (.scv): the file carries no ownership data, so the
    core gives the record the owner block of the target's own base whose owner rehomed takes,
    made at ``made``, and that base's other ownership fields, empty."""
    target = save(base("HomePlanetBase", MINE, LastEditedById="me1"),
                  base("HomePlanetBase", MINE), base("ExternalPlanetBase", OTHER))
    got = readable(api.owned(from_file(), target, made=1790000999))
    assert owner(got) == {**MINE, "TS": 1790000999}
    assert (got["LastEditedById"], got["LastEditedByUsername"]) == ("", "")
    assert (got["UserData"], got["Name"]) == (0, "")
    assert owner(readable(api.owned(from_file(), save(base("HomePlanetBase", OTHER),
                                                      base("FreighterBase", MINE)),
                                    made=7, platform="steam")))["UID"] == "1001"


def test_a_base_from_a_file_with_ownership_data_or_no_type_is_refused():
    target = save(base("HomePlanetBase", MINE))
    for record in (layout(), from_file(Extra={"UID": "x"}), obfuscated({"Name": "x"})):
        with pytest.raises(api.EditRefused):
            api.owned(record, target, made=1)
    with pytest.raises(api.EditRefused, match="no base of its player"):
        api.owned(from_file(), save(base("ExternalPlanetBase", OTHER)), made=1)


def test_a_settlement_from_another_save_takes_the_target_player_s_owner():
    """Game-data research: a settlement state is the player's by its owner block (UID,
    LID; a same-user copy keeps the UID): rehomed makes it the target's as for a base."""
    state = obfuscated({"SeedValue": "0x1234", "UniqueId": "1234", "Name": "Haven",
                        "Owner": {**OTHER, "TS": 0}, "Population": 30})
    target = save(base("HomePlanetBase", MINE))
    got = json.loads(api.rehomed(state, target).decode("utf-8", "surrogateescape"))
    assert owner({"Owner": got[obfuscated({"Owner": 0}).popitem()[0]]}) == {**MINE, "TS": 0}
    assert got[obfuscated({"Population": 0}).popitem()[0]] == 30


def test_a_record_with_an_owner_but_neither_a_base_type_nor_a_settlement_seed_is_refused():
    with pytest.raises(api.EditRefused, match="not a base record"):
        api.rehomed(obfuscated({"Owner": {**OTHER, "TS": 0}, "Name": "x"}),
                    save(base("HomePlanetBase", MINE)))


# --- a save with no base of its player's: the owner of its player record (Savecraft 295) ----------

PLAYER_ST = {"LID": "", "UID": "76500000000000001", "USN": "Traveller", "PTK": "ST", "TS": 1}
PLAYER_XB = {"LID": "", "UID": "2500000000000001", "USN": "Gamer", "PTK": "XB", "TS": 1}


def with_players(target: dict, *players: dict) -> dict:
    """``target`` (an obfuscated save) with its own players' records (UsedDiscoveryOwnersV2)."""
    out = dict(target)
    out.update(obfuscated({"CommonStateData": {"UsedDiscoveryOwnersV2": list(players)}}))
    return out


def parsed(raw: bytes) -> dict:
    return json.loads(raw.decode("utf-8", "surrogateescape"))


def test_a_steam_save_with_no_base_of_its_player_gives_the_owner_of_its_player_record():
    """Steam: a base's LID is its UID (171 of 171 own bases, 2026-12-07), so a parked base can go
    back into a save whose only base it was, and the app keeps no owner fields."""
    target = with_players(save(base("ExternalPlanetBase", OTHER)), PLAYER_ST)
    raw = api.owned(from_file(), target, made=1790000999, platform="steam")
    got = parsed(raw)
    block = got[obfuscated({"Owner": 0}).popitem()[0]]
    order = ("LID", "UID", "USN", "PTK", "TS")
    assert list(block) == [obfuscated({k: 0}).popitem()[0] for k in order]
    assert owner(readable(raw)) == {"LID": PLAYER_ST["UID"], "UID": PLAYER_ST["UID"],
                                    "USN": "Traveller", "PTK": "ST", "TS": 1790000999}
    for name in ("RID", "LastEditedById", "LastEditedByUsername", "PlatformToken"):
        assert got[obfuscated({name: 0}).popitem()[0]] == ""
    assert (readable(raw)["UserData"], readable(raw)["Name"]) == (0, "")


def test_the_player_record_of_the_target_s_platform_is_the_one_taken():
    target = with_players(save(), PLAYER_XB, PLAYER_ST)
    assert owner(readable(api.owned(from_file(), target, made=7, platform="steam")))["UID"] == \
        PLAYER_ST["UID"]
    with pytest.raises(api.EditRefused, match="no base of its player"):
        api.owned(from_file(), target, made=7)            # two players and no platform: whose?
    one = with_players(save(), PLAYER_ST)
    assert owner(readable(api.owned(from_file(), one, made=7)))["UID"] == PLAYER_ST["UID"]


def test_an_own_base_still_gives_the_owner_before_the_player_record():
    target = with_players(save(base("HomePlanetBase", MINE)), PLAYER_ST)
    got = readable(api.owned(from_file(), target, made=7, platform="steam"))
    assert owner(got)["UID"] == "1001"


PLAYER_GX = {"LID": "", "UID": "4800000000000000001", "USN": "Gog", "PTK": "GX", "TS": 1}


def played(player: dict, discoveries: tuple = (), settlements: tuple = ()) -> dict:
    """A save with no base of its own whose player record is ``player``, with the player's
    discovery records (their ``OWS``) and settlements (their ``Owner``), each (LID, TS)."""
    ids = {k: player[k] for k in ("UID", "USN", "PTK")}
    return obfuscated({
        "CommonStateData": {"UsedDiscoveryOwnersV2": [player]},
        "BaseContext": {"PlayerStateData": {
            "PersistentPlayerBases": [],
            "SettlementStatesV2": [{"SeedValue": "0x1", "Owner": {**ids, "LID": lid, "TS": ts}}
                                   for lid, ts in settlements]}},
        "DiscoveryManagerData": {"DiscoveryData-v1": {"Store": {"Record": [
            {"OWS": {**ids, "LID": lid, "TS": ts}} for lid, ts in discoveries]}}}})


def test_on_xbox_and_gog_the_lid_is_the_player_s_newest_discovery_or_settlement_s():
    """Xbox and GOG: a base's LID is another id than the UID, and the player record's LID is
    empty. The newest discovery or settlement of the player's that carries one gives it (the
    bases' LID in 11 of 13 Xbox saves and the GOG one, 2026-12-07); the game took an Xbox base
    with another of the player's LIDs as the player's own (GGF's in-game test, 2026-12-07)."""
    xbox = played(PLAYER_XB, discoveries=(("X-OLD", 10), ("", 99), ("X-NEW", 30)),
                  settlements=(("X-MID", 20),))
    got = owner(readable(api.owned(from_file(), xbox, made=5, platform="xbox")))
    assert got == {"LID": "X-NEW", "UID": PLAYER_XB["UID"], "USN": "Gamer", "PTK": "XB", "TS": 5}
    gog = played(PLAYER_GX, settlements=(("G-1", 40),), discoveries=(("G-0", 7),))
    assert owner(readable(api.owned(from_file(), gog, made=5, platform="gog")))["LID"] == "G-1"


def test_where_the_player_s_owner_cannot_be_told_it_is_still_refused():
    """No LID of the player's anywhere (Xbox, GOG: a save never played on); a save moved from
    Steam to Xbox and not yet played there has only a Steam player record: not the Xbox
    player's; no player record, or one without an id."""
    other = {**PLAYER_XB, "UID": "999"}
    for target, platform in ((with_players(save(), PLAYER_XB), "xbox"),
                             (played(PLAYER_XB, discoveries=(("", 3),)), "xbox"),
                             (played(other, discoveries=(("X", 3),)) | with_players(
                                 {}, PLAYER_XB), "xbox"),
                             (with_players(save(), PLAYER_ST), "xbox"),
                             (with_players(save(), PLAYER_GX), "gog"),
                             (with_players(save(), {**PLAYER_ST, "UID": ""}), "steam"),
                             (save(), "steam")):
        with pytest.raises(api.EditRefused, match="no base of its player"):
            api.owned(from_file(), target, made=1, platform=platform)
    with pytest.raises(api.EditRefused, match="no base of its player"):
        api.owned(from_file(), with_players(save(), PLAYER_XB), made=1)
