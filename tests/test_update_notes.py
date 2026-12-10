"""What's new in an update (GGF 2026-12-10): the banner's What's new opens the notes of every
version since this one, read from GitHub, with the update's buttons in the same window. No
network: GitHub's answer is made up."""
from __future__ import annotations

import io
import json
import time

import pytest

from nms_save_vault import __version__, updates
from nms_save_vault.ui import updatenotes


def _release(tag, body="", draft=False, pre=False, date="2026-12-01T10:00:00Z"):
    return {"tag_name": tag, "body": body, "draft": draft, "prerelease": pre,
            "published_at": date}


RELEASES = [_release("v0.9.0", "nine"), _release("v0.8.1", "**Eight** one, `code`"),
            _release("core-v0.8.0.1", "core only"), _release("v0.8.0", "eight", date=""),
            _release("v0.8.2", "draft", draft=True), _release("v0.8.3", "pre", pre=True),
            _release("v0.7.0", "old"), {"tag_name": "v0.8.0.5"}, "junk"]


@pytest.fixture
def github(monkeypatch):
    asked = []

    def urlopen(request, timeout):
        asked.append(request.full_url)
        return io.BytesIO(json.dumps(RELEASES).encode("utf-8"))
    monkeypatch.setattr(updates.urllib.request, "urlopen", urlopen)
    return asked


def test_the_notes_are_every_app_version_since_this_one_up_to_the_offered_one(github):
    notes = updates.fetch_notes("0.7.5", "0.8.1")
    assert [(n.version, n.date, n.body) for n in notes] == [
        ("0.8.1", "2026-12-01", "**Eight** one, `code`"), ("0.8.0.5", "", ""),
        ("0.8.0", "", "eight")]
    assert github == [updates.API_RELEASES]
    assert updates.is_trusted_url(updates.API_RELEASES)


def test_github_that_cannot_be_read_is_an_update_check_error(monkeypatch):
    def down(_request, timeout):
        raise OSError("no network")
    monkeypatch.setattr(updates.urllib.request, "urlopen", down)
    with pytest.raises(updates.UpdateCheckError, match="could not reach GitHub"):
        updates.fetch_notes("0.7.0", "0.8.0")
    monkeypatch.setattr(updates.urllib.request, "urlopen",
                        lambda _r, timeout: io.BytesIO(b'{"message": "x"}'))
    with pytest.raises(updates.UpdateCheckError, match="not a list"):
        updates.fetch_notes("0.7.0", "0.8.0")


def test_the_notes_read_as_plain_text():
    text = ("**What changed**\r\n\r\n\r\n- **Move** your [vault](https://x) with `move()`.\n"
            "## Heading")
    assert updatenotes.plain(text) == ("What changed\n\n- Move your vault with move().\n"
                                       "Heading")


def _wait(app, condition, timeout=15.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        app.update()
        time.sleep(0.005)


@pytest.fixture
def offered(gui_app, monkeypatch):
    release = updates.Release(version="9.9.9", page_url="https://github.com/x",
                              asset_url="https://github.com/x.zip", asset_name="x.zip")
    monkeypatch.setattr(gui_app, "_release", release, raising=False)
    calls = []
    monkeypatch.setattr(gui_app, "on_install_update", lambda confirm=True: calls.append(
        ("install", confirm)))
    monkeypatch.setattr(gui_app, "_open_releases", lambda: calls.append(("page",)))
    gui_app.calls = calls
    yield gui_app
    win = gui_app.__dict__.get("update_notes")
    if win is not None and win.winfo_exists():
        win.destroy()
    gui_app.update()


def _shown(win):
    return win.text.get("1.0", "end")


def test_the_banner_offers_what_s_new_and_the_window_installs_from_there(offered, monkeypatch):
    monkeypatch.setattr(updates, "can_install", lambda _r=None: (True, ""))
    monkeypatch.setattr(updates, "fetch_notes", lambda cur, new: [
        updates.ReleaseNotes("9.9.9", "2026-12-10", "- **Newest**"),
        updates.ReleaseNotes("9.9.8", "", "older")])
    offered._show_update_banner(offered._release)
    assert offered.whats_new_button.winfo_manager() == "pack"
    assert offered.whats_new_button.hover_tip is not None
    win = offered.open_update_notes()
    _wait(offered, lambda: "9.9.8" in _shown(win))
    text = _shown(win)
    assert text.index("Version 9.9.9  (2026-12-10)") < text.index("Version 9.9.8")
    assert "- Newest" in text and __version__ in str(win.head.cget("text"))
    assert str(win.go.cget("text")) == "Install update"
    win.go.invoke()
    assert offered.calls == [("install", False)] and not win.winfo_exists()
    offered._hide_banner()


def test_without_an_install_the_window_opens_the_download_page(offered, monkeypatch):
    monkeypatch.setattr(updates, "can_install", lambda _r=None: (False, "not packaged"))
    monkeypatch.setattr(updates, "fetch_notes", lambda cur, new: [])
    win = offered.open_update_notes()
    _wait(offered, lambda: "no notes" in _shown(win))
    assert str(win.go.cget("text")) == "Open download page"
    win.go.invoke()
    assert offered.calls == [("page",)]


def test_notes_that_cannot_be_read_still_leave_the_choice(offered, monkeypatch):
    monkeypatch.setattr(updates, "can_install", lambda _r=None: (True, ""))

    def down(cur, new):
        raise updates.UpdateCheckError("could not reach GitHub: offline")
    monkeypatch.setattr(updates, "fetch_notes", down)
    win = offered.open_update_notes()
    _wait(offered, lambda: "could not be read" in _shown(win))
    assert win.go.instate(["!disabled"])
    win.cancel()
    assert offered.calls == []
