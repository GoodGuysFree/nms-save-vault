# Releasing

How to cut a new versioned release of NMS Save Vault. Windows + PowerShell, with `uv` and
the GitHub CLI (`gh`) on PATH.

## 0. Check the game version

When No Man's Sky has updated, the game-version guard (`core/gameversion.py`) and its tests
need the new game data from the game-file unpacking (see [CONTRIBUTING.md](CONTRIBUTING.md)):
the Steam build, the Xbox package version, and whether both installs are the same game
release. A release note about either platform's game version comes from that data, not from
which saves happen to exist.

## 1. Bump the version

Update the version in all three places (keep them identical):

- `VERSION` (repo root) — the canonical marker
- `src/nms_save_vault/__init__.py` → `__version__`
- `pyproject.toml` → `[project] version`

Then add a row to the table in `docs/version-history.md`, and bump the kit filenames
(`NMSSaveVault-Setup-vX.Y.Z.zip` in `README.md`'s Download section, the Linux and macOS
tarballs in `docs/install.md`) and the test count in `docs/developers.md`.

Then `CHANGELOG.md`: rename its `## Unreleased` section to `## X.Y.Z - YYYY-MM-DD` and start a
new empty `## Unreleased` above it. Each top-level bullet is one short highlight (at most 60
characters, at most 7 of them), and the indented lines under it add the detail.
`CHANGELOG.md` is the full record: a release adds its section and never removes anything
(GGF 2026-11-30).

Then copy `CHANGELOG.md`, from its first version heading to the end, word for word into `TEXT`
in `src/nms_save_vault/ui/changelog.py`. Help > Changelog shows it, and the first time this
version starts the app pops up the highlights of this version and the two before it.
`tests/test_changelog.py` fails until the copy matches, its newest release is this version,
and each highlight is short. The kits ship `CHANGELOG.md` beside the program, so commit it
before building.

## 2. Run the tests, then the kill tests

Both runs take about 10 minutes. NMS Savecraft bundles this core and shares the vault's
state on the same machine (`shared-vault.json` and the `state.json` files), and its tests may
run at the same time as these. Coordinate test runs yourself, or by other means, so that the
two suites never run at once, and check afterwards that the shared state is as it was
(GGF 2026-11-28: neither app's testing may affect the other's).

```pwsh
uv run python tools/hidden_desktop.py uv run --extra dev pytest -n auto
uv run python tools/hidden_desktop.py uv run --extra dev pytest -m killtest -n auto
```

`tools/hidden_desktop.py` runs them where their windows never reach your desktop, at idle
priority, with at most four workers (docs/developers.md, Tests).

The kill tests (`tests/test_kill_safety.py`, about three minutes) run each restore and backup
in a child process and end it the way Task Manager does, at every step it takes and at random
moments, then check what the next start makes of it: the save folder wholly as it was or
wholly as the operation leaves it, nothing settled in silence, no temporary file left, the
vault whole. They are not part of the everyday run. **They gate the release** (GGF 2026-11-28:
"It needs to run every time before we release. We cannot compromise on the user's file
safety"): a run of all of them that passes writes `build/killtest-pass.json`, the digest of
the package as tested, and `build_core.py` and `make_installer_zip.ps1` refuse while the
package differs from it. `uv run python packaging/release_gate.py check` says where it stands.
A kit only for testing by hand is built with `make_installer_zip.ps1 -TestKit` and is never
released.

## 3. Build the installer kit

```pwsh
& packaging\build_portable.ps1       # -> dist\NMSSaveVault\  (always rebuilt from scratch)
& packaging\make_installer_zip.ps1   # -> dist\NMSSaveVault-Setup.zip
```

`make_installer_zip.ps1` always builds `dist\NMSSaveVault\` afresh first, so the zip holds
the code the kill tests passed with (a `-TestKit` zip reuses one that is there). Neither needs a build environment: the
Python runtime is downloaded from python.org and cached under `build\runtime-cache\`, and the
build fails if a download does not match its SHA-256 pinned in `$Pinned` in the script, or any
part of it is not validly signed by the Python Software Foundation. A new Python version needs
its two files' hashes added there.

## 3b. Build the Linux and macOS kits

```pwsh
python packaging\build_posix_kit.py all   # -> build\kits\NMSSaveVault-vX.Y.Z-<os>-<arch>.tar.gz
```

It refuses until the kill tests passed for this code, like the Windows zip; `--test-kit`
builds kits only for testing by hand.

Runs anywhere, Windows included: the bundled interpreter is repacked archive-to-archive, so
POSIX permissions and symlinks survive a build on a machine that has neither. The runtime is
downloaded from python-build-standalone and checked against its SHA-256 pinned in
`PINNED_SHA256` (a new runtime needs its hashes added there, from the release's `SHA256SUMS`),
and the build fails if it does not contain a usable Tcl/Tk **8.6** — the same Tk the Windows
kit ships, so a tester's GUI report is about the port and not about a Tk major version the app
has never run on.

Both kits are untested on real hardware; say so in the release notes until that changes.

## 3c. Build the core library wheel

```pwsh
uv run python packaging\build_core.py   # -> build\core\nms_save_vault_core-X.Y.Z-py3-none-any.whl + its sha256
```

The core alone (`nms_save_vault/__init__.py` and `nms_save_vault/core/`), for apps that share
the vault and bundle it (NMS Savecraft). It is reproducible: the same commit builds the same
bytes anywhere, so put the printed SHA-256 in the release notes and an app can pin it. It
refuses to build while `src/nms_save_vault` differs from the commit. If
`core/api.py` lost a name or changed what one means, `API_VERSION` must have gone up
(`tests/test_core_api.py`); say so in the notes.

Stage a versioned copy (the `releases/` folder is gitignored — local staging only):

```pwsh
New-Item -ItemType Directory -Force releases | Out-Null
Copy-Item dist\NMSSaveVault-Setup.zip releases\NMSSaveVault-Setup-vX.Y.Z.zip -Force
Copy-Item build\kits\NMSSaveVault-vX.Y.Z-*.tar.gz releases\ -Force
Copy-Item build\core\nms_save_vault_core-X.Y.Z-py3-none-any.whl releases\ -Force
```

## 4. Merge, commit & push (no binary)

If the work was done on a feature branch, merge it into `main` first (`git switch main`,
`git merge <branch>`), then commit the version + README changes and push `main`:

```pwsh
git add VERSION pyproject.toml src/nms_save_vault/__init__.py src/nms_save_vault/ui/changelog.py `
        README.md CHANGELOG.md docs/install.md docs/developers.md docs/version-history.md
git commit -m "release: vX.Y.Z"
git push origin main
```

Name the files: never `git add docs/`, which also picks up any local notes kept there.

## 5. Publish the GitHub Release (installer as an asset)

```pwsh
gh release create vX.Y.Z `
  releases\NMSSaveVault-Setup-vX.Y.Z.zip `
  releases\NMSSaveVault-vX.Y.Z-linux-x86_64.tar.gz `
  releases\NMSSaveVault-vX.Y.Z-macos-arm64.tar.gz `
  releases\nms_save_vault_core-X.Y.Z-py3-none-any.whl `
  -R GoodGuysFree/nms-save-vault `
  --target main `
  --title "vX.Y.Z" `
  --notes "<highlights>"
```

The Windows zip must stay the only `.zip` asset (the in-app updater takes the first one);
the core library is a `.whl` for that reason.
The asset filename becomes the public download name, so keep the `-vX.Y.Z` suffix. The
QuickStart link in the README points at `/releases/latest`, so it always resolves to the
newest release automatically.

## A core-only release

When an app that shares the vault (NMS Savecraft) needs a change in the core that does not
change NMS Save Vault for its users, release the core library alone (GGF 2026-11-30):

1. **Number:** the app version with a fourth part: after app 0.6.5 come core 0.6.5.1, 0.6.5.2,
   and so on; the next app release, 0.6.6, is newer than all of them. Set it in the same three
   places as step 1 (`VERSION`, `__init__.py`, `pyproject.toml`). Put the change under
   `## Unreleased` in `CHANGELOG.md`: it ships in the next app release's notes. No version
   history row, no kit names, no What's new (a core-only version shows its app release's).
2. **Test:** step 2 as it is, the kill tests included. The core is where the save safety is.
3. **Build:** step 3c only (`build_core.py`), and stage the wheel in `releases\`.
4. **Commit and push:** `release: core X.Y.Z.N`, naming the files.
5. **Publish** the wheel alone, never as Latest, so the in-app updater and the README's
   download link (both follow the Latest release) never offer it:

```pwsh
gh release create core-vX.Y.Z.N `
  releases\nms_save_vault_core-X.Y.Z.N-py3-none-any.whl `
  -R GoodGuysFree/nms-save-vault `
  --target main `
  --latest=false `
  --title "Core X.Y.Z.N" `
  --notes "<what changed, API_VERSION, the wheel's SHA-256>"
```

Then give the app that asked for it the wheel's name and SHA-256, and the API version.

## Notes

- Binaries are distributed **only** as GitHub Release assets, never committed — `releases/`
  and `dist/` are gitignored. This keeps the repo lean.
- `NMSSaveVault.exe` is a verbatim renamed copy of the Authenticode-signed CPython
  `pythonw.exe`, so Windows raises no unknown-publisher warning. That is the Python
  runtime's own signature, not a signature over this project's code — keep the release
  notes accurate about the difference.
