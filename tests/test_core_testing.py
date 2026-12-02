"""core.testing: saves made up from readable names, for the tests of an app bundling the core
(NMS Savecraft). Its two names are pinned like the public API's, and what it writes reads back
through that API as a valid save."""
from __future__ import annotations

import hashlib
import inspect

from nms_save_vault.core import api, appinfo, gameversion, msstore, platform, state, testing
from nms_save_vault.core.hashname import key

from .liveops_support import host_in, steam_world

PINNED = {
    "SimulatedCrash": "class",
    "crash_during": "(session, point: 'str', nth: 'int' = 1) -> 'Iterator[None]'",
    "game_closed": "() -> 'Iterator[None]'",
    "obfuscated": "(node: 'object') -> 'object'",
    "write_account": "(folder: 'str | Path', root: 'dict', *, saved_at: 'int' = 1790000000) "
                     "-> 'Path'",
    "write_steam_save": (
        "(folder: 'str | Path', slot: 'int', root: 'dict', *, member: 'int' = 0, "
        "name: 'str' = '', play_time: 'int' = 0, playthrough: 'int' = 4660, "
        "saved_at: 'int' = 1790000000, base_version: 'int' = "
        f"{gameversion.KNOWN['steam'].base_version}) -> 'Path'"),
    "write_xbox_save": (
        "(folder: 'str | Path', slot: 'int', root: 'dict', *, member: 'int' = 0, "
        "name: 'str' = '', play_time: 'int' = 0, playthrough: 'int' = 4660, "
        "saved_at: 'int' = 1790000000, base_version: 'int' = "
        f"{gameversion.KNOWN['xbox'].base_version}, "
        "account: 'str' = '0000000000000001_29070100B936489ABCE8B9AF3980429C', "
        "xgs: 'bool' = False) -> 'Path'"),
    "write_xbox_account": (
        "(folder: 'str | Path', root: 'dict', *, saved_at: 'int' = 1790000000, "
        "account: 'str' = '0000000000000001_29070100B936489ABCE8B9AF3980429C', "
        "xgs: 'bool' = False) -> 'Path'"),
}


def test_the_testing_names_and_signatures_are_pinned():
    assert sorted(testing.__all__) == sorted(PINNED)
    assert {n: "class" if isinstance(getattr(testing, n), type)
            else str(inspect.signature(getattr(testing, n))) for n in testing.__all__} == PINNED


def test_readable_names_become_the_game_s_keys():
    assert testing.obfuscated({"PlayerStateData": [{"Units": 5}]}) == {
        key("PlayerStateData"): [{key("Units"): 5}]}


def test_a_written_save_reads_back_through_the_api(tmp_path):
    root = {"CommonStateData": {"SaveName": "Made Up"},
            "BaseContext": {"PlayerStateData": {"Units": 1234}}}
    for member in (0, 1):
        testing.write_steam_save(tmp_path / "st_1", 3, root, member=member, name="Made Up",
                                 play_time=3600 + member, playthrough=0xABCD,
                                 saved_at=1_790_000_000 + member)
    view = api.scan_save_dir(tmp_path / "st_1")
    slot = view.slots[3]
    assert slot.a.valid and slot.b.valid and slot.newest is slot.b
    m = slot.newest
    assert (m.save_name, m.info.total_play_time) == ("Made Up", 3601)
    assert api.known_game_version(m, platform="steam")
    decoded = api.read_member(m).root
    assert api.get(decoded, "BaseContext", "PlayerStateData", "Units") == 1234
    assert api.playthrough_of(m) is not None


def test_a_hashed_technology_id_is_written_exactly(tmp_path):
    """A hashed id is six bytes that are not UTF-8, held as lone surrogates; the save keeps the
    bytes, as the game writes them."""
    hashed = "^" + bytes.fromhex("8080B7B5DD85").decode("utf-8", "surrogateescape")
    root = {"PlayerStateData": {"Inventory": {"Slots": [{"Id": hashed}]}}}
    folder = tmp_path / "st_76561198000000001"
    testing.write_steam_save(folder, 1, root)
    member = api.scan_save_dir(folder).slots[1].newest
    (inv,) = api.inventories_of(api.read_member(member).root)
    assert inv.slots[0].item.encode("utf-8", "surrogateescape") == bytes.fromhex("8080B7B5DD85")


def test_inside_game_closed_the_core_takes_the_game_for_closed(monkeypatch):
    from nms_save_vault.core import safety

    monkeypatch.setattr(safety, "is_game_running", lambda *a, **k: True)
    assert api.game_running() is True
    with testing.game_closed():
        assert api.game_running() is False
    assert api.game_running() is True


def test_an_account_file_written_for_a_test_reads_back_and_takes_unlocks(tmp_path):
    testing.write_account(tmp_path, {"UserSettingsData": {"UnlockedSpecials": ["^A"]}})
    assert api.get(api.read_account(tmp_path), "UserSettingsData", "UnlockedSpecials") == ["^A"]


# --- Xbox (GGF 2026-12-02, NMS Savecraft's request: its tests of an Xbox edit) -------------


def _sha(path) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


ROOT = {"CommonStateData": {"SaveName": "Made Up"},
        "BaseContext": {"PlayerStateData": {"Units": 1234}}}


def test_an_xbox_save_written_for_a_test_reads_back_through_the_api(tmp_path):
    for member in (0, 1):
        acct = testing.write_xbox_save(tmp_path, 3, ROOT, member=member, name="Made Up",
                                       play_time=3600 + member, playthrough=0xABCD,
                                       saved_at=1_790_000_000 + member)
    assert acct == tmp_path / "wgs" / "0000000000000001_29070100B936489ABCE8B9AF3980429C"
    assert api.platform_of(acct) == "xbox"
    slot = api.scan_save_dir(acct).slots[3]
    assert slot.a.valid and slot.b.valid and slot.newest is slot.b
    m = slot.newest
    assert (m.save_name, m.info.total_play_time) == ("Made Up", 3601)
    assert api.known_game_version(m, platform="xbox")
    assert api.get(api.read_member(m).root, "BaseContext", "PlayerStateData", "Units") == 1234
    assert api.playthrough_of(m) is not None


def test_more_calls_add_slots_and_replace_a_save_in_the_same_account(tmp_path):
    testing.write_xbox_save(tmp_path, 1, ROOT, name="One")
    testing.write_xbox_save(tmp_path, 2, ROOT, name="Two")
    acct = testing.write_xbox_save(tmp_path, 1, {"PlayerStateData": {"Units": 7}}, name="One again",
                                   saved_at=1_790_000_100)
    idents = [c.identifier for c in msstore.parse_containers_index(acct)[1]]
    assert sorted(idents) == ["Slot1Auto", "Slot2Auto"]
    view = api.scan_save_dir(acct)
    assert (view.slots[1].a.save_name, view.slots[2].a.save_name) == ("One again", "Two")
    assert api.get(api.read_member(view.slots[1].a).root, "PlayerStateData", "Units") == 7


def test_the_game_s_second_copy_is_written_on_request_and_kept_in_step(tmp_path):
    testing.write_xbox_save(tmp_path, 1, ROOT)
    acct = testing.write_xbox_save(tmp_path, 2, ROOT, xgs=True)      # mirrors slot 1 too
    acct = testing.write_xbox_save(tmp_path, 1, {"PlayerStateData": {"Units": 7}})
    twin = tmp_path / "xgs" / acct.name
    for c in msstore.parse_containers_index(acct)[1]:
        assert (twin / c.identifier / "data").read_bytes() == c.data_file.read_bytes()
        assert (twin / c.identifier / "meta").read_bytes() == c.meta_file.read_bytes()


def test_the_index_reads_as_written_when_the_save_was(tmp_path):
    """Else a write right after would be refused while "Xbox is still syncing"."""
    acct = testing.write_xbox_save(tmp_path, 1, ROOT, saved_at=1_790_000_000)
    assert int((acct / "containers.index").stat().st_mtime) == 1_790_000_000


def test_an_xbox_edit_and_its_undo_go_through_the_session(tmp_path, monkeypatch):
    """What an app's test of an Xbox edit does with these saves (core 0.6.5.3)."""
    host = host_in(tmp_path)
    monkeypatch.setattr(platform.Host, "current", classmethod(lambda cls: host))
    monkeypatch.setattr(state, "default_state_path", lambda: tmp_path / "own" / "state.json")
    previous = appinfo.set_app("nms-savecraft", "0.1.0")
    try:
        for member in (0, 1):
            acct = testing.write_xbox_save(tmp_path / "SystemAppData", 1, ROOT, member=member,
                                           name="Made Up", saved_at=1_790_000_000 + member,
                                           xgs=True)
        before = _sha(api.scan_save_dir(acct).slots[1].b.data_path)
        vault = steam_world(tmp_path).vault_root
        with testing.game_closed():
            session = api.open_live(vault, live_dirs=[acct])
            plan = session.plan_edit(api.slot_of(acct, 1), [api.AddMember((), "Nanites",
                                                                          api.dumps(9))],
                                     what="add nanites")
            assert not plan.blocked, plan.blocked
            result = session.write(plan, plan.confirmations)
            assert result.status == "done", result
            m = api.scan_save_dir(acct).slots[1].newest
            assert api.get(api.read_member(m).root, "Nanites") == 9
            twin = tmp_path / "SystemAppData" / "xgs" / acct.name / m.xbox.identifier
            assert _sha(twin / "data") == _sha(m.data_path)
            undo = session.plan_undo(result.op_id)
            assert session.write(undo, undo.confirmations).status == "done"
        assert _sha(api.scan_save_dir(acct).slots[1].b.data_path) == before
    finally:
        appinfo.set_app(previous.name, previous.version)


def test_an_xbox_account_s_data_written_for_a_test_reads_back(tmp_path):
    """As the game keeps it: one bare LZ4 block, its size in the meta (GGF 2026-12-02)."""
    testing.write_xbox_save(tmp_path, 1, ROOT)
    acct = testing.write_xbox_account(tmp_path, {"UserSettingsData": {"UnlockedTitles": ["^A"]}},
                                      xgs=True)
    assert api.get(api.read_account(acct), "UserSettingsData", "UnlockedTitles") == ["^A"]
    rec = next(c for c in msstore.parse_containers_index(acct)[1] if c.identifier == "AccountData")
    twin = tmp_path / "xgs" / acct.name / "AccountData"
    assert (twin / "data").read_bytes() == rec.data_file.read_bytes()
    assert api.scan_save_dir(acct).slots[1].a.valid           # the slot is still there
