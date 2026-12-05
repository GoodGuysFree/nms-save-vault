"""The test suite leaves the owner a fast core and runs at most four workers, as NMS Savecraft's
does (GGF 2026-11-30: "Make the test suite always leave at least 1 p-core of the CPU";
2026-12-05: run the tests as it does): see :mod:`tests.cpu_share`."""
from __future__ import annotations

import sys

import pytest

from . import cpu_share


def test_one_of_the_most_performant_cores_is_left():
    # a hybrid CPU: P-cores (class 1) at 0, 1 and 10, E-cores the rest
    hybrid = [(n, n, 1 if n in (0, 1, 10) else 0) for n in range(12)]
    assert cpu_share.spare(hybrid) == set(range(1, 12))
    # two threads a core: both of the P-core's
    smt = [(0, 0, 1), (1, 0, 1), (2, 1, 1), (3, 1, 1), (4, 2, 0)]
    assert cpu_share.spare(smt) == {2, 3, 4}
    # every core alike: one of them
    assert cpu_share.spare([(0, 0, 0), (1, 1, 0), (2, 2, 0)]) == {1, 2}
    # one core: all of it
    assert cpu_share.spare([(0, 0, 0), (1, 0, 0)]) == {0, 1}


def test_at_most_four_workers_unless_said_otherwise():
    assert cpu_share.workers(12, {}) == 4
    assert cpu_share.workers(3, {}) == 3
    assert cpu_share.workers(12, {cpu_share.WORKERS_ENV: "8"}) == 8
    assert cpu_share.workers(12, {cpu_share.WORKERS_ENV: "many"}) == 4
    assert cpu_share.workers(None, {}) is None                  # no xdist: as it is


def test_this_run_has_at_most_four_workers():
    """GGF 2026-11-30: still "I can still do nothing" while the suite ran: the tests' windows
    share the window manager's lock with the user's keyboard, mouse and windows; with 12
    workers its work took 8 times as long, with 4 2.5 times (measured)."""
    import os
    count = os.environ.get("PYTEST_XDIST_WORKER_COUNT")
    if count is None or os.environ.get(cpu_share.WORKERS_ENV):
        pytest.skip("not run by xdist workers, or another number asked for")
    assert int(count) <= cpu_share.MAX_WORKERS


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' CPU sets")
def test_this_run_leaves_a_p_core_and_runs_at_idle_priority():
    """The process running the tests (a pytest-xdist worker inherits it from pytest)."""
    every = cpu_share.cpus()
    if len({core for _n, core, _e in every}) < 2:
        pytest.skip("one core")
    allowed = cpu_share.allowed()
    best = max(e for _n, _c, e in every)
    free = {core for _n, core, e in every if e == best} - \
        {core for n, core, _e in every if n in allowed}
    assert free, "every one of the most performant cores runs tests"
    assert cpu_share.priority() in (cpu_share.IDLE, cpu_share.BELOW_NORMAL)
