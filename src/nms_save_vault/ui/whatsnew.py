"""What's new: shown once, the first time a version starts, on a new install and after an update
alike. It is the highlights of this version and the two before it, each under its heading
(GGF 2026-11-30), taken from the changelog inside the app (ui/changelog.py)."""
from __future__ import annotations

from . import changelog

#: Where state.json's ``ui`` preferences keep the last version whose notes were shown.
SEEN_KEY = "whats_new_seen"

#: How many versions the notes show: this one and the ones just before it.
SHOWN = 3

#: Help's entry that shows the notes again.
MENU_LABEL = "What's new"

#: The notes' last line.
MORE = f"Every release, in detail: Help > {changelog.MENU_LABEL}."

#: What Help shows when this version has no notes (a build between releases).
NO_NOTES = "There are no notes for this version."


def notes_for(version: str) -> str | None:
    """The notes for ``version`` (a core-only release's are its app release's), or None when
    the changelog has no release of it."""
    releases, version = changelog.releases(), changelog.app_release(version)
    at = next((i for i, r in enumerate(releases) if r.version == version), None)
    if at is None:
        return None
    blocks = ["\n".join([changelog.heading(r), *(f"- {h.text}" for h in r.highlights)])
              for r in releases[at:at + SHOWN]]
    return "\n\n".join([*blocks, MORE])


def to_show(prefs: dict, version: str) -> str | None:
    """The notes to pop up now, or None: once per version, and only notes written for it."""
    if prefs.get(SEEN_KEY) == version:
        return None
    return notes_for(version)
