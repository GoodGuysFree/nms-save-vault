"""A hover text never runs off the screen (a tester's screenshot, 2026-12-05: a live slot's
text was cut at the right edge): a long line wraps, and the box stays inside the monitor's
work area, left of or above the pointer when there is no room right of or below it."""
from __future__ import annotations

from nms_save_vault.ui.tooltip import WRAP, Tooltip, monitor_area, placed

AREA = (0, 0, 1920, 1040)                 # a 1080p monitor with the taskbar at the bottom


def test_with_room_it_goes_below_and_right_of_the_pointer():
    assert placed((100, 100), (300, 80), AREA, (16, 18)) == (116, 118)


def test_near_the_right_edge_it_goes_left_of_the_pointer():
    gx, gy = placed((1800, 100), (500, 80), AREA, (16, 18))
    assert gx + 500 <= 1920 and gx == 1800 - 16 - 500 and gy == 118


def test_near_the_bottom_it_goes_above_the_pointer():
    gx, gy = placed((100, 1000), (300, 120), AREA, (16, 18))
    assert gy + 120 <= 1040 and gy < 1000 and gx == 116


def test_a_box_wider_than_the_room_on_either_side_stays_on_the_monitor():
    gx, gy = placed((900, 500), (1900, 80), AREA, (16, 18))
    assert 0 <= gx and gx + 1900 <= 1920


def test_a_second_monitor_s_area_is_kept_too():
    right_monitor = (1920, 0, 3840, 1040)
    gx, _gy = placed((3800, 300), (400, 60), right_monitor, (16, 18))
    assert 1920 <= gx and gx + 400 <= 3840


def test_a_long_text_wraps_and_the_shown_box_is_inside_the_monitor(gui_app):
    gui_app.update_idletasks()
    tip = Tooltip(gui_app, lambda _w, _k: "word " * 200, key_at=lambda _e: "k")
    left, top, right, bottom = monitor_area(gui_app, 10, 10)
    x, y = right - 5, bottom - 5                  # the pointer in the bottom-right corner
    try:
        tip.row = "k"
        tip._show("k", x, y)
        window = tip.window
        assert window is not None
        window.update_idletasks()
        label = window.winfo_children()[0]
        assert int(label.cget("wraplength")) > 0
        gx, gy = window.winfo_x(), window.winfo_y()
        assert left <= gx and gx + window.winfo_reqwidth() <= right
        assert top <= gy and gy + window.winfo_reqheight() <= bottom
        assert WRAP > 0
    finally:
        tip.hide()
