# For developers

Back to the [README](../README.md). The design and the verified save-format facts are in
[DESIGN.md](../DESIGN.md); how a release is made is in [RELEASING.md](../RELEASING.md).

## Status

Working, with 3793 tests. The save format and every operation are tested against real save
files and in a temporary sandbox. Xbox writes, including moves between Steam and Xbox, are
checked in the real game. Before each release, the kill tests stop every restore and backup at
every step and check the saves come out whole.

## Running from source

Needs Python 3.10 or newer (developed on 3.12) and [uv](https://github.com/astral-sh/uv). The
app uses only the standard library.

```pwsh
uv venv
uv pip install -e ".[dev]"
uv run nmsvault-gui                   # the window
uv run nmsvault-cli status            # the command line
```

## Tests

```pwsh
uv run pytest                         # serial, about 7 minutes
uv run --extra dev pytest -n auto     # parallel (at most four workers), about two minutes
uv run pytest -m slow                 # the long ones: a read-only smoke test on real data, time budget
uv run pytest -m killtest             # the kill tests (required before a release)
```

On Windows, run them on a hidden desktop, so the hundreds of windows the tests open never
flash on yours or take the keyboard: `uv run python tools/hidden_desktop.py uv run --extra dev
pytest -n auto` (`--check` tries one window there). Whatever it starts runs at idle priority.
A run uses at most four workers whatever `-n` says (`NMSVAULT_TEST_WORKERS` sets another
number) and leaves one of the fastest CPU cores free (`tests/cpu_share.py`): each window takes
the window manager's lock that your mouse and keyboard wait on too, so the number of workers is
what keeps the desktop usable.

The tests never touch your own folders. Each one points `%LOCALAPPDATA%`, `%APPDATA%`, `HOME`,
the XDG folders and the install folder at temporary folders, and any write under the real ones
is refused and fails the test (`tests/conftest.py`).

**A demo world.** `uv run --extra dev python tools/make_demo_vault.py <empty folder>` builds
fake Steam and Xbox saves and a vault with six weeks of history, for screenshots and demos. It
prints the environment variables that make the app see only that world, and refuses to run
inside a real save or app folder.

**Support switch.** `NMSVAULT_INDEX=off` (or the `ui.index` preference in `state.json`) stops
the facts index; the Organizer then shows no facts columns.

## The core as a library

`src/nms_save_vault/core` is also bundled by other apps that share the vault, such as NMS
Savecraft, a save editor in its own repo. Each release attaches the core alone as a
reproducible wheel (`packaging/build_core.py`, RELEASING.md 3c).

* It imports nothing but itself and the standard library (`tests/test_core_boundary.py`).
* Other apps use only `nms_save_vault.core.api`. Its names are pinned by
  `tests/test_core_api.py` and versioned by `api.API_VERSION`.
* It reads, and writes one way: an edit of a live save (Steam, GOG or Xbox) and its undo,
  through `api.open_live()`. That write is made like every Vault write: the old save is kept, the
  change is journaled, checked and rolled back on failure, under one lock, and folders
  switched off in the Vault's settings are never written.
* An app names itself once with `api.set_app(...)`, and every vault record after that carries
  its stamp. `api.open_history().last_before("nms-savecraft", slot=...)` then finds the last
  version of a playthrough before that app changed it. The Organizer says "edited by NMS
  Savecraft" on those versions, whether or not that app is installed.
* The app finds the vault chosen here through `shared-vault.json`, which NMS Save Vault writes
  to its per-user settings folder whenever it saves its settings.
