# For developers

Back to the [README](../README.md).

## Status

Working. Core format/crypto and all operations are verified against real save files and
in a temp sandbox (3573 tests). Xbox / Game Pass writes, including Steam <-> Xbox moves, are
validated in the real game. A read-only content index of every save version (story and Atlas
progress, bases, ships, companions, expeditions, and what changed against the recorded
parent) is kept in a per-machine cache: `nmsvault-cli index status | build | show | changes`.
For support, the environment variable `NMSVAULT_INDEX=off` stops the app running that index
(the Organizer then shows no facts columns); the `ui.index` preference in `state.json` does
the same.

## Requirements

* Python 3.10+ (developed on 3.12), standard library only — no runtime dependencies.
* [uv](https://github.com/astral-sh/uv) for environment management (dev and tests); building
  the distributable needs nothing beyond Windows and an internet connection.

## Dev setup

```pwsh
uv venv
uv pip install -e ".[dev]"
uv run pytest              # serial, about 7 minutes
uv run --extra dev pytest -n 12   # parallel (pytest-xdist), about 45 s; -n auto (one per core) about 40 s, can flake on a busy machine
uv run pytest -m slow      # the long ones: real-data read-only smoke, time budget
```

`uv run --extra dev python tools/make_demo_vault.py <empty folder>` builds a fake NMS world
(Steam and Xbox saves, a vault with six weeks of history, notes, a branch) for screenshots
and demos, and prints the environment variables that make the app see only that world. It
refuses to run inside any real save, package or app folder.

The tests never touch this machine's own folders: each runs with %LOCALAPPDATA%, %APPDATA%,
HOME, the XDG folders and the install folder (state.json, accounts.ini) pointed at temp
folders, and any write under the real ones (Windows, Linux or macOS user folders, the
safety backup) is refused before it happens and fails the test (`tests/conftest.py`).

## The core as a library

`src/nms_save_vault/core` is also bundled by other apps that share
the vault (NMS Savecraft, a save editor in its own repo). It imports nothing outside itself
and the standard library (`tests/test_core_boundary.py`). Such an app uses only
`nms_save_vault.core.api`: it reads, and it writes one way, an edit of a live Steam save and
its undo through `api.open_live()`, made like every Vault write (preserve, journal, check,
rollback, one lock, folders switched off in Vault's settings never written). Its names are pinned by
`tests/test_core_api.py` and versioned by `api.API_VERSION`. An app names itself once with
`api.set_app(...)`, and every vault record after that carries its stamp; an operation that
writes new content also names the versions it made. So
`api.open_history().last_before("nms-savecraft", slot=...)` finds the last version of a
playthrough before that app changed it, and where the vault kept it. The Organizer says
"edited by NMS Savecraft" on the versions that app made (and the game saves made from them)
and on their save file, whether or not that app is installed here. The app finds the vault
chosen here through `shared-vault.json`, which this app writes to its per-user config folder
whenever it saves its settings. Each release
attaches the core alone as a reproducible wheel (`packaging/build_core.py`, RELEASING.md 3c).

See [DESIGN.md](../DESIGN.md) for the architecture and the verified save-format details,
and [RELEASING.md](../RELEASING.md) for how a release is made.
