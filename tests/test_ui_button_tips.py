"""Every button whose label alone does not say what it does has a hover text (GGF 2026-12-05:
"tool tips on all buttons where the action isn't obvious")."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from nms_save_vault.ui import buttontips

#: Labels that say it all: these need no hover text.
OBVIOUS = {"Close", "Cancel", "OK", "Save", "Yes", "No", "Dismiss", "Back", "Stop", "Help",
           "Search", "Swap A and B", "Select all", "Unselect all", "< Older", "Newer >",
           "Up", "Down", "Save note", "Install update", "Open download page", "x"}


def _texts():
    for name, value in vars(buttontips).items():
        if name.isupper():
            yield from (value.values() if isinstance(value, dict) else [value])


def test_every_tip_is_one_short_plain_line():
    texts = list(_texts())
    assert len(texts) >= 50
    for text in texts:
        assert text and len(text) <= 200 and "\n" not in text, text
        assert "{" not in text and text.rstrip()[-1] in ".)", text


def _buttons(widget):
    for child in widget.winfo_children():
        if isinstance(child, (ttk.Button, tk.Button)):
            yield child
        yield from _buttons(child)


def test_every_button_of_the_main_window_that_needs_one_has_a_tip(gui_app):
    gui_app.update_idletasks()
    missing = []
    for button in _buttons(gui_app):
        label = str(button.cget("text")).strip()
        if not label or label in OBVIOUS:
            continue
        if getattr(button, "hover_tip", None) is None:
            missing.append(label)
    assert not missing, f"buttons without a hover text: {sorted(set(missing))}"


def test_a_tip_shows_its_text_and_a_disabled_organizer_button_says_why(gui_app):
    from nms_save_vault.ui.tooltip import tip

    button = ttk.Button(gui_app, text="Probe")
    try:
        shown = tip(button, buttontips.THIN)
        assert button.hover_tip is shown and shown.text_for(button, "tip") == buttontips.THIN
    finally:
        button.destroy()
    view = getattr(gui_app, "organizer_view", None)
    if view is None:
        return
    move = view.move_button
    was = view.action_why.get(move, "")
    try:
        view.action_why[move] = ""                   # on: what it does
        assert move.hover_tip.text_for(move, "button") == buttontips.MOVE
        view.action_why[move] = "Pick a save file first."      # off: why
        assert move.hover_tip.text_for(move, "button") == "Pick a save file first."
    finally:
        view.action_why[move] = was
