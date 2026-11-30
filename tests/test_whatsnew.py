"""What's new: the summary of changes pops up once, the first time a version starts (GGF
2026-11-21: "when a user runs a version for the first time (or after an update) - pop up the
summary of changes in that release"), with the last few versions under their headings (GGF
2026-11-30: "include the last 2-3 versions, with version headings")."""
from __future__ import annotations

import pytest

from nms_save_vault import __version__
from nms_save_vault.ui import changelog, whatsnew

SAMPLE = """\
## 9.9.9 - 2030-04-01

- Newest thing.
  Its detail.

## 9.9.8 - 2030-03-01

- Fixed: a thing.
- Another thing.

## 9.9.7 - 2030-02-01

- Older thing.

## 9.9.6 - 2030-01-01

- Oldest thing.
"""


@pytest.fixture
def sample(monkeypatch):
    monkeypatch.setattr(changelog, "TEXT", SAMPLE)


def test_the_notes_are_this_version_and_the_two_before_it_under_headings(sample):
    assert whatsnew.notes_for("9.9.9") == (
        "Version 9.9.9 (2030-04-01)\n"
        "- Newest thing.\n"
        "\n"
        "Version 9.9.8 (2030-03-01)\n"
        "- Fixed: a thing.\n"
        "- Another thing.\n"
        "\n"
        "Version 9.9.7 (2030-02-01)\n"
        "- Older thing.\n"
        "\n"
        f"{whatsnew.MORE}"
    )


def test_an_older_version_shows_the_ones_before_it_and_no_newer(sample):
    notes = whatsnew.notes_for("9.9.7")
    assert notes.startswith("Version 9.9.7 (2030-02-01)\n- Older thing.\n\nVersion 9.9.6")
    assert "9.9.8" not in notes and "9.9.9" not in notes


def test_the_first_release_shows_alone(sample):
    assert whatsnew.notes_for("9.9.6") == (
        f"Version 9.9.6 (2030-01-01)\n- Oldest thing.\n\n{whatsnew.MORE}")


def test_the_notes_point_to_the_changelog():
    assert changelog.MENU_LABEL in whatsnew.MORE


def test_this_version_has_notes():
    """A release writes its changelog section and copies it into the app (RELEASING.md step 1)."""
    notes = whatsnew.notes_for(__version__)
    assert notes and notes.startswith(f"Version {changelog.app_release(__version__)} (")


def test_a_core_only_version_shows_its_app_release_s_notes(sample):
    """A core-only release (X.Y.Z.N, GGF 2026-11-30) has no changelog section of its own."""
    assert whatsnew.notes_for("9.9.8.1") == whatsnew.notes_for("9.9.8")


def test_shown_the_first_time_a_version_starts(sample):
    notes = whatsnew.notes_for("9.9.9")
    assert whatsnew.to_show({}, "9.9.9") == notes                              # a new install
    assert whatsnew.to_show({whatsnew.SEEN_KEY: "9.9.8"}, "9.9.9") == notes    # an update


def test_not_shown_again_once_seen(sample):
    assert whatsnew.to_show({whatsnew.SEEN_KEY: "9.9.9"}, "9.9.9") is None


def test_not_shown_for_a_version_the_changelog_does_not_have(sample):
    """A build between releases: its changes are still under Unreleased."""
    assert whatsnew.notes_for("9.9.10") is None
    assert whatsnew.to_show({}, "9.9.10") is None


# --- the GUI ---------------------------------------------------------------------------------


@pytest.fixture
def fresh_app(gui_app, monkeypatch):
    """The shared App as if this version had never started, state saving stubbed."""
    from nms_save_vault import gui

    saved = []
    monkeypatch.setattr(gui_app, "_save_state_quietly", lambda: saved.append(dict(gui_app.state.ui)))
    before = gui_app.state.ui.get(whatsnew.SEEN_KEY)
    gui_app.state.ui.pop(whatsnew.SEEN_KEY, None)
    shown = []
    monkeypatch.setattr(gui, "_showinfo", lambda title, text, **k: shown.append((title, text)))
    yield gui_app, shown, saved
    gui_app.state.ui[whatsnew.SEEN_KEY] = before


def test_the_app_shows_the_notes_once_and_records_it(fresh_app):
    app, shown, saved = fresh_app
    app._show_whats_new()
    assert shown == [(f"What's new in v{__version__}", whatsnew.notes_for(__version__))]
    assert app.state.ui[whatsnew.SEEN_KEY] == __version__
    assert saved and saved[-1][whatsnew.SEEN_KEY] == __version__

    app._show_whats_new()                          # the next start of the same version
    assert len(shown) == 1


def _help_menu(app):
    bar = app.menubar
    for i in range(bar.index("end") + 1):
        if bar.entrycget(i, "label") == "Help":
            return app.nametowidget(bar.entrycget(i, "menu"))
    raise AssertionError("no Help menu")


def _invoke_whats_new(app):
    menu = _help_menu(app)
    for i in range(menu.index("end") + 1):
        if menu.type(i) != "separator" and menu.entrycget(i, "label") == whatsnew.MENU_LABEL:
            menu.invoke(i)
            return
    raise AssertionError(f"no Help entry {whatsnew.MENU_LABEL!r}")


def test_help_shows_the_notes_again_once_seen(fresh_app):
    """GGF 2026-11-21: "Do add a help menu entry"."""
    app, shown, _saved = fresh_app
    app.state.ui[whatsnew.SEEN_KEY] = __version__
    _invoke_whats_new(app)
    assert shown == [(f"What's new in v{__version__}", whatsnew.notes_for(__version__))]


def test_help_says_so_when_this_version_has_no_notes(fresh_app, monkeypatch):
    app, shown, _saved = fresh_app
    monkeypatch.setattr(changelog, "TEXT", SAMPLE)
    _invoke_whats_new(app)
    assert shown == [(f"What's new in v{__version__}", whatsnew.NO_NOTES)]


def test_the_notes_come_before_the_update_question(fresh_app, monkeypatch):
    """Both are startup dialogs; one at a time, the release's news first."""
    app, shown, _saved = fresh_app
    order = []
    monkeypatch.setattr(app, "_show_whats_new", lambda: order.append("whats_new"))
    monkeypatch.setattr(app, "_startup_update_check", lambda: order.append("update_check"))
    monkeypatch.setattr(app, "_offer_new_live_folders", lambda: None)
    app._startup_dialogs()
    assert order == ["whats_new", "update_check"]
