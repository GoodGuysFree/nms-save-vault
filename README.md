# NMS Save Vault

Safe backup, catalog, and slot management for **No Man's Sky** (PC — Steam, GOG and Xbox /
Game Pass) save files — designed to give you effectively
unlimited save slots beyond the game's 15. See [Platform support](#platform-support).

## Video

[![Watch the video on YouTube](https://img.youtube.com/vi/j2Rs282A-wA/maxresdefault.jpg)](https://youtu.be/j2Rs282A-wA)
*The Organizer in action: [watch on YouTube](https://youtu.be/j2Rs282A-wA).*

## Screenshots

All data below is invented (a demo world, not anyone's saves).

[![Organizer: every save file on one line, its versions and branches, live slots and what is inside](docs/img/organizer.png)](docs/img/organizer.png)
*The Organizer: one line per save file, versions and a branch, both platforms' live slots, and the facts read from inside the save.*

[![Move to live: the replace preview](docs/img/move-to-live.png)](docs/img/move-to-live.png)
*Move to live: what goes in, what goes to the vault first, and what the slot will hold.*

[![History of one save with a branch and what changed](docs/img/history.png)](docs/img/history.png)
*History: the recorded branches of one save, and what changed since the version it comes from.*

[![Live saves and backups](docs/img/live-and-backups.png)](docs/img/live-and-backups.png)
*Live saves and backups: the classic tab, with every backup in the vault.*

## QuickStart

**Just want to run it? No Python needed.** Download the ready-to-use Windows kit from the
[**latest release**](https://github.com/GoodGuysFree/nms-save-vault/releases/latest) — grab
`NMSSaveVault-Setup-v0.6.2.zip` under **Assets**.

Extract the zip, open the `NMSSaveVault` folder and run **`NMSSaveVault.exe`**. That is the
whole thing — Python and Tkinter are bundled, nothing is installed, and because the app
starts through a signed copy of the official Python runtime rather than an unsigned custom
`.exe`, Windows should not warn about an unknown publisher. Want Desktop / Start-Menu
shortcuts? `install.bat` in the zip adds them. Full details under
[Run it](#run-it-windows-no-python-needed); every version is on the
[Releases](https://github.com/GoodGuysFree/nms-save-vault/releases) page.

## The Organizer

The **Organizer** tab (Ctrl+1) is the easy way to see and move your saves. It shows **every
save file as one line** - live or only in the vault - and a `>` opens its **versions**. Live
markers show which slot of your Steam and Xbox folders holds each one. Facts columns (story
and Atlas progress, bases, ships, companions, play time and more) are read from the saves and
shown for each version. Chips, Find, sorting and a column chooser narrow the list.

* **Move to live / Replace with / Swap / Keep a copy / Undo.** Put a version into a live
  slot, pick the version for a slot, exchange two slots, or keep a copy of a live slot in the
  vault. **The save being replaced always goes to the vault first**, every move is checked
  and rolled back exactly if it is wrong, and each one has an **Undo**. The app **never
  empties a slot**: where a slot would end up empty it shows the steps to do it yourself.
* **History, Compare, Notes and Pins.** **History** lists a save file's versions and what
  changed between them; **Compare** puts two versions side by side (Ctrl+click two versions
  in History or under a save file in the table, then **Compare...**); **Notes** keeps a note
  per save file and a label, comment and lock per version (in the vault, never in the save);
  a **Pin** stops the app suggesting that save's slot for another save.
* **Search...** finds text anywhere in the vault: save file names, notes, labels and comments,
  and what the saves hold - bases and the galaxy each is in, ships, companions, the freighter,
  multi-tools, settlements, expeditions. Pick **In: Base galaxy** and type a galaxy to see
  which save files have bases there. Each result says where to look (a live slot such as S9
  or X4, else Vault); double-click it to show it in the table.
* **Corrections.** If the app linked two saves wrongly, say where a version **comes from**,
  **Combine** two save files into one, or **Split** one apart. Each can be undone, and none
  touches a save file.
* **No backup yet** marks a version that exists only in a live folder; hover any chip, marker
  or column title for a plain-words explanation.
* **Orphan corvette layouts** marks a save that holds a corvette interior no corvette owns. That
  usually happens when a save editor deleted a corvette but left its interior behind. The app
  only reports it and never changes what is inside a save. An experimental, unsupported
  remover with its own warnings is in [`tools/orphan_corvettes/`](tools/orphan_corvettes/README.md).
* **One-time vault upgrade.** Moves in the Organizer need the version store. **Tools > Vault
  upgrade** (or `nmsvault-cli store upgrade`) does it once: the vault is copied aside first, and
  **Undo the vault upgrade** goes back. Older app versions cannot read an upgraded vault.
  Details in [the vault format and the upgrade](#the-vault-format-and-the-upgrade).
* **After a game update** run `nmsvault-cli selftest`: it reads every live save and vault version
  in memory, writes nothing and reports what it could not understand. A save written by a
  newer game than the app knows is flagged `GAME_NEWER`, and the app refuses to move it
  rather than guess.
* **Steam <-> Xbox moves** work in Move to live: the data is copied unchanged, only the small
  info file is converted, the game takes ownership at your first save there, and you confirm once
  because it is another account. Into an occupied slot, the old save goes to the vault first.

On the command line the same features are: `saves`, `versions`, `board`, `history`,
`lineage`, `place`, `swap`, `keep`, `undo`, `ops`, `recover`, `index`, `store` and
`selftest`. Options go after the command:

```pwsh
nmsvault-cli saves --vault D:\Vault                 # every save file, one line each
nmsvault-cli versions "Main Save" --vault D:\Vault  # its versions
nmsvault-cli history "Main Save" --vault D:\Vault   # what changed between them
nmsvault-cli swap steam:3 steam:9 --vault D:\Vault
nmsvault-cli selftest --vault D:\Vault
```

The full list is under [Usage](#usage).

## What it does

1. **Full backup / restore** — snapshot the entire live save folder, and restore any
   snapshot (always auto-backing-up the current state first). **File → Back up all live
   folders now** backs up every enabled live folder (Steam, GOG, Xbox) in one go, no questions.
2. **Catalog + per-slot operations** — browse every backup and the saves inside it by
   name/mode/play-time/date; lift a single slot aside; and repopulate any live slot from
   any save in any cataloged backup (re-keying the meta when the slot number differs).
   You can also inspect a slot's two saves (the Auto-Save and the Restore-Point)
   individually and force either one to become the newest. The app **only replaces**, it
   never empties a slot: **Empty a slot** shows the steps to do it yourself (they differ for
   Steam Cloud, Steam without Cloud and Xbox) and first offers to keep a copy of the slot in
   the vault.
3. **Live operations** - every write into a live slot (put a save there, swap two slots,
   make the other save load, put an extract back) is one checked operation: what the slot
   held is kept in the vault first, both positions are always written (a slot never holds
   two different saves), the result is validated and rolled back exactly if it is wrong,
   an interrupted one is recovered at the next start, and each one has its own **Undo**.
   After a game launch the app looks again and tells you if Steam Cloud or Xbox sync put
   the old save back. The whole-folder restore is the **panic restore** (below).
4. **Import** — register an existing manual backup folder into the catalog, or import an
   entire copied Save Vault folder: it compares that vault's entries with yours and offers
   to copy the new ones in or index them in place (idempotent — re-importing is harmless).
   A vault that has a version store of its own is **merged** into yours (see below).
5. **Account display names** — give each account a name of your choosing and the app shows
   that instead of the real id everywhere, so a screenshot or a screen-share never exposes
   your `st_<steamid64>` or Xbox `<xuid>_<titleid>`. See
   [Account display names](#account-display-names).
6. **Total play time** — how long you have actually played, counted once per playthrough
   rather than once per file: the two saves in a slot, every dated backup of them, and the
   same run carried to another platform by the NMS cloud all fold into a single row, and
   the highest play time wins. **Play time...** in the GUI, `nmsvault-cli playtime` on the CLI.
   The same identity drives **Save file** above the backups: pick a save (listed with the
   names it had before) or right-click a slot, and the backups narrow to every copy of it,
   renamed or moved, so its backup history reads top to bottom.
7. **Know what you are looking at** — each slot's two saves are named for what they are
   (**Auto-Save** vs **Restore-Point**), the difficulty preset is shown by name, Xbox saves
   report their cloud sync state, and hovering any row explains it. See
   [The two saves in every slot](#the-two-saves-in-every-slot).

## Why it's safe

* The save **data** file is copied **verbatim** — never recompressed — so it can't drift.
* Only the small 432-byte **meta** is transformed (XXTEA re-encryption / timestamp edit).
* Every live write keeps what it replaces in the vault first, auto-snapshots the folder,
  writes atomically (stage → validate → swap), validates by header + size cross-checks +
  hashes, rolls itself back exactly when the check fails, and refuses to run while the game
  is open. The app never deletes a save: it only replaces.
* Every auto-snapshot is kept. In the version store a snapshot costs only the files that
  changed; an older vault still in plain folders adds a full copy of the live folder
  (roughly 40-65 MB) per live write until it is upgraded.

## The vault format and the upgrade

A new vault starts in the version store: files are kept once by content, so a backup that
changed one file costs only that file. An older vault keeps each backup as a plain folder
until **Tools > Vault upgrade** (or `nmsvault-cli store upgrade`) moves it to the store. The upgrade
only runs when you ask, first makes a
verified copy of the whole vault next to it (`<vault>.pre-store-<UTC>`, so you need that much
free space), and never touches your live saves.

* **Older app versions cannot open an upgraded vault.** Update every PC that uses it first.
* **Undo the vault upgrade** (`nmsvault-cli store rollback`) goes back to plain folders with
  everything made since, and moves the store next to the vault; the copy is not changed.
* Delete the copy and the moved store yourself, when you no longer need them.
* **Free old backup folders** (Tools menu, or `nmsvault-cli store free-old-folders`) deletes the
  plain folders that were folded into the store, to give the disk space back. It only runs when
  you ask: the command shows what it would free and deletes nothing until you add `--yes`. A full
  check of the store runs first and any damage stops it before anything is deleted. A folder
  that changed after the fold, your hand-made backup folders, the live folders and the
  pre-upgrade copy are never touched. Every backup stays listed, and Undo the vault upgrade
  still works while the copy exists. If it is interrupted, run it again.
* **Thin the vault...** (the button by the Backups list, or Tools; `nmsvault-cli store thin`)
  deletes old backups by a schedule, only when you ask. Of each save file it keeps every save
  of the last 7 days, then one a day until 30 days, one a week until 6 months, one a month after
  that, and always the newest; what you pinned, named or wrote a note on stays, and so does what
  an undo still needs ([docs/thinning.md](docs/thinning.md)). It first lists every backup that
  would go (date, kind, its saves, the space it frees, why), each ticked, and what stays that
  the schedule alone would drop; nothing is deleted until you press **Delete N entries**
  (`--dry-run` only lists, the command asks y/N unless `--yes`). **Pin** (right-click a backup
  in the Backups list, or a version in History) keeps one for good. **Tools > Settings...** sets
  a size at which the status bar reminds you to thin; the reminder never deletes anything. A run
  that stopped part-way is finished at the next start.
* **Importing a vault that has a version store** merges it: its stored files and backups are
  copied in and checked, and what you already have is skipped, so importing the same vault again
  (for example a copy on a USB drive) adds only what is new. A backup whose name you already use
  for something else is imported as `<name>-m1`. The source is only read.

See [DESIGN.md](DESIGN.md) for the architecture and the verified save-format details.

## Platform support

| Platform | Status |
|---|---|
| **Steam** (Windows) | **Supported and tested** — the primary target. |
| **GOG.com** (Windows) | **Supported** — read on a real GOG install (the official GOG release of 7.15.1); backups, moves and edits tested on copies of its saves. GOG writes the *identical* Steam save format into `%AppData%\HelloGames\NMS\DefaultUser`; the app finds that folder by itself and, since 0.5.0, counts it as its own platform: **GOG** (slots G1-G15, backups `full-gog-…`, a GOG filter in the Organizer, its own game-version check). |
| **Epic Games Store** | **No release known.** No Epic version of No Man's Sky could be found, and neither libNOM.io nor NomNom knows one. A PC build that writes the Steam format into `DefaultUser` is picked up as GOG. |
| **Microsoft Store / Xbox Game Pass** (Windows) | **Supported** — read *and* write, and Steam ↔ Xbox moves in the Organizer; see [Xbox / Game Pass](#xbox--game-pass-read-and-write). |
| **Steam Deck / Linux** (Proton) | **Runs on real hardware.** The portable Linux kit has been launched on a Linux desktop and finds the Proton prefix in every Steam library (Flatpak, Snap and a Deck's SD card included). Not yet exercised across the full backup / restore round-trip by anyone but the author. |
| **macOS** (native, Apple Silicon) | **Should work — untested.** A portable `.app` kit now builds, and auto-discovery finds `~/Library/Application Support/HelloGames/NMS`. Nobody has run it on a real Mac yet. |

**GOG.** The on-disk files are byte-for-byte the same Steam format this tool already reads and
writes, and the `DefaultUser` folder is found automatically (an existing install picks it up
with **Rescan**). If GOG Galaxy's cloud saves are on, treat them like Steam Cloud: use the app
with the game closed, and if Galaxy asks at the next launch which copy to keep, keep the one on
this PC. **If you play on GOG,** reports of how it went are welcome:
[open an issue or discussion](https://github.com/GoodGuysFree/nms-save-vault/issues).

## Run it on Linux, Steam Deck or macOS

Both platforms have a portable kit on the
[latest release](https://github.com/GoodGuysFree/nms-save-vault/releases/latest):

| Platform | Asset |
|---|---|
| Linux / Steam Deck (x86_64) | `NMSSaveVault-v0.6.2-linux-x86_64.tar.gz` |
| macOS (Apple Silicon) | `NMSSaveVault-v0.6.2-macos-arm64.tar.gz` |

### Read this first: back up your saves by hand

**Copy your save folder somewhere safe before you run this program for the first time.** Not
"probably should" — *do it*. On Windows this tool has months of real use behind it. On Linux it
has been launched a handful of times, and **on macOS it has never been run at all**. The safety
machinery is identical on every platform — it refuses to write while the game is running,
snapshots the live folder before every destructive operation, writes atomically and verifies by
hash — but none of that has been *proven* on your platform yet, and your save folder is not the
place to find out.

```sh
# Linux (Proton). If the game is on a second drive or an SD card the path differs -- run
# ./nmsvault-cli status first, it prints the folder it found, and copy that one.
cp -a ~/.local/share/Steam/steamapps/compatdata/275850/pfx/drive_c/users/steamuser/AppData/Roaming/HelloGames/NMS \
      ~/nms-save-backup-$(date +%F)

# macOS
cp -a ~/Library/Application\ Support/HelloGames/NMS ~/nms-save-backup-$(date +%F)
```

Then check the copy is not empty — `ls ~/nms-save-backup-*/st_*/` should list `save*.hg` and
`mf_save*.hg` files — and keep it until you are satisfied nothing is wrong. To roll back: close
the game, delete the live folder's contents, and copy your backup back over it.

Steam Cloud is a *sync*, not a backup: it will happily replace a good save with whatever it
saw last. It is not a substitute for the copy above.

### Then run it

```sh
tar -xzf NMSSaveVault-v0.6.2-linux-x86_64.tar.gz
cd NMSSaveVault
./NMSSaveVault          # the app;  ./nmsvault-cli status  for the command line
```

On macOS, open `NMSSaveVault.app` — **right-click it and choose Open the first time**, because
it is not signed by a registered Apple developer. Keep it inside the folder it arrived in; it
uses the `_runtime` folder beside it.

Each kit is self-contained: Python and Tk are bundled, nothing is installed, and nothing
outside the folder it unpacks into is written unless you ask. Config goes to
`~/.config/NMSSaveVault` on Linux and `~/Library/Application Support/NMSSaveVault` on macOS.
Delete the folder to be rid of it. You can also build the kits yourself with
`python packaging/build_posix_kit.py all` — that runs on any OS, Windows included.

**Please report how it went**, working or not —
[open an issue](https://github.com/GoodGuysFree/nms-save-vault/issues). The single most useful
line to include is the output of:

```sh
./_runtime/python/bin/python3 -c "import tkinter; print(tkinter.TkVersion); tkinter.Tk()"
```

One known constraint: the bundled Tk is built without Xft, so it falls back to X11 core fonts
and can only draw ISO8859-1. Every string the app displays is therefore plain ASCII, and
`tests/test_ui_text.py` keeps it that way.

## Run it (Windows, no Python needed)

Download **`NMSSaveVault-Setup-v0.6.2.zip`** from the
[**Releases**](https://github.com/GoodGuysFree/nms-save-vault/releases) page (under the
release's **Assets**) and extract it. Open the `NMSSaveVault` folder and run
**`NMSSaveVault.exe`** — that is all. Everything (Python + Tkinter) is bundled, nothing is
installed, and the config (`state.json`, `accounts.ini`) is written beside the program, so the folder is
self-contained: move it, put it on a USB stick, delete it to be rid of it. Beside the GUI
launcher sits `nmsvault-cli.exe`, the same tool on the command line (see [Usage](#usage)).

### Optional: shortcuts and a tidy install folder

Would rather have it on the Start Menu? Run **`install.bat`** from the zip. It copies the
`NMSSaveVault` folder to `%LOCALAPPDATA%\Programs\NMSSaveVault` and asks whether to add a
Desktop shortcut and/or a Start Menu entry; if you decline both it leaves a `vault.bat`
launcher there instead. Installing over an older version keeps your config. To undo it, run
**`uninstall.bat`** — it deletes the app, its config, and the shortcuts, leaving your game
saves and backups / vault untouched. No registry entries or admin rights either way.

Windows tags everything that came out of a downloaded zip, and can prompt about a `.bat` on
that basis alone. Running `NMSSaveVault.exe` directly avoids that entirely.

### Why there's no unknown-publisher warning

`NMSSaveVault.exe` is a verbatim renamed copy of the Authenticode-signed `pythonw.exe`
published by the Python Software Foundation, so Windows starts a signed binary it already
trusts instead of an unsigned custom one. Renaming a file does not affect its signature —
check for yourself:

```pwsh
Get-AuthenticodeSignature .\NMSSaveVault\NMSSaveVault.exe
# Status: Valid   SignerCertificate: CN=Python Software Foundation, ...
```

Nothing is patched into it — that would void the signature — so the app is dispatched from
`_runtime\sitecustomize.py`, which Python imports during startup. The trade-off is that the
launcher is not self-contained: it only works beside its `_runtime` folder and the `.dll`
files that ship with it. `install.bat`'s shortcuts use the app's own icon, so Python's shows
only on the file in the folder itself.

This is the genuine article being trusted, not this project's code being vouched for: it
removes the warning, but signing *this* app would need a paid certificate.

### Building the distributable yourself

```pwsh
pwsh -ExecutionPolicy Bypass -File packaging\build_portable.ps1     # -> dist\NMSSaveVault\
pwsh -ExecutionPolicy Bypass -File packaging\make_installer_zip.ps1 # -> dist\NMSSaveVault-Setup.zip
```

`build_portable.ps1` downloads the official runtime from python.org (the embeddable package,
plus `tcltk.msi` for Tkinter, which that package omits), caches both under
`build\runtime-cache\`, refuses to package anything not validly signed by the Python Software
Foundation, and lays the result out around a copy of `src\nms_save_vault`. Nothing needs to be
installed to build it.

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

**The core as a library.** `src/nms_save_vault/core` is also bundled by other apps that share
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

## Auto-configuration

On first run the app **auto-detects** every save folder on the PC and records them in a
small config file, `state.json`, kept **in the install directory next to the executable**
(so the config is portable with the program; from source it falls back to
`%LOCALAPPDATA%\NMSSaveVault`):

* Each canonical `st_<steamid64>` folder directly under the NMS root is a **live** source
  (writable). Two Steam accounts → two live sources.
* GOG's `DefaultUser` folder directly under the NMS root is a **live** source too (writable),
  named **GOG**.
* Each Xbox / Game Pass `wgs` account folder is a **live** source, writable within Xbox.
* Any *other* save folder under the NMS root — a hand-pasted `st_… - Copy`, a renamed or
  dated folder — is treated as an **in-place backup**, not a live target.

The classic tab shows the two groups separately (**\* LIVE SAVES** vs **\# BACKUPS**),
highlights the active write target, and badges an Xbox folder read-only only when it has no
save index. Use **Rescan** (GUI) or
`nmsvault-cli sources --rescan` (CLI) to pick up a new account or backup later; your manual
edits to the config are preserved. Discovery is strictly read-only.

## Account display names

Save folders are named after the account that owns them, so the raw id would otherwise show
up in folder names, paths, source labels and operation messages throughout both front-ends.
Map each account to a name of your choosing and the app shows only that name — everywhere:

* **GUI:** **Accounts…** on the toolbar of the *Live saves and backups* tab, or *Live → Accounts…* in the menu bar on either tab (right-clicking a row on the *Live saves and backups* tab offers it too).
* **CLI:** `nmsvault-cli accounts` lists them; `nmsvault-cli accounts --set <id>="Main"` sets one and
  `--clear <id>` removes it.

Those two places are the *only* ones that still show the real identifiers — they are where
you configure them. The mapping is a plain `accounts.ini` beside `state.json`, safe to edit
by hand:

```ini
[accounts]
76561198000000001 = Main
0009000000000001_29070100B936489ABCE8B9AF3980429C = Xbox
```

Clearing a name shows the real id again. This is **display only** — `state.json`,
`catalog.json` and every path the app opens keep the real identifiers, so nothing about how
saves are found or written changes. If `accounts.ini` cannot be parsed the app stops with an
error rather than falling back to showing the ids you asked it to hide.

## The two saves in every slot

Every save slot holds **two** saves, and they are not interchangeable — the game keeps them
apart so that neither overwrites the other:

| | What writes it |
|---|---|
| **Auto-Save** | The game, by itself, every few minutes. |
| **Restore-Point** | You: leaving your ship, or using a save point, a save beacon, or a point-of-interest save. |

**Either can be the newer one.** Exit your ship a minute after an auto-save and the
Restore-Point is ahead; play a long stretch in your ship and the Auto-Save is. The app marks
the one the game will actually load with `*`, and **Promote** forces the other to be it.

Which file is which is fixed by position, not guesswork: `save.hg`, `save3.hg`, `save5.hg` …
are auto-saves and `save2.hg`, `save4.hg` … are restore points. The reference library
`libNOM.io` derives it the same way (`SaveType = SaveTypeEnum(CollectionIndex % 2)`), which
is why the Xbox containers are named `Slot<N>Auto` / `Slot<N>Manual` on disk.

**Difficulty** is the save's difficulty preset — Normal, Creative, Custom, Relaxed, Survival,
Permadeath. (Saves written before the Waypoint update stored this as a *game mode* instead,
so for those the old value is shown. Waypoint made difficulty freely configurable and the
game has written "Normal" into the old field for every save ever since, which is why it is no
longer worth showing on its own.)

**Cloud sync.** Xbox / Game Pass records a sync state per save (`Synced`, `Modified`,
`Created`), shown in the Status column. Steam has no per-save equivalent — Steam Cloud syncs
the whole folder, and `steam_autocloud.vdf` holds only an account id — so a Steam folder is
reported as cloud-enabled at folder level and no per-save state is invented.

## What each row can do

Right-click anything and you get exactly the actions that make sense for it. Nothing is
offered that cannot work, and nothing sensible is missing.

| You right-clicked | You can |
|---|---|
| **A live save folder** | Back it up · make it the active write target · copy a save into one of its slots · restore the newest snapshot of the whole folder (panic restore) |
| **A live slot** | **Replace it with a save from anywhere** · copy it into another live slot · extract it to the vault · **the steps to empty it yourself** (after offering to keep a copy in the vault) · show its history |
| **One of the two saves in a live slot** | All of the above, plus **Promote** — make *that* save the one the game loads |
| **A backup** (full / snapshot / imported / in-place) | Restore all of it slot by slot (the panic restore: slots it lacks are left alone, nothing is deleted) · **Pin** / Unpin it (thinning never deletes a pinned backup) |
| **A single-slot extract** | Put it back in its own slot · **or** copy it into any live slot you choose |
| **A slot inside a backup, or either save in it** | Copy it into the same-numbered live slot · copy it into a slot you choose · extract it to the vault · show its history |

**Copying always shows both ends.** Pick a slot in a backup and it is the source; pick a
live slot and it is the destination. Either way the same window opens, naming what is
being copied and listing every live slot with what is currently in it, so you can see what
you are about to replace before anything is written. Either end can be changed there, so
it never matters which way round you were thinking.

Copying is **slot-granular**: a slot's two saves (the Auto-Save and the Restore-Point)
travel together, and each meta is re-keyed for the destination slot number. Promote is the
per-save action — it changes *which* of a slot's two saves the game loads.

## Appearance and updates

**Tabs.** Under the menu bar the window has two tabs: **Organizer** (**Ctrl+1**) and **Live
saves and backups** (**Ctrl+2**; the two panes described above, as they have always been).
The keys (or **View**) switch, and the app reopens the tab you used last (`state.json`,
`ui.last_view`).

**No backup yet** (Organizer tab): a version that exists only in the live save folder; no
backup in the vault holds it, so overwriting the slot would lose it. Back up, or let a move
keep it. Hovering the words explains this.

**The Organizer tab** shows every save file once - live or only in the vault - with its
versions under a `>`: first the ones the app saw connected (its own moves, the live slot,
consecutive backups), then the rest by date; nothing is guessed. Filter chips (Live, Vault
only, Steam, Xbox, On both, Has note, Pinned, No backup yet, Expedition), Find, sortable
columns and a column chooser. On the right, your live slots as one or two lists (any of
your Steam accounts and Xbox, chosen in the selectors); an empty slot warns that Steam Cloud
or Xbox sync may fill it again (the app never empties a slot). Below them, the selection's
details; **Notes...** keeps a note per save file (with every earlier revision) and a label,
comment and lock per version, in the vault and never in the save files. Moving a
version into a live slot is described in [The Organizer](#the-organizer).

**Theme.** **View > Theme** offers **Light**, **Dark**, or **System**, which
follows your Windows light/dark setting. Your choice is remembered in `state.json`. (Light
keeps the native Windows widget styling the app has always had; dark switches to a
fully-colourable widget theme, because the native one ignores colour settings.) In the dark
theme on Windows the menu bar is drawn inside the window; Alt, F10 and Alt+letter work the same.

**Font size.** **Ctrl+plus** and **Ctrl+minus** (the main keys or the numeric keypad) scale
every font in the window, from 70% to 200% of your system's own size (**Ctrl+0** goes back
to 100%). Tree rows grow with the text, and the size is remembered in `state.json` as
`font_scale`. Every toolbar action is also in the menu bar (File, Edit, View, Live, Tools,
Help), so the keyboard reaches it at any window size.

**Update checks are opt-in.** The first run asks whether the app may check for new versions.
If you say yes, it asks GitHub **once a day, on startup**, whether a newer release exists and
shows a bar at the top when there is one. Nothing about you or your saves is sent, and nothing
is downloaded until you ask for it — this is the only thing the app uses the network for.
**Tools → Check for updates…** checks immediately; **Tools → Check for updates automatically**
turns the daily check on or off. The answer lives in `state.json` as `update_check` (`ask` / `on` / `off`).

**Installing an update.** The bar's **Install update** button does the whole thing: it
downloads the release zip from GitHub, checks that the program inside it is a validly signed
Python Software Foundation binary and declares the version it promised, and only then closes
the app, swaps the files and reopens on the new version. Your `state.json`, `accounts.ini`,
vault and saves are never touched — they are not in the zip.

A running program cannot overwrite its own files, so the swap is done by a small script the
app writes to your temp folder and starts on its way out. That script is deliberately
paranoid: it waits until the launcher can actually be deleted (Windows refuses to delete a
running program, which is the only reliable proof the app has gone), keeps the old `_runtime`
aside until the copy succeeds, and puts everything back if anything fails. If it cannot
proceed it changes nothing and says so. Failures are logged to `%TEMP%\nmsvault-update-*.log`.

Only the packaged app can update itself; running from a source checkout the button is not
offered, and **Open download page** is there instead.

## Usage

Both front-ends share the same safety-checked core. The live folder and a vault folder
(default: a `_SaveVault` sibling of `st_<id>`) come from the config (or are auto-detected);
override with `--live`/`--vault`. In the GUI, **File → Choose vault folder…** picks another vault (or
starts a new one in an empty folder) and remembers it. Put them after the command
(`nmsvault-cli.exe saves --vault D:\Vault`): the packaged `nmsvault-cli.exe` is Python's own launcher,
which rejects an option placed before the command.

GUI:

```pwsh
nmsvault-gui        # or: python -m nms_save_vault.gui
```

CLI (a source install also has `nmsvault`, the older name of `nmsvault-cli`):

```pwsh
nmsvault-cli status                          # live folder + 15 slots, both saves each
nmsvault-cli sources [--rescan]              # configured live sources (Steam/Xbox accounts)
nmsvault-cli list                            # the backups in the vault
nmsvault-cli playtime                        # total play time, one row per playthrough
nmsvault-cli discover --add                  # find backup folders under the Steam NMS folder, add them in place
nmsvault-cli backup --label "before update"  # full snapshot into the vault
nmsvault-cli extract 9 --label "main"        # lift slot 9 aside
nmsvault-cli clear steam:9                   # the steps to empty a live slot yourself (deletes nothing)
nmsvault-cli place steam:3 --from <id> --src-slot 9 [--member A|B] [--yes --confirm CODE]
                                         # put a save into a live slot; what it replaces is kept first
nmsvault-cli swap steam:3 steam:9            # exchange two occupied slots
nmsvault-cli keep steam:9                    # copy a live slot into the vault, changing nothing live
nmsvault-cli ops steam:9                     # the moves made to a slot, newest first
nmsvault-cli undo [--to steam:9 | --op <op-id>]   # undo a move of one slot (it can be undone again)
nmsvault-cli recover [--op <op-id> --choice forward|back|leave]   # an interrupted move
nmsvault-cli repopulate --from <id|folder> --src-slot 9 --to-slot 3   # the same as place, for old scripts
nmsvault-cli promote --slot 9 --member B     # make B (the restore-point) the save the game loads
nmsvault-cli panic-restore [<entry-id>]      # a whole snapshot / backup back, slot by slot
nmsvault-cli restore <entry-id>              # an extract goes back to its slot; a backup is a panic restore
                                         #   (keeps the account data; --with-accountdata rolls it back too)
nmsvault-cli undo --whole-folder             # restore the newest snapshot of this folder (panic restore)
nmsvault-cli verify [live|<id>|<folder>]    # a backup id works for the version store too
nmsvault-cli accounts [--set <id>=NAME] [--clear <id>]   # hide the real account ids
nmsvault-cli saves [--sort play_time] [--live-only] [--find TEXT] [--json]   # every save file, one line each
nmsvault-cli versions "Main Save" [--all]   # its versions (key ones; --all every one), or a slot: S9
nmsvault-cli board                           # the 15 slots of every live folder
nmsvault-cli note S9 --set "Next: Atlas"     # a save file's note (--append, --history);
                                         #   a version's: --label/--comment/--pin
nmsvault-cli pin S9 [--off]                  # never suggest that save's slot for another save
nmsvault-cli scan                            # record what the live slots hold now
nmsvault-cli organizer bootstrap [--dry-run] # read in the history of an existing vault
nmsvault-cli import <path> [--copy] [--label L]   # register a save folder, or a whole copied vault
nmsvault-cli show <entry-id|live>            # the slots of one backup
nmsvault-cli history "Main Save" [--key|--all] [--json]   # what changed between its versions
nmsvault-cli lineage list                    # corrections: also set-parent, comes-from, unrelated,
                                         #   combine, uncombine, split, unsplit, undo
nmsvault-cli store upgrade                   # one-time vault upgrade; also fold, copy-in,
                                         #   free-old-folders, rollback, fsck
nmsvault-cli store thin [--dry-run] [--yes]  # delete old backups by the schedule (lists them, then asks)
nmsvault-cli index status                    # the content index; also build, show, changes
nmsvault-cli selftest                        # read-only: does the app understand every save?
```

A live slot is `steam:7` or `S7`, `gog:7` or `G7`, `xbox:4` or `X4` (the organizer's own badges), or
`steam:<account>:7` / `S2.7` when there is more than one account; every command takes both
forms. `--live` and `--vault` must name something that exists (a new vault is started only by
`backup`, `import` and `extract`); errors print one plain line on stderr (set
`NMSVAULT_DEBUG=1` for the full trace). Exit codes: 0 done; 1 an error, a refusal, a declined
prompt, or `verify`/`selftest` finding a problem; 2 the game is running, a blocked move plan, or
a command-line usage error; 3 a feature not available yet. Every live write needs the vault upgraded to the version store, checks the game is
closed (`--force` only answers "could not tell"; a running game always refuses), keeps what it
replaces in the vault, auto-snapshots the folder, writes atomically, validates, rolls itself
back exactly on a failed check, and is journaled (`<vault>/organizer/ops.jsonl`) and logged to
`oplog.jsonl`. The commands print the plan's warnings and ask; a non-interactive run needs
`--yes` plus `--confirm CODE` for each confirmation the plan names. Live writes wait for one
another (one window at a time). Listing commands never write the vault; `scan`, notes and
pins do, and only there.

## Xbox / Game Pass (read **and write**)

Microsoft Store / Xbox Game Pass saves (the `wgs` container format under
`%LOCALAPPDATA%\Packages\HelloGames.NoMansSky_bs190hzg1sesy\SystemAppData\wgs`) are fully
supported: `verify` / `import` / the GUI show their slots, names, play times and
summaries just like Steam saves. `discover` looks for backup folders under the Steam NMS
folder only; a live Xbox folder holds live saves and is not searched. Point any command at
the account folder:

```pwsh
nmsvault-cli verify "<...>\SystemAppData\wgs\<accountfolder>"
nmsvault-cli backup --live "<...>\SystemAppData\wgs\<accountfolder>"   # a backup of the Xbox saves
```

**Same-platform writes are supported** — backup, restore, per-slot extract / repopulate, and
promote all work within Xbox, exactly as for Steam (every write keeps what it replaces and
auto-snapshots first, so `undo` works). The wgs writer rotates the blob GUIDs, updates only the changed saves' records
in `containers.index` (with the correct sync state), and copies the save data verbatim — it follows the layout used by
[libNOM.io](https://github.com/zencq/libNOM.io) (see Credits).

The game now also keeps a plain copy of each save in `SystemAppData\xgs\<accountfolder>\`
(`Slot3Auto\data`, `Slot3Auto\meta`, …). Every write the vault makes to `wgs` is mirrored
there, so the two never disagree. An account that has only `xgs` (no `wgs`) is shown
read-only.

**Cross-platform transfer (Steam ↔ Xbox)** works in the Organizer (Move to live, or
`nmsvault-cli place`): the save data is copied unchanged and only the small meta file is converted.
The classic Backups view does not do it and points to the Organizer.

> First time writing to a real Game Pass save? Close the game, and keep the auto-snapshot
> (the app makes one before every write) — or take a full backup first.

## Recommended workflow (Steam Cloud)

No Man's Sky uses Steam Cloud, which syncs the `st_<id>` folder. To avoid cloud conflicts:

1. **Fully close the game** before any write operation (the app blocks writes while
   `NMS.exe` is running).
2. Make your changes (restore / repopulate / promote).
3. Launch the game. If Steam shows a cloud conflict, choose the **local** copy.

**Deleting is the exception, and the app does not do it.** Steam's manifest still lists a
save it has uploaded, so a file that is merely *missing* locally is downloaded again at the
next launch: an emptied slot comes back. Overwrites are safe (a changed file is seen as a
change, and the app stamps every live write with the current time so the cloud copy never
looks newer), so the app only replaces. To empty a slot yourself (**Empty a slot** or
`nmsvault-cli clear` shows these):

1. Steam → No Man's Sky → Properties → General → turn off **Keep game saves in the Steam
   Cloud**.
2. With the game closed, delete the four files of the slot in the save folder.
3. Launch the game, check the slot is gone, quit.
4. Turn Cloud back on; if Steam asks, keep the **local** copy.

On Xbox / Game Pass a slot is emptied in the game's own load menu (the app cannot edit slot
records by hand), then let Xbox sync finish.

The vault lives outside `st_<id>`, so it is never scanned by the game or synced by Steam.

## Status

Working. Core format/crypto and all operations are verified against the real save files and
in a temp sandbox (3573 tests). Xbox / Game Pass saves are supported for reading **and**
writing, including Steam ↔ Xbox moves (validated in the real game) — verified against a real install (reads) and synthetic `wgs` fixtures
(writes). A full file-copy safety backup of the live folder was made before development
(`<safety backup>`). The Organizer is in (see above); a
read-only content index of every save version (story and Atlas progress, bases, ships,
companions, expeditions, and what changed against the recorded parent) is kept in a
per-machine cache and available as `nmsvault-cli index status | build | show | changes`.
For support, setting the environment variable `NMSVAULT_INDEX=off` stops the app running that
index (the Organizer then shows no facts columns); the `ui.index` preference in `state.json`
does the same.

## Version history

| Version | Date | Highlights |
|---|---|---|
| **0.6.2** | 2026-11-28 | **For apps sharing the vault.** NMS Savecraft starts faster: the core tells from its journal alone whether a change was cut off (`writes_open()`; additive, API version 1). A change NMS Savecraft made is named as its change, not a move, with a plain local time. |
| **0.6.1** | 2026-11-28 | **For apps sharing the vault.** NMS Savecraft can now say what the recovery of an interrupted change did by itself, as NMS Save Vault does (`LiveSession.settled()` in the core; additive, API version 1). |
| **0.6.0** | 2026-11-28 | **Hardening.** A restore or backup stopped by a crash, End task or a power cut is always finished or put back at the next start, its account data with it (Steam, GOG and Xbox), and the app says what it did; every file it replaces is on the disk before it goes on. Before each release an automatic test kills every restore and backup at every step and at random moments and checks the saves come out whole. A cut-off copy into an old vault is removed and named. The waiting pointer shows in every window. A copy of the app run from a development folder no longer changes where other apps find the vault, and a missing settings file says where it was expected. |
| **0.5.1** | 2026-11-26 | **Xbox 7.15 and new save folders.** Xbox saves from the 7.15 update are supported (the Xbox game is not the Steam build, so the app waited for an Xbox save from it). A save folder the settings do not list yet, such as a GOG install, is offered at startup, and adding it backs it up at once. The Organizer's Live buttons no longer creep right on each click. A CHANGELOG.md now ships with the app, and What's new is its short highlights. |
| **0.5.0** | 2026-11-26 | **GOG, as its own platform.** The GOG edition is supported live and in the vault, and counted on its own, never as Steam: its slots read G1-G15 in purple, its backups are named `full-gog-…`, the Organizer has a GOG filter beside Steam and Xbox ("On both" is now "On several"), and a save live on Steam and GOG shows each copy's progress ("GOG behind 2h"). Moves, restores and edits work in the GOG folder; moving between Steam and GOG asks first, as between two accounts. GOG's game version is checked on its own, so a save from a newer game is not put where GOG's game would load it. The core library (`.whl`) judges a save in GOG's folder by GOG's game version and adds the GOG Galaxy note to a plan there. |
| **0.4.4** | 2026-11-25 | **The new game version.** Saves from the No Man's Sky update of 2026-11-25 on Steam are supported; before, the app refused them as written by a newer game version. Xbox / Game Pass follows when its game update arrives. **Faster writes:** apps that share the vault and bundle the core library (`.whl`) write and apply edits to a save faster: each new save is checked once instead of twice, a batch of edits already proven on a save is not proven again, and the LZ4 C library does the compression work when the app bundles it (the pure-Python code stays the fallback). |
| **0.4.3** | 2026-11-23 | **It shows when it is working.** When something takes a moment, the pointer says so: the hourglass while the window waits (a refresh scanning the live folders, the playthrough report, closing, Discover, Rescan, choosing a vault, the History graph, ...), and the arrow with the hourglass while a job runs in the background and the window still answers. A handler that keeps the window waiting a second or more is logged by name. **Safer writes:** a file the vault writes is tried again for a moment when Windows holds it open (an antivirus scan, the indexer, Steam Cloud); a vault upgrade cut off as it started no longer leaves a vault that will not open; a backup made during a thinning no longer fails as "damaged"; restoring the account data writes its two files together or neither; a journal line cut off by a crash can no longer leave two records with the same number. The core library (`.whl`) carries the same write fixes. |
| **0.4.2** | 2026-11-22 | **Filters and what's new.** Above the backups, "Type" lists only one type of backup (full, snapshot, ...) and "Pin" only the pinned or unpinned ones; both combine with "Save file". The first time a new version starts it shows what changed, and Help > What's new in this version shows it again. The updater no longer opens a console window while it installs; since the running version starts the updater, this shows from the update after this one. |
| **0.4.1** | 2026-11-21 | **Thinning the vault.** Thin the vault... lists every backup it would delete, each one ticked, and nothing is deleted until you press Delete. It follows a schedule: every backup from the last 7 days, then one a day, one a week and one a month. The newest backup of each save always stays, and so do pinned, named and noted backups and anything an undo still needs. A size reminder shows in Settings and the status bar. A run that was interrupted is finished the next time the app starts, the operations log says "thinned on <date>", and `nmsvault-cli store thin` does the same from the command line. A version's lock is now called its pin everywhere (`note --pin` / `--unpin`). The core library (`.whl`) gains thinning, pins, the vault's size and `ASSET_VOLATILE` for apps that share the vault. |
| **0.4.0** | 2026-11-16 | **The whole-folder restore.** Its plan lists the slots one per row and names each save once, two playthroughs that share a name included, and it asks about the account data once. It keeps what it replaces in one snapshot, "before restoring the whole folder", instead of a backup per slot as well, and keeps that snapshot only when it holds every slot as planned. A save the game made into an empty slot after a write was planned now stops that write as stale; before, it was overwritten and kept only in the snapshot. |
| **0.3.10** | 2026-11-10 | **A write stays its folder's.** A save folder is journaled with where it is, so when a second folder of the same name is listed later (a copy, a second Proton prefix), earlier writes stay in the right slot's history and their undo puts back the folder they were written to. A restore that brings back the account data writes it under the same one-writer-at-a-time lock as every other write. The core library (`.whl`) gains what NMS Savecraft uses to unlock account rewards, give a copied base or settlement its new owner, and duplicate a save into an empty slot as a new playthrough. |
| **0.3.9** | 2026-11-10 | **The cross-save warning works.** The game writes the account file as plain text, not as a save; NMS Save Vault read it as a save, so it never knew whether cross-save was on and the warning about it could not show. The orphaned-corvette tool now finds a corvette's interior the way the game does (by its ship slot). Saves NMS Savecraft edits in a copied save folder stay in that folder's history, and its undo puts back the folder the change was written to. The core library (`.whl`) gains what NMS Savecraft uses to copy a corvette's interior and read the account's rewards. |
| **0.3.8** | 2026-11-09 | **Xbox saves from game 7.14.** Xbox / Game Pass saves written by game 7.14 can be moved again, and saves cross between Steam and Xbox again: the Xbox app was checked to be the same game release as the Steam one that 0.3.7 already handles. The core library (`.whl`) can also write several changes NMS Savecraft held as one. |
| **0.3.7** | 2026-11-09 | **Game update 7.14.** Steam saves written by game 7.14 can be moved, restored, swapped and undone again; 0.3.6 refused them as "written by a newer game version". Xbox saves stay at 7.13 until the Xbox app updates, and a save crosses between Steam and Xbox only when both platforms' games can load it. The Organizer marks versions another app (NMS Savecraft) made, and the window notices when another app changed the vault. The core library (`.whl`) now carries the write side NMS Savecraft uses. |
| **0.3.6** | 2026-11-08 | **Antivirus and shortcuts.** The check for whether the game is running no longer starts a hidden Windows tool (`tasklist`): it asks Windows directly. Behaviour-watching antivirus such as Bitdefender can mistake a hidden tool like that for malware. `install.bat` asks Windows where the Desktop and Start Menu are, so the shortcuts land on the real ones when OneDrive has moved them, and it says so when it cannot make one. |
| **0.3.5** | 2026-11-07 | **Xbox saves from the early-November game update.** Xbox / Game Pass saves written by the game since its early-November update can be moved again. The Xbox install was checked to be the same game release as the Steam one that 0.3.4 already handles. |
| **0.3.4** | 2026-11-07 | **The early-November game update, and orphan corvette layouts.** Steam saves written by the game since its early-November update can be moved again; 0.3.3 refused them as "written by a newer game version". The Organizer now says **orphan corvette layouts** on a save that holds a corvette interior no corvette owns, usually left behind when a save editor deleted a corvette. It only reports this and never changes the save. The facts of every version are read once more in the background after updating. |
| **0.3.3** | 2026-10-31 | **The latest game update.** Steam saves written by the game since its late-October update can be moved, restored, swapped and undone again; 0.3.2 refused them as "written by a newer game version". Xbox saves from that update stay refused until one has been checked. |
| **0.3.2** | 2026-10-30 | **Search, Compare from the table, back up everything.** **Search...** in the Organizer finds text anywhere in the vault - save file names, notes, labels, and what the saves hold (bases and the galaxy each is in, ships, companions, freighter, multi-tools, settlements, expeditions) - and says where each result is (S9, X4 or Vault); **In: Base galaxy** answers which save files have bases in a galaxy. Ctrl+click two versions under a save file and press **Compare...**. **File > Back up all live folders now** backs up every live folder at once, no questions. |
| **0.3.1** | 2026-10-21 | **GOG.** The `DefaultUser` folder GOG writes (the Steam format) is found automatically as a live source named **GOG**: its slots read G1-G15 (`gog:7` or `G7` on the command line), and moves between GOG, Steam and Xbox work like moves between two Steam accounts, with the same "another account" confirmation. Emptying a GOG slot gives GOG Galaxy's steps and warns that its cloud saves may put a save back. |
| **0.3.0** | 2026-10-19 | **The Organizer.** A new tab that shows every save file as one line with its versions, live markers and facts; Move to live, Replace with, Swap, Keep a copy and Undo (the replaced save always goes to the vault first); Steam <-> Xbox moves; History, Compare, Notes, Pins and corrections; new vaults start in the version store, and **Tools > Vault upgrade** moves an older one (older app versions cannot open a vault made or upgraded by 0.3.0); **Free old backup folders** gives the old folders' disk space back; importing a copied vault in the new format merges only what is new; the dark theme now draws the menu bar in the window; `nmsvault-cli selftest`; and the matching CLI commands. |
| **0.2.8** | 2026-10-02 | **Xbox: keep the game's new `xgs` save copy in step.** The game now also keeps a plain copy of each Xbox save in `SystemAppData\xgs`, beside `wgs`. The vault only wrote `wgs`, so a promote, clear, repopulate, restore or undo left the game a stale `xgs` copy; every write now updates both. An account that has only `xgs` is shown read-only. |
| **0.2.7** | 2026-09-26 | **Filter backups by save file.** A save's history was scattered: the same run sits in a different slot in one backup than in the next, and a rename makes its old copies look like somebody else's. The new **Save file** dropdown above the backups lists every save that has a backup, under its current name and the names it had before (here, *SHIPSTOGIVE-1400QS - was: ShipsToGive-2400qs*), with its platforms, play time and backup count. Pick one, or right-click any slot or save in either pane and choose **Show this save's history**, and the backups narrow to every copy of that run - renamed, moved, or carried to another platform by the NMS cloud - each opened to just the slot holding it, newest first. **All saves** clears it. It uses the same game-written save id as **Play time**, so it costs no extra decoding. |
| **0.2.6** | 2026-09-19 | **Total play time.** How long have you actually played? Counting files cannot answer that: each playthrough exists twice in its slot (Auto-Save and Restore-Point), again in every dated backup in the vault, and - because an NMS cloud save carries a run to a linked account on another platform - once more under a second platform entirely. 821 save files here are 29 playthroughs. **Play time...** (toolbar) and `nmsvault-cli playtime` fold every copy onto one row and count the highest play time of the copies, since play time only ever goes up. Identity is the game's own: the u64 the Steam meta carries at `OFF_SLOT_IDENTIFIER`, which is the same number the save data holds as `WmU` - it survives a rename, a move to another slot, and the trip through the cloud to another platform. Xbox metas leave that field 0, so an Xbox save is identified from its data blob instead, cached per file so the second run costs nothing. Saves older than the field are matched on their name and the report says how many those were. Also: `lz4_block` now reads the unframed container of pre-Waypoint Xbox saves - one bare LZ4 block with no chunk headers - which previously decoded to nothing. |
| **0.2.5** | 2026-09-19 | **Fix: Steam Cloud put a cleared slot straight back.** Reported after a clear looked like it worked: the slot was gone in the app, and there again in the game. Steam's Auto-Cloud manifest still lists every `save*.hg` it has uploaded, so a file that is merely *missing* locally is downloaded again at the next launch - nothing inside the save folder can stop that. The clear confirmation now says so before you believe the slot is gone, and gives the sequence that does work: turn off **Keep game saves in the Steam Cloud**, clear the slot, launch and quit the game, turn Cloud back on. The same comparison was quietly threatening restores, which *do* sync: `repopulate_slot` and `restore_full` stamped the live file with the backup's original mtime, so Steam judged its own copy the newer one and could overwrite what had just been restored. Under Cloud a live write now carries the write time; without Cloud the save keeps the age it had. Xbox / Game Pass was right already - a cleared record stays in `containers.index` flagged `Deleted`, which is the cloud's instruction to remove it. |
| **0.2.4** | 2026-09-17 | **Ctrl+plus / Ctrl+minus change the font size.** The window drew at whatever size Windows picked and there was no way to change it, which is a problem on a high-DPI screen and a different problem on a TV. Both keys now step the whole UI between 70% and 200% of your system size - the main keys or the numeric keypad - and the tree rows grow with the text rather than clipping it, because the row height was already derived from the font metrics. The size is remembered in `state.json` as `font_scale`, exactly like the theme is, so the app reopens the way you left it. It works by resizing Tk's *named* fonts, which every widget in the app draws with, so one keystroke moves everything at once; the five labels that had hardcoded their own point size - the pane titles, the bold group and active rows, the tooltip and the Accounts headings - would have stayed put, so they now name app-defined fonts that scale with the rest. |
| **0.2.3** | 2026-09-13 | **Fix: Clear slot refused every row you could offer it.** Reported within the hour: "no matter what I try, I get this error" - *Clear empties one of your LIVE slots, so it needs a live one*, on a slot and on either save inside it alike. The right-click menu narrows a save row to its slot before handing it to an action, because clearing is slot-granular, and the dict it built for that carried the folder and the slot number but not the flag saying the slot is **live** - so Clear, the one action that checks it, concluded the row was a backup and bounced it. The toolbar button worked, which is exactly why it shipped: the tests asserted the menu *offered* Clear, and asserted the handler cleared when handed a row, but never clicked the entry to see what the menu actually passed. They now invoke the menu entry itself. |
| **0.2.2** | 2026-09-13 | **Clear a slot.** Freeing a live slot meant extracting it and then deleting the files by hand, which is exactly the moment to delete the wrong one. **Clear slot** does it from the app - toolbar, or right-click any live slot - and before it does, it goes looking for the most recently made copy of *that slot* in the vault and compares its play time with the live save's. If the live save is further on, or if the vault has no copy of the slot at all, it says so in the confirmation and asks again, because that gap is precisely what clearing would cost you. The live folder never counts as its own backup, even when it is catalogued in place - that would answer "backed up" by pointing at the very save about to be deleted. Like every other write, the live state is auto-snapshotted first, so **Undo** brings the slot straight back. Xbox / Game Pass clears the same way: the `containers.index` record is kept and flagged `Deleted`, as the Xbox app itself does, so the cloud copy is told to go rather than being re-synced back down - and writing into the slot again un-deletes it. On the CLI: `nmsvault-cli clear <slot> [--yes]`. |
| **0.2.1** | 2026-09-07 | **The themes actually theme now.** Reported from Linux: "the dark theme isn't great, the buttons don't highlight properly". They did not. A ttk widget picks its colours per *state* — active, pressed, disabled, focus, readonly — and the app only ever set the base colour, so everything else kept `clam`'s own defaults, which were chosen for a light grey theme. Buttons were inert under the pointer, a disabled button's label vanished into its background, and the readonly **Active live** and **Theme** pickers drew dark text on a dark field with the value stuck in a permanent selection highlight. Every interactive widget is now mapped for every state, and buttons, entries, scrollbars, checkboxes and the progress bar are flat rather than bevelled. Light mode on Linux also stops using Tk's `default` theme — X11 has no native ttk theme, and that fallback is a Motif-era look that ignores much of what is set on it — so both palettes use `clam` there. Windows and macOS keep their native look in light mode, unchanged. Tree rows gained a little height, derived from the font so it survives any DPI. The palettes now carry explicit hover / pressed / disabled / accent colours, and `tests/test_theme.py` checks every text pair against WCAG 2.1 contrast rather than trusting an eyeball. |
| **0.2.0** | 2026-09-07 | **Linux and macOS.** The save format is identical on all three platforms, so nothing about how saves are read or written changed — what was missing was knowing where to look, and something to download. Discovery now returns *several* save roots instead of one, because Linux has no native build: the game runs under Proton and its saves sit inside whichever Steam library holds the install, so the app probes the five places Steam installs itself (Flatpak and Snap included), parses each `libraryfolders.vdf` for libraries on other drives and a Steam Deck's SD card, and deduplicates by real path since those roots are largely symlinks to each other. macOS reads `~/Library/Application Support/HelloGames/NMS` plus any App Store container. Config now lands where each OS expects it (`~/.config`, `~/Library/Application Support`, `%LOCALAPPDATA%`) and a vault never defaults into a Proton prefix, which Steam can delete and recreate. **Portable kits for both**, built by `packaging/build_posix_kit.py` from a checksum-verified python-build-standalone runtime, with a double-clickable `.app` on macOS. **The UI is now ASCII**: the bundled Tk is built without Xft, so it falls back to X11 core fonts and rendered every em dash and ellipsis as garbage on a real Linux desktop. Xbox / Game Pass stays Windows-only, and self-updating stays Windows-only for now. Windows behaviour is unchanged throughout. |
| **0.1.2** | 2026-08-22 | **Updates install themselves.** The update bar's new **Install update** button downloads the release from GitHub, verifies it, then closes the app, swaps the files and reopens on the new version - no browser, no zip, no install.bat. The download URL is pinned to GitHub hosts (including across the redirect), the extracted launcher must be a validly signed Python Software Foundation binary and must declare the version that was promised, and the zip is rejected if any entry would write outside the folder it is unpacked into. Because a running program cannot overwrite itself, the swap is handed to a script that waits until the launcher can actually be deleted - the only reliable proof the app has exited - keeps the old `_runtime` aside until the copy succeeds, and restores everything if it does not. Your config, vault and saves are untouched. **The window title now shows the version.** |
| **0.1.1** | 2026-08-22 | **Fix: the two panes shared row identity.** Tk numbers rows per widget, so both panes emit `I001`, `I002`, … and the row-metadata map was keyed by that id alone — the backups pane, populated second, overwrote the live pane's. Right-clicking a live folder built a menu for a *backup*, and its tooltip showed the backup's text. Metadata is now keyed per pane. **The action model was rebuilt around what you selected.** Copying a slot has a source and a destination, but the UI only ever asked "Destination live slot (1-15):" with the source implied — so an extract could only go back to its own slot, selecting a save inside a backup answered "Select a source slot" (a save *is* a source — it resolves to its slot), and selecting a live slot only offered to copy it away, never to fill it. Copying now opens a window naming **both ends**, either changeable, listing every live slot with what is currently in it so you can see what you are about to replace; the source picker offers every occupied slot in every live folder and backup. Right-click menus now offer exactly what each row supports — see [What each row can do](#what-each-row-can-do). |
| **0.1.0** | 2026-08-22 | **First milestone release.** Identical code to 0.0.10 — this is the 0.0.x line promoted to a round number now that the app knows what it is showing you and the last data-losing edge has been closed. Rolling up everything since 0.0.7: **account display names** (0.0.8) so a screenshot never exposes your `st_<steamid64>` or Xbox `<xuid>_<titleid>`; the two saves in each slot **named for what they are** — Auto-Save vs Restore-Point — plus a real **Difficulty** column, per-save **Xbox cloud sync state**, and hover tooltips throughout; **live saves and backups split into two panes** with sortable backup columns; a **Light / Dark / System theme**; an **opt-in update check** (0.0.9); and the fix for **restoring a single-slot extract deleting every other save** (0.0.10). |
| **0.0.10** | 2026-08-22 | **Fix: restoring a single-slot extract wiped every other save.** An extract is one slot lifted aside, but Restore ran it through the *full* restore path, which mirrors — so every live file not in the one-slot extract, including `accountdata.hg`, was deleted, and the folder was left holding only that slot. Restoring an extract now puts that slot back into **its own slot** and touches nothing else. The dangerous call is refused in the core, not merely avoided by the UI, so no front-end can reach it. The menu and the confirmation now say which of the two things will happen — a backup replaces the folder, an extract restores one slot — and a full restore states how many slots it holds and that anything not in it is removed. **Undo now explains itself:** it used to answer every failure with "no undoable operation found in the op log"; it now distinguishes nothing-done-yet, nothing-to-undo (Backup / Extract / Import only add to the vault and never change live saves), and a snapshot that has gone missing. |
| **0.0.9** | 2026-08-22 | **You can tell what you are looking at.** A slot's two saves are no longer "A" and "B": they are named for what the game actually uses them for — the periodic **Auto-Save** and the **Restore-Point** written when you leave your ship or use a save point / beacon / POI save. Either can be the newer one, and the app marks whichever the game will load. The **Mode** column, which printed `1` on every row because Waypoint retired that field, is now **Difficulty** and shows the real preset by name (Normal, Creative, Custom, Relaxed, Survival, Permadeath; pre-Waypoint saves fall back to the old game mode). Xbox saves report their **cloud sync state**; Steam has no per-save equivalent, so it is reported at folder level only. "Play" is now "Play Time". **Live saves and backups are now two separate panes** with a draggable divider — the backups pane has its own columns and every heading sorts (dates chronologically, slot counts numerically), newest-first by default. **Hover any row** for what it is, its difficulty, play time, where you were, its file, size, integrity and cloud state. Plus a **Light / Dark / System theme** that follows Windows, and an **opt-in update check** that asks first, then looks at GitHub once a day and shows a bar when a newer release exists — nothing is downloaded or installed, and it is the only network access in the app. |
| **0.0.8** | 2026-08-22 | **Account display names — hide your Steam / Xbox account id.** Save folders are named after the account that owns them, so `st_<steamid64>` and the Xbox `<xuid>_<titleid>` used to show up in folder names, paths, source labels and operation messages all over both front-ends — awkward for a screenshot, a bug report or a screen-share. Map each account to a name of your choosing (**Accounts…** in the GUI, `nmsvault-cli accounts --set` in the CLI) and the app shows only that name, everywhere. Those two screens are the only ones that still show the real ids, since you cannot name an id you cannot see. The mapping is a plain `accounts.ini` beside `state.json`, safe to edit by hand; clearing a name shows the real id again. Display only — `state.json`, `catalog.json` and every path the app opens keep the real identifiers, so nothing about how saves are found or written changes. Upgrading keeps your config. |
| **0.0.7** | 2026-08-21 | **No more "unknown publisher" warning, and no installation needed.** The distributable is no longer a one-file PyInstaller build. It ships as a folder whose launcher is a verbatim renamed copy of the Authenticode-signed `pythonw.exe` published by the Python Software Foundation, so Windows starts a binary it already trusts instead of an unsigned custom `.exe` (renaming does not affect a signature — check it yourself with `Get-AuthenticodeSignature`). Extract the zip and run `NMSSaveVault.exe`; `install.bat` is now optional, for Desktop / Start Menu shortcuts. The command-line `nmsvault-cli.exe` ships alongside it, so installed users get the CLI too. The build downloads the official runtime from python.org and refuses to package anything not validly signed, so there is no build dependency left at all. No change to what the app does; upgrading keeps your config. |
| **0.0.6** | 2026-07-01 | **Fix: extract a single slot from Xbox / Game Pass saves.** `extract_slot` only understood Steam filenames, so extracting a slot from a `wgs` folder always failed with "slot N has no saves to extract"; it now has an Xbox variant that copies the slot's blobs into a self-contained mini-`wgs` folder in the vault, so it catalogs and repopulates like any Xbox source. (Extract was the only operation missing an Xbox code path.) |
| **0.0.5** | 2026-07-01 | **Import a whole Save Vault directory.** Point Import at a copied `_SaveVault` folder and it compares that vault's entries with yours (by entry id) and offers to copy the new ones into your vault (self-contained) or index them in place (referencing that folder) — idempotent, so re-importing is harmless. In-place-imported entries are unmanaged, and snapshot pruning now only touches snapshots this vault owns, so importing another vault in place can never delete its files. Works in the GUI (Import shows new/existing counts, then copy vs in-place) and the CLI (`nmsvault-cli import <vault-dir> [--copy]`). |
| **0.0.4** | 2026-07-01 | Installer-kit improvements (no changes to the app itself): added an uninstaller (`uninstall.bat`) that removes the app, its config (`state.json`), and the Desktop / Start Menu shortcuts while leaving your game saves and backups / vault untouched — no registry entries, no admin rights; `install.bat` drops it into the install folder so it's always available. The Desktop / Start Menu shortcuts now use the app icon directly (the `.ico` is installed on disk and referenced explicitly, instead of relying on the exe's embedded icon index). |
| **0.0.3** | 2026-07-01 | Reliability fixes: auto-snapshot pruning is now chronological, so it can no longer delete the snapshot that an `undo` needs (it previously grouped by platform when both Steam and Xbox were in use); the game-running check no longer flashes a console window on every action in the windowed build; and every write operation (not just backup) now shows a modal "please wait" dialog while it works. |
| **0.0.2** | 2026-06-30 | **Xbox / Game Pass saves are now read-write** for same-platform operations (backup, restore, per-slot repopulate, promote) — the wgs writer rotates blob GUIDs and rewrites `containers.index` with correct sync states, following the libNOM.io layout; every write auto-snapshots so `undo` works. Steam↔Xbox transfer was still gated then (it opened in 2026-10). |
| **0.0.1** | 2026-06-30 | First public release. Full backup / restore; catalog with per-slot extract / repopulate (meta re-keyed across slots) / promote; manual-backup import; multi-account auto-config (Steam live read-write, Xbox / Game Pass read-only); Tkinter GUI + `nmsvault-cli` CLI; one-file Windows installer kit. Xbox→Steam transfer was gated then (it opened in 2026-10). |

Each version's installer kit is attached to its
[GitHub Release](https://github.com/GoodGuysFree/nms-save-vault/releases).

## License

This project is licensed under the **GNU General Public License v3.0** (see
[`LICENSE`](LICENSE)). It is GPL because parts of it are derived from GPL-3.0 code (see
Credits below); GPL-3.0's copyleft therefore applies to the whole work.

## Credits & attribution

The No Man's Sky save format was understood with the help of, and parts of this code are
derived from, the excellent open-source work of **Christian Engelhardt (zencq)**:

- **NomNom** — the most complete NMS save editor; the project that motivated this tool.
  <https://github.com/zencq/NomNom>
- **libNOM.io** — the .NET save read/write library NomNom is built on. Our meta
  encryption/decryption (`core/meta.py`) is a Python **port** of its
  `DecryptMetaStorageEntry` / `EncryptMeta`, and our Microsoft/Xbox reader
  (`core/msstore.py`) plus format constants (`core/formats.py`) follow its documented
  layout. <https://github.com/zencq/libNOM.io>
- **libNOM.map** — the JSON key (de)obfuscation mappings.
  <https://github.com/zencq/libNOM.map>
- Author: zencq — <https://github.com/zencq>

The save format itself (byte offsets, magic numbers, the XXTEA key derivation, the
slot model) is factual information; XXTEA/TEA is public domain. The reused **expression**
(the C# routines above) is what makes this a derivative work, hence the GPL-3.0 license.

The content index computes the obfuscated save keys itself instead of shipping a mapping
file:

- **MBINCompiler** — `core/hashname.py` ports its `HashName` (algorithm and constants from
  `SaveFileMapping/Program.cs`, credited there to AndASM; MBINCompiler is LGPL-3.0). Its
  published `mapping.json` was used only to check the port (`tests/data/hashname_pins.json`).
  <https://github.com/monkeyman192/MBINCompiler>
- **SpookyHash V2** by Bob Jenkins, public domain, which `HashName` runs on.
  <https://burtleburtle.net/bob/hash/spooky.html>
- The small name tables in `core/index/lookups/` (galaxies, expeditions, journey ranks,
  mission stages, legacy part ids) come from Hello Games' game data, plus the community's
  list of galaxy names beyond the first few.

The rest of the code — `lz4_block` (a from-spec implementation of the public LZ4 block
format by Yann Collet), `savedir`, `catalog`, `operations`, `safety`, `slotmap`,
`locations`, the CLI and the Tkinter GUI — is original to this project. No third-party
code is vendored, and there are no runtime dependencies (Python standard library only;
`pytest` is a dev-only tool).
