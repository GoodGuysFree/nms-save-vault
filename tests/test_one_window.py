"""NMS Save Vault opens one window at a time (REVIEW_NMSVAULT, GGF 2026-12-11)."""
from __future__ import annotations

import threading

from nms_save_vault import gui
from nms_save_vault.core import platform as host_platform


def test_a_second_window_is_refused_while_the_first_is_open(tmp_path, monkeypatch):
    monkeypatch.setattr(host_platform, "user_cache_dir", lambda host=None: tmp_path)
    seen = []

    def second():
        with gui._one_window() as alone:
            seen.append(alone)

    with gui._one_window() as first:
        assert first is True
        t = threading.Thread(target=second)
        t.start()
        t.join(10)
    assert seen == [False]
    t = threading.Thread(target=second)                     # closed: the next one opens
    t.start()
    t.join(10)
    assert seen == [False, True]


def test_main_says_so_and_opens_no_app(tmp_path, monkeypatch):
    monkeypatch.setattr(host_platform, "user_cache_dir", lambda host=None: tmp_path)
    shown = []
    monkeypatch.setattr(gui, "_showinfo", lambda *a, **k: shown.append(a))
    monkeypatch.setattr(gui, "App", lambda **k: (_ for _ in ()).throw(AssertionError("opened")))
    monkeypatch.setattr(gui.logfile, "configure", lambda *a, **k: None)
    monkeypatch.setattr(gui, "_enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(gui.waiting, "time_callbacks", lambda: None)
    monkeypatch.setattr(gui.aliases, "active", lambda: None)
    fake_root = type("Root", (), {"withdraw": lambda self: None, "destroy": lambda self: None})
    monkeypatch.setattr(gui.tk, "Tk", fake_root)            # no real window in a test
    holding, leave = threading.Event(), threading.Event()

    def other_window():                       # the first window, on a thread of its own
        with gui._one_window():
            holding.set()
            leave.wait(30)

    t = threading.Thread(target=other_window)
    t.start()
    try:
        assert holding.wait(10)
        assert gui.main([]) == 1
    finally:
        leave.set()
        t.join(10)
    assert "already open" in shown[0][1]
