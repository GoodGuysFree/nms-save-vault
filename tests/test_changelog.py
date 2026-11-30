"""The changelog inside the app: CHANGELOG.md's releases, shown by Help > Changelog (GGF
2026-11-30: "Let's add a Help->ChangeLog page") and the source of What's new."""
from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path

from nms_save_vault import __version__
from nms_save_vault.ui import changelog


def _released_part() -> str:
    """CHANGELOG.md from its first version heading on: the releases, without Unreleased."""
    text = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text(encoding="utf-8")
    start = re.search(r"^## \d", text, re.MULTILINE)
    assert start, "CHANGELOG.md has no release"
    return text[start.start():]


def test_the_app_s_copy_is_the_changelog_word_for_word():
    """The app reads no data files at run time, so it carries the text (RELEASING.md step 1)."""
    assert changelog.TEXT.strip() == _released_part().strip()


def test_the_newest_release_is_this_version():
    assert changelog.releases()[0].version == changelog.app_release(__version__)


def test_a_core_only_release_belongs_to_its_app_release():
    """A core-only release (GGF 2026-11-30) numbers X.Y.Z.N and adds no changelog section."""
    assert changelog.app_release("0.6.5.1") == "0.6.5"
    assert changelog.app_release("0.6.5") == "0.6.5"


def test_every_release_has_short_highlights():
    """GGF 2026-11-26: "a bullet list of the highlights", "much shorter per bullet"."""
    for release in changelog.releases():
        assert 1 <= len(release.highlights) <= 7, release.version
        for item in release.highlights:
            assert len(f"- {item.text}") <= 60, item.text


SAMPLE = """\
## 2.0.0 - 2030-02-01

- New thing.
  It does this, and
  that.
- Fixed: old thing.

## 1.0.0 - 2030-01-01

- First release.
  - One detail,
    over two lines.
  - Another detail.
"""


def test_releases_read_both_ways_of_writing_the_detail(monkeypatch):
    monkeypatch.setattr(changelog, "TEXT", SAMPLE)
    new, first = changelog.releases()
    assert (new.version, new.date) == ("2.0.0", "2030-02-01")
    assert [(h.text, h.detail) for h in new.highlights] == [
        ("New thing.", ("It does this, and that.",)),
        ("Fixed: old thing.", ()),
    ]
    assert first.highlights[0].detail == ("One detail, over two lines.", "Another detail.")
    assert changelog.heading(first) == "Version 1.0.0 (2030-01-01)"


# --- the page ---------------------------------------------------------------------------------


def _help_entry(app, label):
    bar = app.menubar
    for i in range(bar.index("end") + 1):
        if bar.entrycget(i, "label") == "Help":
            menu = app.nametowidget(bar.entrycget(i, "menu"))
            break
    else:
        raise AssertionError("no Help menu")
    for i in range(menu.index("end") + 1):
        if menu.type(i) != "separator" and menu.entrycget(i, "label") == label:
            return menu, i
    raise AssertionError(f"no Help entry {label!r}")


def _open_page(app):
    before = set(app._windows())
    menu, i = _help_entry(app, changelog.MENU_LABEL)
    menu.invoke(i)
    app.update()
    new = [w for w in app._windows() if w is not app and w not in before]
    assert len(new) == 1
    win = new[0]
    text = next(w for w in win.winfo_children() if isinstance(w, tk.Text))
    return win, text


def test_help_opens_the_changelog_with_every_release_newest_first(gui_app):
    win, text = _open_page(gui_app)
    try:
        assert win.title() == "NMS Save Vault - Changelog"
        shown = text.get("1.0", "end")
        where = [shown.index(changelog.heading(r)) for r in changelog.releases()]
        assert where == sorted(where)
        for release in changelog.releases():
            for item in release.highlights:
                assert item.text.replace("`", "") in shown
                for paragraph in item.detail:
                    assert paragraph.replace("`", "") in shown
        assert "`" not in shown
        headings = text.tag_ranges("h")
        assert text.get(headings[0], headings[1]).strip() == changelog.heading(
            changelog.releases()[0])
        assert str(text.cget("state")) == "disabled"
    finally:
        win.destroy()


def test_the_changelog_takes_the_keys_and_escape_closes_it(gui_app):
    win, text = _open_page(gui_app)
    assert str(text.cget("takefocus")) in ("1", "True") and "<Key-Prior>" in text.bind()
    win._escape_handler()
    assert not win.winfo_exists()
