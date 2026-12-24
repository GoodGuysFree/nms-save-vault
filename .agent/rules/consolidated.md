---
trigger: always_on
---

# Consolidated AI Agent Rules for NMS Save Vault

<!--
  This is the single source of truth for how agents work in this project.
-->

NMS Save Vault (`nms-save-vault`) is a Python 3.10+ desktop utility that safely
backs up, catalogs, and manages No Man's Sky save files (Steam and Xbox / Game Pass), giving
effectively unlimited save slots. It ships two front-ends over one safety-checked core: an
`nmsvault-cli` argparse CLI and a Tkinter GUI. The runtime is **standard-library only** (no
third-party runtime dependencies); `pytest` is dev-only, and the distributable has no build
dependency at all — it is the official signed CPython runtime with the app laid out beside it.
Environment and builds are managed with `uv`. The code is GPL-3.0 (parts are a Python port
of the GPL-licensed libNOM.io / NomNom work — see README Credits).

**Windows is the primary platform; Linux (Proton / Steam Deck) and macOS kits exist and run on the same core.** The
save format is identical on all three, so the platform work is discovery, game-detection, packaging
and docs — not format code. Xbox / Game Pass and self-update stay Windows-only. `DESIGN.md` holds the binding decisions (D1–D13), the per-platform
save roots, and the verification ladder; read that section before touching anything
platform-shaped.

## CRITICAL MANDATES (NON-NEGOTIABLE)

- **Commit discipline:** "Done" means committed. When a logical unit of work is complete
  and verified, create a git commit before reporting it done — one logical unit per commit.
  Never commit unverified or partially implemented code. Never commit secrets or local
  artifacts (`.venv/`, `.build-venv/`, `build/`, `dist/`, `releases/`, `*.hg` save files,
  `*.nmsvault`, `vault/`, `sandbox/`, caches). These git rules take precedence over any
  tool's defaults.
- **Work on a clean tree:** before a non-trivial edit, ensure the working tree is clean or
  the user explicitly asked you to layer onto existing changes.
- **Never touch real save data:** the user's live save folders and any manual backups of
  them are sacred (name your own backup folders in `NMSVAULT_TEST_PROTECTED`, and the test
  suite refuses to write there). This covers every platform's
  live roots — `%APPDATA%\HelloGames\NMS\st_<steamid>\` and the Xbox `wgs` folders on
  Windows, `~/Library/Application Support/HelloGames/NMS/` on macOS, and anything under a
  Proton prefix's `…/compatdata/275850/pfx/…/HelloGames/NMS/` on Linux. The agent may read
  them only for read-only inspection and must NEVER write, move, or delete anything in them.
  All write paths are exercised only against temp/sandbox copies (see Testing). A Linux or
  macOS test machine gets its own verified safety backup before any write path runs against
  it, exactly as Windows did.

- **Mind the blast radius:** before any change, ask what else it can reach beyond the job it
  is for - on the user's machine, in their other programs, in their other save folders, in
  what the operating system shows them - and keep that as small as the job allows. The apps
  touch only their own files, the vault and the game's known save locations, by exact path,
  and each write goes only where it belongs (a backup back into its own folder, never the one
  that happens to be selected). It is not a "never touch" rule, but reaching into what
  belongs to another program or to the user's private data has the largest blast radius of
  all - another app's folder or sandbox (macOS `~/Library/Containers`, `Group Containers`),
  other apps' settings or documents, the keychain or credential stores, the registry beyond
  the game's and Steam's own keys - so weigh it, use exact paths, and never scan a folder of
  other programs to find ours. Anything that makes the operating system warn or ask the user
  (macOS "tried to access data from other apps" and other privacy prompts, a firewall, UAC or
  SmartScreen prompt, an antivirus alert) is a defect, even when nothing is read. A feature
  that needs a wider reach asks GGF first, and then the user, in the app, before it runs.
  Judge every change by what it looks like to the user (GGF 2026-12-24: "It's not a 'never
  touch', but we need to be mindful of the 'blast radius' of what we do"; a Mac tester's
  warning was "a big no no", and a GOG backup went into a Steam folder the same day).

## General Principles

- **No emojis** in communication, code, or documentation unless requested.
- **Conciseness:** keep responses, docs, and README brief and direct. No trailing summaries
  the user can read from the diff.
- **Simplicity:** do not over-complicate, over-engineer, or add unrequested features.
  Implement only what is requested or clearly implied — no "helpful" extras.
- **Targeted comments only:** no comments that restate the code. Reserve them for non-obvious
  "why", invariants, or external constraints (byte offsets, format facts, safety reasons).
  Code should be self-explanatory via good naming.

## Coding Standards

- Follow PEP 8. Use meaningful names. Use type hints (the codebase uses
  `from __future__ import annotations` and modern typing throughout) and dataclasses for
  structured state.
- **Defensive programming in moderation:** when an exception is caught and handled, still
  log/surface it with full context. `is_game_running()` returning `None` (unknown) must be
  treated as "warn", not "safe". The user wants visibility into anomalies, not silent
  recovery.
- **Resource management:** always use scoped/`with`-style handling for files and any binary
  streams. Clean up temp/staging files explicitly to prevent leaks.
- **Input validation at boundaries:** validate external/untrusted input (on-disk save/meta
  bytes, `containers.index`, catalog/state JSON, CLI arguments, folder paths) before
  processing — validate the meta header and size cross-checks before trusting a file.
- **Atomic, verified writes:** every write goes stage → validate → `os.replace` swap (see
  `core/safety.py`). Validate by meta header, size cross-checks (`SizeDecompressed` == Σ
  chunk sizes; note `SizeDisk` is unreliable), and sha256 on copies. Copy save **data**
  verbatim — never recompress it.
- **Graceful degradation:** on a transient failure of one item (e.g. one undecodable slot),
  log and continue; never let one failed item take down the whole scan/operation.

## Security and Secrets

- **Never log, print, or hardcode** credentials of any kind. This project has no API keys or
  tokens, but do not introduce any; do not print full user filesystem paths gratuitously.
- The app has no secrets mechanism and no `.env` — keep it that way. Config lives in
  plaintext `state.json` (install dir, else `%LOCALAPPDATA%\NMSSaveVault`); it is user
  config, not a secret, but must never be committed.
- Guard destructive operations: every destructive op auto-snapshots the live state first and
  logs to `oplog.jsonl` for `undo`. Never overwrite or delete a user's persistent save data
  with unguided commands, and never write while `NMS.exe` is running (override only via the
  explicit `--force` path).

## Architecture and Organization

- Source lives in `src/nms_save_vault/`. The safety-checked core is under `core/`
  (`formats`, `slotmap`, `meta`, `lz4_block`, `savedir`, `msstore`, `catalog`, `operations`,
  `safety`, `state`, `discover`, `locations`, `platform`, `aliases`, `playtime`, and the packages
  `store` (version store), `index` (content index), `liveops` (live operations) and `organizer`
  (read model)); `cli.py` (+ `cli_live`, `cli_store`, `index_cli`), `gui.py` and `ui/` (incl.
  `ui/organizer`) are thin front-ends over it. Tests live in `tests/`.
- **Separation of concerns:** keep save-format / crypto / I/O logic in `core/` isolated from
  front-end (CLI/GUI) presentation logic; the front-ends must not reimplement core behavior,
  and one core module should not reach into another's internals. Steam and Xbox (`wgs`)
  format handling stay in their respective modules behind the shared `savedir` model.
- Pass dependencies (paths, sources, config) explicitly; avoid hidden globals. Use design
  patterns only where they reduce complexity — never speculatively.

## Environment and Dependencies

- **Isolated environment is mandatory:** run all commands through the project environment via
  `uv` (`uv run pytest`, `uv run python -m nms_save_vault.cli ...`) or the venv interpreter
  (`.\.venv\Scripts\python.exe`) — never rely on `PATH` resolving to a system interpreter.
  Packaging needs no environment: `packaging\build_portable.ps1` downloads the signed CPython
  runtime from python.org and caches it under `build\runtime-cache\`. Adapt safely in
  CI/containers.
- **Keep the runtime standard-library only.** Do not add a runtime dependency to
  `pyproject.toml` without clear need and user sign-off — "no runtime dependencies" is a
  design guarantee. Dev tooling goes under `[project.optional-dependencies] dev`; build
  tooling under `build`.
- **Distribution is GitHub Releases only (D13) — there is no PyPI package.** So the
  self-contained kit is the only way a user gets the app, and a source checkout is the
  interim on Linux and macOS. Per D4, keep the POSIX kits the same *shape* as the Windows
  one (launcher + `_runtime/app` beside it, `NMSVAULT_PORTABLE_ROOT` exported) so a future
  cross-platform self-updater is a small job rather than a redesign.
- **Write portable code; keep platform specifics at the edges.** Only `locations`, `platform`,
  `msstore`, `safety`, `state`, `theme`, `gui`, `updates` and `packaging/` may branch on the OS —
  everything else stays platform-neutral. Use `pathlib` and `os.replace` (atomic on both
  Windows and POSIX), never string path joins, and never assume case-insensitive filenames.
- **Per D7, resolvers take their environment as an argument.** No function that resolves a
  path reads `os.environ` or `Path.home()` at the point of use; both arrive as parameters
  with real defaults. This is what makes Linux and macOS path logic testable from Windows,
  and it is much cheaper to keep than to retrofit.
- On Windows prefer PowerShell for shell operations; a POSIX shell (such as Git Bash) works
  too. Do not assume either on a target machine — shipped code shells out only
  through the narrow, per-OS helpers in `core/safety.py`.

## Development Workflow

- **Verification-driven:** treat code as broken until tests or a manual check prove
  otherwise. Build and verify in small chunks.
- **Prove the bug, then prove the fix:** for bug fixes, cite the original failure (log line,
  failing test, observed behavior) before patching, then demonstrate it no longer occurs.
- **Evidence over claims:** never say "fixed" without showing the proof.
- **Fix issues immediately** on discovery. No TODOs or placeholders in finished code. If you
  find a separate issue mid-task, flag it rather than silently expanding scope.
- **Use the right tool:** prefer dedicated tool calls (Read, Edit, Grep, Glob) over generic
  shell commands. Use PowerShell for `git` and shell-only operations (`cat`/`sed`/`awk`/
  `ls`/`find` do not exist in PowerShell).

## Testing

- **Testing alongside NMS Savecraft:** NMS Savecraft bundles this core and shares the
  vault's state on the same machine (`shared-vault.json` and the `state.json` files), and its
  tests may run at the same time as these. Coordinate test runs yourself, or by other means,
  so that the two suites never run at once, and check afterwards that the shared state is as
  it was. The same goes for kit and core builds (`build_portable.ps1`, `build_core.py`,
  `make_installer_zip.ps1`) and for a kit handed to someone for a manual test.
- **Framework:** pytest (`testpaths = ["tests"]`, `-q`). Run via `uv run pytest`. Match the
  existing framework; do not introduce a new runner without reason.
- **Risk-based focus:** prioritize the fragile/critical paths — meta XXTEA decrypt/encrypt
  round-trips, slot↔file↔ordinal mapping, LZ4-block decode, catalog/state integrity, and the
  atomic write/validate/undo flow — plus error paths. Skip trivial getters.
- **Isolation:** tests against real saves are strictly **read-only** (see
  `find_live_save_dir` / `live_save_dir` fixture, which skips when absent). All write-path
  tests operate on temp/sandbox copies or synthetic fixtures (`make_wgs_account`) — never
  write to a real save folder or a backup of one.
- **Mock / synthesize** external, environment-specific inputs (the wgs `containers.index`
  layout, live save dirs). Do not mock fast internal utilities like `slotmap` or `lz4_block`;
  test them directly.
- **Do not change production code just to make a test pass** — fix the test or write a better
  one. If the production code is genuinely wrong, fix the production code.
- **Quality over coverage:** one meaningful scenario (a real re-key round-trip) beats many
  shallow assertions.

## Privacy: what stays out of the repository

The repository is public, and everyone who clones it should be able to develop it as its owner
does. So it holds what that takes (the code, the tests, the rules, the docs) and nothing that
belongs only to one person's machine, tools or data. Check every line you add or change
against the definitions below; whatever matches stays out of every commit. If you need to keep
it, keep it in a file git ignores.

1. **The owner's environment:** the names of computers, user accounts and network hosts; the
   addresses and ports of private services; anything that identifies a person except their
   public identity as the author of this project.
2. **Local paths:** absolute paths on any developer's machine (drives, home and temp folders,
   shares, other checkouts). Use a path relative to the repository, an environment variable,
   or plain words. The one exception is `F:\NMS-Unpack`, the game-data workspace, which the
   owner allows by name.
3. **Private tools and their traces:** tools, assistants, agents, services and settings that
   are not part of this repository and not public, their identities, their numbered messages,
   queries and replies, and the notes they keep. Name only what a developer can find in the
   repository or in public.
4. **Identifiers of real data:** values the game or the app assigned to someone's real saves,
   accounts or vault: playthrough, account and vault-entry ids, hashes of their files, exact
   totals that fingerprint a real vault, and the owner's time zone. Tests and examples use
   invented values. The names of saves, ships, bases and places, and counts used as evidence,
   may stay.
5. **Pointers to what is not public:** commits, branches, files, scripts and notes that are not
   in the published repository. If something matters to a reader, put it in the repository;
   otherwise leave the pointer out.
6. **Text that is no longer true once published:** word every statement so it holds for
   whoever reads the published repository.

These stay: credits to public projects and their authors; the owner's public handle, channels
and contact address; the owner's decisions cited by name and date, and review, step and
design ids; game facts; invented test data.

## Pre-Completion Checklist

Before saying "done":
- Save **data** copied verbatim; writes are atomic (stage → validate → swap) and validated
  (header + size cross-checks + sha256); no real save folder or backup of one was
  written to?
- Resources managed via scoped/`with` blocks; temp/staging files cleaned up; no leak?
- No unhandled exception escapes a handler; caught exceptions are surfaced with context;
  `is_game_running() is None` treated as "warn"?
- No secrets or user config/save files (`*.hg`, `state.json`, `vault/`) added, logged, or
  committed; runtime stayed standard-library only?
- Nothing the privacy rules keep out (above) added to a commit, its message included?
- Blast radius checked: nothing the change does reaches beyond its job - outside our own
  files, the vault and the game's known save paths, into another folder than the one it is
  for, or into anything that could make the OS warn or ask the user (see "Mind the blast
  radius")?
- `uv run pytest` passes and `git status` is clean with the commit made?

## Documentation

- **Active rules live here:** `.agent/rules/` is the single source of truth for agent
  behavior. `CLAUDE.md` and `AGENTS.md` in the root are pointers, not content.
- `README.md`, `DESIGN.md` (verified save-format facts + architecture), and `RELEASING.md`
  are the authoritative human docs; keep them accurate when behavior changes.
- **Documents for people are written for people, not agents.** This covers the README,
  `docs/`, `CHANGELOG.md`, What's new and the GitHub release notes: the answer first, plain
  words, short sections and tables, steps where there are steps, detail later or in a linked
  doc, and no internals the reader does not need. The README stays short: what the app does,
  how to get it, why it is safe, platforms, then links into `docs/` (`user-guide.md`,
  `cli.md`, `install.md`, `developers.md`, `version-history.md`). GGF 2026-11-28: "We need
  this to make sense to a human" and "make sure every document we write is written for
  people from now on". Historic records are not rewritten: `docs/version-history.md` keeps
  its old rows as they are ("This is a historic account"); new rows follow this style.
  `CHANGELOG.md` is the full record: add to it, never remove anything (GGF 2026-11-30).
  The What's new popup shows the highlights of its newest three releases.
- **Keep the living facts in sync — do not let them go stale.** Update them in the *same*
  commit as the change: the README's one-liner and **Platforms** table (and the user guide)
  when a platform's support changes; the test count in `docs/developers.md` (the real
  `uv run pytest` total, never a guess); on a release, `docs/version-history.md` and every
  version marker (`VERSION`, `src/nms_save_vault/__init__.py`, `pyproject.toml`, the kit
  filenames in `README.md` and `docs/install.md`). A core-only release (`X.Y.Z.N`, for an app
  that shares the vault, GGF 2026-11-30) changes only `VERSION`, `__init__.py` and
  `pyproject.toml`, and its change waits under Unreleased (RELEASING.md, "A core-only release").
- Treat anything under `archive/` (if present) as stale and superseded by the source code
  and these rules; do not rely on it for current behavior.
