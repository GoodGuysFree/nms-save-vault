"""The app-side review of 2026-11-28 (baseline 7f498a8), each finding proven here before it
was fixed (GGF 2026-11-28: "prove each claim the reviewers make before fixing")."""
from __future__ import annotations

import importlib.util
import time
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "packaging" / "release_gate.py"


def _module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[name] = module          # a dataclass in it looks its module up
    spec.loader.exec_module(module)
    return module


# --- 1: the installer zip is built from the code the kill tests ran on ------------------------

def test_the_installer_zip_always_rebuilds_the_app_it_ships():
    """It zipped whatever dist held and rebuilt only when the program was missing, so a build
    older than the tested code could ship."""
    text = (ROOT / "packaging" / "make_installer_zip.ps1").read_text(encoding="utf-8")
    assert 'if (-not (Test-Path (Join-Path $appDir "NMSSaveVault.exe")))' not in text
    assert text.index('build_portable.ps1")') > text.index("release_gate.py")


# --- 2: the Linux and macOS kits are gated too -------------------------------------------------

def test_the_posix_kits_refuse_without_a_passed_kill_run(monkeypatch):
    kits = _module(ROOT / "packaging" / "build_posix_kit.py", "build_posix_kit_under_test")
    built = []
    monkeypatch.setattr(kits, "build", lambda target: built.append(target))
    monkeypatch.setattr(kits, "gate_problem", lambda: "the kill tests have not passed")
    assert kits.main(["build_posix_kit.py", "all"]) == 1
    assert built == []
    monkeypatch.setattr(kits, "gate_problem", lambda: None)
    assert kits.main(["build_posix_kit.py", "linux"]) == 0 and len(built) == 1


# --- 3: one session-finish hook: the write guard's and the gate's ---------------------------

def test_conftest_has_one_session_finish_hook_doing_both_jobs():
    """A second ``def pytest_sessionfinish`` replaced the first: the write guard's end-of-run
    check stopped failing the run."""
    text = (ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert text.count("def pytest_sessionfinish") == 1
    from . import conftest
    import inspect
    body = inspect.getsource(conftest.pytest_sessionfinish)
    assert "_write_guard_finish" in body and "_release_gate_finish" in body
    assert "session_violations" in inspect.getsource(conftest._write_guard_finish)
    assert "write_stamp" in inspect.getsource(conftest._release_gate_finish)


# --- 5: the stamp is of the code as it was when the run began ---------------------------------

@pytest.fixture
def gate(tmp_path, monkeypatch):
    module = _module(GATE, "release_gate_sv_review")
    package = tmp_path / "src" / "nms_save_vault"
    package.mkdir(parents=True)
    (package / "core.py").write_bytes(b"x = 1\n")
    monkeypatch.setattr(module, "PACKAGE", package)
    monkeypatch.setattr(module, "STAMP", tmp_path / "build" / "killtest-pass.json")
    monkeypatch.setattr(module, "src_digest", lambda p=package, real=module.src_digest: real(p))
    return module, package


def test_code_changed_during_the_kill_run_is_not_stamped_as_tested(gate):
    module, package = gate
    at_start = module.src_digest()
    (package / "core.py").write_bytes(b"x = 2\n")           # edited while the run went on
    assert module.write_stamp(14, tested=at_start) is False
    assert "have not passed" in module.problem()


def test_code_unchanged_during_the_run_is_stamped(gate):
    module, _package = gate
    assert module.write_stamp(14, tested=module.src_digest()) is True
    assert module.problem() is None


# --- 4: what recovery settled is said whenever it is, not only at the first look -------------

@pytest.fixture
def view(gui_app):
    return gui_app.organizer_view


def test_what_recovery_settled_later_is_taken_at_every_scan(view, monkeypatch):
    """Only the first scan of a session took it: what a resolve or a later look settled stayed
    unsaid."""
    from nms_save_vault.ui.organizer import view as view_mod
    monkeypatch.setattr(view_mod, "take_settled", lambda ctx: ["A move was finished now."])
    monkeypatch.setattr(view, "make_context", lambda organizer: object())
    monkeypatch.setattr(view, "_recovery_checked", True)
    view._unsaid.clear()
    organizer = types.SimpleNamespace(facts=None, version_store=None, vault_root=Path("v"),
                                      sources=[])
    view._extras(organizer, False)
    assert view._unsaid == ["A move was finished now."]
    view._unsaid.clear()


def test_what_was_taken_is_said_even_when_the_scan_fails(view, dialogs):
    view._unsaid[:] = ["A move was finished now."]
    dialogs.expect()
    view._scan_failed(RuntimeError("the vault went away"))
    view.update()
    assert any("finished now" in m for _k, _t, m in dialogs.take())
    assert view._unsaid == []


def test_opening_recovery_says_what_its_look_settled(view, dialogs, monkeypatch):
    from nms_save_vault.ui.organizer import view as view_mod
    monkeypatch.setattr(view_mod, "pending_recovery", lambda ctx: [])
    monkeypatch.setattr(view_mod, "take_settled", lambda ctx: ["A move was ended."])
    assert view._recovery_look(object()) == []
    monkeypatch.setattr(view, "organizer", types.SimpleNamespace(vault_root=Path("v")),
                        raising=False)
    monkeypatch.setattr(view, "alert", lambda *a, **k: None)
    dialogs.expect()
    view.open_recovery([])
    view.update()
    assert any("was ended" in m for _k, _t, m in dialogs.take())


# --- 7: the waiting pointer for a deep read never outlives the read ---------------------------

class _Service:
    def __init__(self, active=True, fail=False):
        self.active, self.fail = active, fail

    def deep(self, vid):
        return None

    def request_deep(self, vid):
        if self.fail:
            raise RuntimeError("the worker job failed")


def _with_service(view, monkeypatch, service):
    monkeypatch.setattr(type(view), "facts", property(lambda self: service))


def test_a_deep_read_the_index_drops_is_not_waited_for(view, monkeypatch):
    _with_service(view, monkeypatch, _Service(active=False))
    view._deep_asked.clear()
    view.read_deep("v1")
    assert not view.waiting_for_deep()


def test_an_index_failure_or_clear_ends_the_wait(view, monkeypatch):
    for event in (types.SimpleNamespace(kind="failed", vid=None),
                  types.SimpleNamespace(kind="cleared", vid=None)):
        view._deep_asked["v1"] = time.monotonic()
        view._index_events([event])
        assert not view.waiting_for_deep(), event.kind


def test_a_failed_deep_read_job_ends_the_wait(view, monkeypatch, gui_app):
    _with_service(view, monkeypatch, _Service(fail=True))
    monkeypatch.setattr(view, "alert", lambda *a, **k: None)
    view._deep_asked.clear()
    view.read_deep("v1")
    deadline = time.monotonic() + 10
    while view.waiting_for_deep() and time.monotonic() < deadline:
        gui_app.update()
        time.sleep(0.02)
    assert not view.waiting_for_deep()


# --- 8: a folder added at startup shows in the Organizer at once ------------------------------

def test_a_folder_added_at_startup_is_scanned_into_the_organizer(gui_app, monkeypatch, tmp_path):
    from nms_save_vault import gui
    from nms_save_vault.core import discover
    from nms_save_vault.core import state as appstate
    gog = tmp_path / "NMS" / "DefaultUser"
    gog.mkdir(parents=True)
    found = appstate.Source(id="steam-DefaultUser", platform="steam", account="",
                            path=str(gog), label="GOG")
    monkeypatch.setattr(discover, "new_live_sources",
                        lambda st: [s for s in [found] if st.get(s.id) is None])
    monkeypatch.setattr(gui_app, "_save_state_quietly", lambda: None)
    monkeypatch.setattr(gui_app, "_back_up_new_folders", lambda folders: None)
    monkeypatch.setattr(gui_app, "refresh", lambda: None)
    monkeypatch.setattr(gui, "_askyesno", lambda *a, **k: True)
    scans = []
    monkeypatch.setattr(gui_app.organizer_view, "rescan", lambda **k: scans.append(k))
    sources, ui = list(gui_app.state.sources), dict(gui_app.state.ui)
    try:
        gui_app._offer_new_live_folders()
    finally:
        gui_app.state.sources, gui_app.state.ui = sources, ui
    assert scans
