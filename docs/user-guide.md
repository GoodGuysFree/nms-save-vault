# User guide

How to use NMS Save Vault. Back to the [README](../README.md). Everything here can also be
done from the [command line](cli.md).

* [The window](#the-window)
* [The Organizer: your saves](#the-organizer-your-saves)
* [Moving a save into a slot](#moving-a-save-into-a-slot)
* [Finding things](#finding-things)
* [Backups: the classic tab](#backups-the-classic-tab)
* [The two saves in every slot](#the-two-saves-in-every-slot)
* [The vault](#the-vault)
* [Steam Cloud, GOG Galaxy and Xbox](#steam-cloud-gog-galaxy-and-xbox)
* [Setting up](#setting-up)
* [Look, feel and updates](#look-feel-and-updates)
* [After a game update](#after-a-game-update)
* [If something was cut off](#if-something-was-cut-off)

## The window

The window has two tabs:

* **Organizer** (Ctrl+1): every save you have, and moving them between slots. Start here.
* **Live saves and backups** (Ctrl+2): the classic view, your save folders on one side and
  every backup on the other.

The app reopens the tab you used last. Every toolbar button is also in the menus (File, Edit,
View, Live, Tools, Help). Hover over almost anything (a row, a chip, a column title) for a
plain explanation.

## The Organizer: your saves

The Organizer shows **every save file as one line**, whether it is in one of your game's
slots or only in the vault. Click the `>` to see its **versions**: first the ones the app
knows are connected (its own moves, the live slot, backups in a row), then the rest by date.
The app never guesses a connection.

* **Live markers** show which slot holds a save: `S9` is Steam slot 9, `G9` GOG, `X4` Xbox.
* **Facts columns** show what is inside each version: story and Atlas progress, bases, ships,
  companions, play time and more. Pick columns with the column chooser.
* **Filter chips** narrow the list: Live, Vault only, Steam, GOG, Xbox, On several, Has note,
  Pinned, No backup yet, Expedition. **Find** and sorting help too.
* On the right are your live slots, then the details of what you selected.

Two warnings you may see:

* **No backup yet:** this version exists only in your game folder. Replacing that slot would
  lose it, so back it up first, or let a move keep it for you.
* **Orphan corvette layouts:** the save holds a corvette interior that no corvette owns,
  usually left by a save editor that deleted a corvette. The app only reports it and never
  changes the save. An experimental remover, with its own warnings, is in
  [`tools/orphan_corvettes/`](../tools/orphan_corvettes/README.md).

## Moving a save into a slot

Close the game first: the app will not write while it runs.

| Action | What it does |
|---|---|
| **Move to live** | Put this version into a live slot. |
| **Replace with** | Pick which version a live slot should hold. |
| **Swap** | Exchange two slots. |
| **Keep a copy** | Copy a live slot into the vault, changing nothing in the game. |
| **Undo** | Put back what one move changed. An undo can be undone too. |

Before anything is written, a preview shows what goes in, what goes to the vault first, and
what the slot will hold. Then:

* **The save being replaced always goes to the vault first.**
* The result is checked, and put back exactly if it is wrong.
* After you next launch the game, the app looks again and tells you if Steam Cloud or Xbox
  sync brought the old save back.

**Between platforms.** A save can move between Steam, GOG and Xbox. The save itself is copied
unchanged and only its small info file is converted. You confirm once, because it is another
account; the game takes the save as its own the first time you save there.

**Pins.** Pin a save, and the app stops suggesting its slot for other saves.

**The app never empties a slot.** Where a slot would end up empty, it shows you the steps to
do it yourself. See [Steam Cloud, GOG Galaxy and Xbox](#steam-cloud-gog-galaxy-and-xbox).

## Finding things

* **Search...** looks through the whole vault: save names, notes, labels, comments, and what
  the saves hold (bases and their galaxies, ships, companions, the freighter, multi-tools,
  settlements, expeditions). Each result says where it is (a slot such as S9, or Vault).
  Double-click it to find it in the list. To see which saves have bases in a galaxy, pick
  **In: Base galaxy** and type the galaxy's name.
* **History** lists a save's versions and what changed between them.
* **Compare** puts two versions side by side: Ctrl+click two versions, then **Compare...**.
* **Notes...** keeps a note per save (with every earlier revision), and a label, comment and
  pin per version. Notes live in the vault, never in the save.
* **Play time...** shows how long you have really played, one row per playthrough. Copies of
  the same run (both saves in a slot, every backup, the same run on another platform) count
  once.

**Corrections.** If the app connected two saves wrongly, you can say which version a save
**comes from**, **Combine** two save files into one, or **Split** one apart. Each can be
undone, and none of them changes a save.

## Backups: the classic tab

The **Live saves and backups** tab shows your live save folders on the left and every backup
in the vault on the right.

* **File > Back up all live folders now** backs up every folder (Steam, GOG, Xbox) at once.
* **Save file**, above the backups, narrows the list to every copy of one save, even after a
  rename or a move to another slot. **Type** and **Pin** narrow it further. You can also
  right-click a slot and choose **Show this save's history**.
* **Import** adds a backup folder you made by hand, or a whole copied vault. Importing the
  same thing twice is harmless: only what is new is added.

Right-click anything to see what you can do with it:

| You right-clicked | You can |
|---|---|
| **A live save folder** | Back it up, make it the folder you write to, copy a save into one of its slots, or restore its newest backup (the **panic restore**) |
| **A live slot** | Replace it with a save from anywhere, copy it into another slot, save it to the vault, see the steps to empty it, or show its history |
| **One save in a live slot** | All of the above, plus **Promote**: make that save the one the game loads |
| **A backup** | Restore all of it, slot by slot (the panic restore), or **Pin** it so thinning never deletes it |
| **A single-slot copy** | Put it back in its own slot, or into any slot you choose |
| **A slot inside a backup** | Copy it into the same slot or one you choose, save it to the vault, or show its history |
| **Storage** | See its copies, make one now, or put an older one back (**File > Storage copies...**) |

**Copying always shows both ends.** The same window opens either way, naming what is being
copied and listing every live slot with what it holds now, so you see what you are about to
replace. You can change either end there.

**The panic restore** puts a whole backup back, slot by slot. Slots the backup does not have
are left alone, and nothing is deleted. It asks whether to roll back your account data too.

## The two saves in every slot

Every slot holds **two** saves, and the game keeps them apart:

| Save | Written by |
|---|---|
| **Auto-Save** | The game, every few minutes. |
| **Restore-Point** | You: leaving your ship, or using a save point, beacon or save at a point of interest. |

**Either can be newer.** The app marks the one the game will load with `*`. **Promote** makes
the other one load instead. When a slot is copied, both saves go together.

The **Difficulty** column shows the save's preset (Normal, Creative, Custom, Relaxed,
Survival, Permadeath). For saves from before the Waypoint update, it shows the old game mode.

On Xbox, the **Status** column shows each save's cloud sync state (Synced, Modified,
Created). Steam Cloud syncs the whole folder, so Steam has no per-save state to show.

## The vault

The vault is the folder where the app keeps your backups. It lives outside the game's save
folder, so the game never reads it and Steam never syncs it. **File > Choose vault folder...**
picks another one. When you choose an empty folder, the app asks whether to **move your vault
there** or **start a new vault** there:

* **Move my vault here** copies everything (backups, history, notes, NMS Savecraft's storage),
  checks each file, and only then removes the old folder. If it is stopped part way, your vault
  stays where it was. NMS Savecraft follows the vault to its new folder; close it first.
* **Start a new vault** leaves your vault where it is and uses the new, empty one.

**Space.** A new vault keeps each file once, so a backup costs only the files that changed.

**NMS Savecraft's storage.** NMS Savecraft can park single items (a ship, a multi-tool, a
companion) in the vault, one file each, instead of in a save. Once it has, a **Storage** row
beside your live folders, and the Organizer's live bar, show how many items it holds and when it
last changed. Every full backup (**File > Back up all live folders now**) keeps a copy of it
when it changed. **File > Storage copies...** lists the copies, makes one now, and puts an
older one back; the storage as it is then is kept as a copy first, so you can go back.

**Upgrading an older vault.** A vault made before version 0.3.0 keeps each backup as a full
folder, and the Organizer's moves need it upgraded. **Tools > Vault upgrade** does it once:

* It first makes a checked copy of the whole vault beside it, so you need that much free space.
* It never touches your game saves.
* **Older versions of the app cannot open an upgraded vault.** Update the app on every PC that
  uses the vault first.
* **Undo the vault upgrade** goes back, keeping everything made since.
* When you are happy, delete the copy yourself.
* **Free old backup folders** then deletes the old full folders to give the space back. It
  checks the vault first, shows what it would free, and never touches your own hand-made
  backup folders.

**Thinning.** **Thin the vault...** (beside the backups, or Tools) deletes old backups on a
schedule, only when you ask. For each save it keeps:

* every backup from the last 7 days,
* then one a day up to 30 days, one a week up to 6 months, and one a month after that,
* always the newest one,
* anything you pinned, named or wrote a note on, and anything an undo still needs.

It lists every backup it would delete, each one ticked, and deletes nothing until you press
**Delete**. **Tools > Settings...** can show a reminder in the status bar when the vault
reaches a size you choose. The full rules are in [thinning.md](thinning.md).

## Steam Cloud, GOG Galaxy and Xbox

**Steam Cloud.**

1. Close the game before any change.
2. Make your changes.
3. Launch the game. If Steam reports a cloud conflict, keep the **local** copy.

The app's changes are safe under Steam Cloud, because each one is stamped with the current
time, so the cloud copy never looks newer. Deleting is not safe: Steam downloads a missing
save again at the next launch, so an emptied slot comes back. That is why the app never
empties a slot. To empty one yourself (**Empty a slot** shows these steps):

1. In Steam, open No Man's Sky > Properties > General and turn off **Keep game saves in the
   Steam Cloud**.
2. With the game closed, delete the slot's four files from the save folder.
3. Launch the game, check the slot is gone, and quit.
4. Turn Steam Cloud back on. If Steam asks, keep the **local** copy.

The app first offers to keep a copy of the slot in the vault.

**GOG.** GOG saves use the same format as Steam and are found automatically. If GOG Galaxy's
cloud saves are on, treat them like Steam Cloud: change saves only with the game closed, and
if Galaxy asks at the next launch which copy to keep, keep the one on this PC.

**Xbox / Game Pass.** Everything works on Xbox as on Steam: backups, restores, moves, Promote
and Undo. The game keeps a second copy of each Xbox save, and the app updates both. An Xbox
account folder that has only that second copy is shown read-only. To empty an Xbox slot, use
the game's own load menu, then let Xbox sync finish. The first time you write to a real Game
Pass save, consider making a full backup first.

## Setting up

**Finding your saves.** On first run the app finds every save folder on the PC by itself.
Each Steam account, the GOG folder and each Xbox account becomes a **live** folder the app can
write to. Any other save folder it finds (a copy you made by hand, a renamed or dated folder)
is listed as a **backup**, never written to. **Rescan** picks up a new account or folder later,
and new save folders are also offered when the app starts. Finding saves never changes
anything.

The settings are kept in `state.json` beside the program, so the folder can move to another
place or a USB stick.

**Account names.** Save folders are named after your Steam or Xbox account id. Give each
account a name of your own (**Live > Accounts...**), and the app shows that name everywhere
instead, so a screenshot or a stream never shows your id. The Accounts window is the only
place that still shows the real ids. The names are kept in `accounts.ini` beside `state.json`,
which you can also edit by hand:

```ini
[accounts]
76561198000000001 = Main
0009000000000001_29070100B936489ABCE8B9AF3980429C = Xbox
```

Names are for display only: they do not change how saves are found or written.

## Look, feel and updates

* **Theme:** **View > Theme** offers Light, Dark, or System (follows Windows).
* **Text size:** Ctrl+plus and Ctrl+minus make everything bigger or smaller (70% to 200%);
  Ctrl+0 goes back to normal.
* **Update checks** are off until you allow them; the app asks on first run. When allowed, it
  asks GitHub once a day, at startup, whether a newer version exists, and shows a bar if so.
  Nothing about you or your saves is sent. **Tools > Check for updates...** checks now; **Tools
  > Check for updates automatically** turns the daily check on or off.
* **What's new**, on that bar, shows what changed in every version since yours, read from the
  release notes on GitHub, with **Install update** (or **Open download page**) and **Not now**
  in the same window.
* **Installing an update** (Windows): the bar's **Install update** button downloads the new
  version, checks it is genuine, then closes the app, swaps the files and reopens. Your
  settings, vault and saves are not touched. If anything goes wrong it puts the old version
  back and says so (the log is in `%TEMP%\nmsvault-update-*.log`). Running from source, you
  get **Open download page** instead.

## After a game update

When No Man's Sky updates, the app may not know the new save version yet. A save written by
the newer game is marked **NEWER GAME VERSION**, and moving or changing it warns first: the app
writes only what the change needs and copies the rest of the save as it is. It still refuses to
put such a save into another game that may not have updated yet (a newer Steam save into GOG
or Xbox), until a new release of the app knows that game has. A save from before No Man's Sky
7.00 gets the same warning.

To check that the app still understands all your saves, run `nmsvault-cli selftest`. It reads
every live save and every version in the vault, writes nothing, and reports anything it could
not read.

## If something was cut off

If the app is closed in the middle of a change (a crash, End task, a power cut), the next time
it starts it finds the unfinished change. It either finishes it or puts everything back as it
was, and tells you which it did. A backup cut off half-way is removed, and the app tells you
that too. Your saves are never left half-done.
