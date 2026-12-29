"""The fixes of the independent NMS Save Vault review (REVIEW_NMSVAULT, 2026-12-11) that are
not in a test file of their own: VAULT-07 (mouse bindings per windowing system), VAULT-10 (the
game running vs not known), VAULT-12 (the updater's rollback and version compares), VAULT-13
(pinned runtime hashes), VAULT-16 (the facts refresh throttled)."""
from __future__ import annotations

import sys
import types
from pathlib import Path

import pytest

from nms_save_vault import updates
from nms_save_vault.core import operations as ops
from nms_save_vault.ui import pointer


# --- VAULT-07 ----------------------------------------------------------------------------------


class _Widget:
    def __init__(self, system: str) -> None:
        self.system, self.bound = system, {}
        self.tk = types.SimpleNamespace(call=lambda *a: system)

    def bind(self, sequence, handler, add=None):
        self.bound[sequence] = handler


def test_the_wheel_scrolls_on_linux_too():
    seen = []
    w = _Widget("x11")
    pointer.bind_wheel(w, lambda e: seen.append(e.delta))
    w.bound["<Button-4>"](types.SimpleNamespace())
    w.bound["<Button-5>"](types.SimpleNamespace())
    assert seen == [120, -120] and "<MouseWheel>" in w.bound
    assert set(_bound(pointer.bind_wheel, "win32")) == {"<MouseWheel>"}


def _bound(bind, system):
    w = _Widget(system)
    bind(w, lambda e: None)
    return w.bound


def test_a_context_menu_opens_with_the_mac_s_right_button():
    assert set(_bound(pointer.bind_context_menu, "aqua")) == {"<Button-2>", "<Control-Button-1>"}
    assert set(_bound(pointer.bind_context_menu, "win32")) == {"<Button-3>"}
    assert set(_bound(pointer.bind_context_menu, "x11")) == {"<Button-3>"}


# --- VAULT-10 ----------------------------------------------------------------------------------


def test_a_game_that_runs_and_one_not_known_are_told_apart(monkeypatch, capsys):
    from nms_save_vault import cli
    assert not ops.GameRunningError("runs").unknown
    assert ops.GameRunningError("?", "GAME_STATE_UNKNOWN").unknown
    monkeypatch.setattr(cli, "_check_paths", lambda args: None)
    monkeypatch.setattr(cli, "_absolutize", lambda args: None)
    for code, hint in (("GAME_RUNNING", "close the game"), ("GAME_STATE_UNKNOWN", "--force")):
        def refuse(_args, code=code):
            raise ops.GameRunningError("refused here", code)
        monkeypatch.setattr(cli, "parse_args", lambda argv=None, f=refuse: types.SimpleNamespace(
            func=f))
        assert cli.main(["status"]) == 2
        assert hint in capsys.readouterr().err


# --- VAULT-12 ----------------------------------------------------------------------------------


def test_the_updater_puts_back_the_files_beside_the_launcher_too():
    script = updates._UPDATER
    assert 'top.backup' in script.split(":ready", 1)[1].split("xcopy", 1)[0]
    assert '"%WORK%\\top.backup\\*"' in script.split(":rollback", 1)[1]


def test_versions_compare_padded():
    assert updates._same_version("0.7.3", "0.7.3.0")
    assert not updates._same_version("0.7.3", "0.7.3.1")
    assert not updates._same_version("", "")


def test_the_notes_up_to_latest_keep_a_padded_equal(monkeypatch):
    payload = [{"tag_name": "v0.7.3.0", "body": "x"}, {"tag_name": "v0.7.2", "body": "y"}]
    monkeypatch.setattr(updates, "_get_json", lambda url, timeout: payload)
    assert [n.version for n in updates.fetch_notes("0.7.2", "0.7.3")] == ["0.7.3.0"]


# --- VAULT-13 ----------------------------------------------------------------------------------


def test_a_runtime_without_a_pinned_hash_is_refused():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
    try:
        import build_posix_kit as kit
    finally:
        sys.path.pop(0)
    for target in kit.TARGETS.values():
        assert len(kit.expected_sha256(kit.asset_name(target))) == 64
    with pytest.raises(SystemExit, match="no pinned SHA-256"):
        kit.expected_sha256("cpython-9.9.9-unknown.tar.gz")
    ps1 = (Path(__file__).resolve().parents[1] / "packaging" / "build_portable.ps1").read_text(
        encoding="utf-8")
    assert "Get-FileHash" in ps1 and "$Pinned[$FileName]" in ps1


# --- VAULT-16 ----------------------------------------------------------------------------------


def test_a_burst_of_index_results_redraws_the_table_at_most_every_few_seconds(monkeypatch):
    from nms_save_vault.ui.organizer import view as V
    clock = [100.0]
    monkeypatch.setattr(V.time, "monotonic", lambda: clock[0])
    later = []
    redrawn = []
    fake = types.SimpleNamespace(
        FACTS_REFRESH_S=3.0, _facts_refresh_at=0.0, _facts_refresh_due=False,
        table=types.SimpleNamespace(refresh=lambda: redrawn.append(clock[0])),
        after=lambda ms, fn: later.append(fn), winfo_exists=lambda: True)
    fake._refresh_facts = lambda **k: V.OrganizerView._refresh_facts(fake, **k)
    fake._facts_refresh_late = lambda: V.OrganizerView._facts_refresh_late(fake)
    for _ in range(5):
        fake._refresh_facts(throttled=True)
    assert redrawn == [100.0] and len(later) == 1          # one now, one more after the burst
    clock[0] = 103.5
    later[0]()
    assert redrawn == [100.0, 103.5]


# --- a backup goes back where it came from (GGF 2026-12-24) ------------------------------------


def test_own_live_dir_finds_the_folder_a_backup_was_taken_of(tmp_path):
    from nms_save_vault.core.liveops import classic
    steam, gog = tmp_path / "st_76561190000000001", tmp_path / "DefaultUser"
    steam.mkdir()
    gog.mkdir()
    backup = types.SimpleNamespace(source="DefaultUser", platform="steam")
    assert classic.own_live_dir(backup, [steam, gog]) == gog
    assert classic.own_live_dir(backup, [steam]) is None
    assert classic.own_live_dir(types.SimpleNamespace(source="", platform="steam"), [steam]) is None


def test_the_whole_folder_restore_reports_its_progress(monkeypatch):
    from nms_save_vault.core.liveops import Progress
    from nms_save_vault.ui.organizer import panic as P
    seen = []

    def fake_restore(*a, progress=None, **k):
        progress(Progress("writing", 1, 4))
        return types.SimpleNamespace(op_id="op-1", detail="Restored.", warnings=[])

    monkeypatch.setattr(P.store_classic, "find_entry", lambda vault, sid: object())
    monkeypatch.setattr(P.classic, "restore_full", fake_restore)
    job = P._restore_job(None, Path("x"), "snap", False, progress=seen.append)
    assert job().status == "done" and [p.done for p in seen] == [1]


def test_restore_whole_folder_writes_into_the_backup_s_own_folder(gui_app, monkeypatch, tmp_path):
    """Steam selected, a GOG backup picked: the dialog writes into GOG's folder, no question."""
    from nms_save_vault import gui
    steam, gog = tmp_path / "st_76561190000000001", tmp_path / "DefaultUser"
    steam.mkdir()
    gog.mkdir()
    made = []
    monkeypatch.setattr(gui_app, "_require_live", lambda: True)
    monkeypatch.setattr(gui_app, "_live_paths", lambda: [str(steam), str(gog)])
    monkeypatch.setattr(gui_app, "live_dir", steam)
    monkeypatch.setattr(gui, "PanicDialog", lambda *a, **k: made.append(k) or "dialog")
    errors = []
    monkeypatch.setattr(gui, "_showerror", lambda *a, **k: errors.append(a))
    backup = types.SimpleNamespace(id="full-gog-1", source="DefaultUser", platform="steam",
                                   label="Waking", kind="full", created="today")
    assert gui_app.open_panic_restore(backup) == "dialog"
    assert Path(made[0]["live_dir"]) == gog and errors == []
    gone = types.SimpleNamespace(**{**vars(backup), "source": "st_76561190000000009"})
    assert gui_app.open_panic_restore(gone) is None and errors      # not a live folder: said


def test_pump_returns_even_when_an_event_is_always_due(gui_app):
    """A Mac tester, 2026-12-29: update() never returned while a timer was always due (one
    redraw outlasting it). pump() handles events for a bounded time, then returns."""
    import time
    from nms_save_vault.ui import waiting
    state = {"on": True, "ran": 0}

    def always_due():
        state["ran"] += 1
        if state["on"]:
            gui_app.after(0, always_due)
    gui_app.after(0, always_due)
    start = time.monotonic()
    waiting.pump(gui_app, budget=0.05)
    took = time.monotonic() - start
    state["on"] = False
    waiting.pump(gui_app)
    assert took < 1.0 and state["ran"] > 0
