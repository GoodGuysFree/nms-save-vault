# User guide

How NMS Save Vault works, tab by tab. Back to the [README](../README.md).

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
  remover with its own warnings is in [`tools/orphan_corvettes/`](../tools/orphan_corvettes/README.md).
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

The same features are on the [command line](cli.md).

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
  an undo still needs ([docs/thinning.md](thinning.md)). It first lists every backup that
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

See [DESIGN.md](../DESIGN.md) for the architecture and the verified save-format details.

## GOG

The on-disk files are byte-for-byte the same Steam format this tool already reads and
writes, and the `DefaultUser` folder is found automatically (an existing install picks it up
with **Rescan**). If GOG Galaxy's cloud saves are on, treat them like Steam Cloud: use the app
with the game closed, and if Galaxy asks at the next launch which copy to keep, keep the one on
this PC. **If you play on GOG,** reports of how it went are welcome:
[open an issue or discussion](https://github.com/GoodGuysFree/nms-save-vault/issues).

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
