"""The core's words to the player (Savecraft's review of every user-facing message, GGF
2026-12-04: "fix them all"): an app's change is never "a move", no text sends the player to a
command only NMS Save Vault has, every per-slot note names its slot, the vault's trouble is said
as it is (never "damaged" as a guess), and an edit asks none of a placement's questions. The
codes stay as they were: apps key on them."""
from __future__ import annotations

from nms_save_vault.core import appinfo
from nms_save_vault.core.liveops import edit, planner, recovery


def test_a_write_is_called_by_the_app_that_made_it():
    assert appinfo.change_by(appinfo.VAULT) == "the move"
    assert appinfo.change_by(appinfo.UNKNOWN) == "the move"
    assert appinfo.change_by("nms-savecraft") == "NMS Savecraft's change"


def test_a_placeholder_never_shows_its_braces():
    for code in planner.TEXTS:
        text = planner.warning(code).text
        assert "{" not in text and "}" not in text, code


def test_each_reason_the_vault_cannot_be_used_has_its_own_words():
    said = {why: planner.vault_unavailable(why) for why in planner.VAULT_WHY}
    assert all(w.code == "VAULT_UNAVAILABLE" and w.severity == "block" for w in said.values())
    assert len({w.text for w in said.values()}) == len(said)
    assert not any("damaged" in w.text.lower() or "store" in w.text.lower()
                   for w in said.values())
    assert "connected" in said["unreachable"].text
    assert "store" not in planner.warning("VAULT_UNAVAILABLE").text


def test_the_notes_of_a_slot_name_the_slot_and_the_cloud():
    w = planner.warning("PENDING_UPLOAD", slot="Steam slot 3", cloud="Steam Cloud")
    assert w.text == "Steam Cloud has not uploaded the latest save in Steam slot 3 yet."
    for code in ("MIXED_SLOT", "PARTIAL_SLOT", "UNREADABLE_MEMBER"):
        text = planner.warning(code, slot="Steam slot 3").text
        assert "Steam slot 3" in text and "copied into the vault first" in text, code
    pinned = planner.warning("PINNED", slot="Steam slot 3", name="Main").text
    assert pinned == "Steam slot 3 holds 'Main', which you pinned. It stays in the vault."
    assert "on this PC" in planner.warning("CROSS_SAVE_ON").text
    assert {"PINNED", "MIXED_SLOT", "PARTIAL_SLOT", "UNREADABLE_MEMBER",
            "PENDING_UPLOAD"} <= planner._PER_SLOT          # two slots: two notes


def test_no_core_text_sends_the_player_to_a_command_only_nms_save_vault_has():
    for code, (_severity, template) in planner.TEXTS.items():
        if code in ("SWAP_EMPTY_SIDE", "VAULT_UPGRADE_NEEDED"):
            continue                    # a swap and the upgrade are NMS Save Vault's own
        assert "Move to live" not in template and "Recover" not in template, code
        assert "see the steps" not in template, code
    assert "load screen" in planner.warning("UNDO_WOULD_EMPTY", slot="Steam slot 5").text
    assert "Update this app" not in planner.warning("VAULT_TOO_NEW").text


def test_undoing_another_app_s_change_never_calls_it_a_move():
    text = planner.warning("PLAYED_SINCE", slot="Steam slot 3", played="1h05m", name="Main",
                           change=appinfo.change_by("nms-savecraft")).text
    assert "since NMS Savecraft's change." in text and "move" not in text


class _Rec:
    def __init__(self, app):
        self.events = [{"app": app}]


def test_recovery_calls_another_app_s_change_its_change():
    assert recovery._subject(_Rec("nms-savecraft 0.1.0")) == "NMS Savecraft's change to"
    assert recovery._subject(_Rec("nms-save-vault 0.6.8")) == "A move into"
    assert recovery._subject(None) == "A change to"
    for state, text in recovery.TEXTS.items():
        assert "A move" not in text, state
    failed = recovery.TEXTS["failed"].format(what="NMS Savecraft's change to",
                                             labels="Steam slot 3")
    assert failed.startswith("NMS Savecraft's change to Steam slot 3 failed")
    assert "leave it: the slot stays as it is now" in failed      # Leave it is explained


def test_an_edit_asks_none_of_a_placement_s_questions():
    assert {"TWIN_LIVE", "PINNED", "EXPEDITION_ACTIVE", "EXPEDITION_SOURCE",
            "STALE_SOURCE_MIXED"} <= edit._NOT_FOR_EDITS
    assert "MIXED_SLOT" not in edit._NOT_FOR_EDITS           # the slot's own state is still said
