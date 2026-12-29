"""The changelog inside the app: Help > Changelog shows it, and What's new is its highlights.

``TEXT`` is CHANGELOG.md word for word from its first version heading to the end, the releases
without Unreleased. At each release copy it again (RELEASING.md step 1);
tests/test_changelog.py fails until the two match and the newest release is ``__version__``.
It is code, not a data file, because the app reads no data files at run time and the Linux and
macOS kits pack only the ``.py`` files."""
from __future__ import annotations

import re
import tkinter as tk
from dataclasses import dataclass

from .. import theme
from .dpi import px

#: Help's entry that opens the page.
MENU_LABEL = "Changelog"

#: The page's last line: what CHANGELOG.md leaves to the version history.
EARLIER = ("Releases before 0.5.0 are in the version history (docs/version-history.md) "
           "on the project's GitHub page.")

_HEADING = re.compile(r"^## (\S+) - (\S+)\s*$")


@dataclass(frozen=True)
class Highlight:
    text: str                       # the bullet, one short line
    detail: tuple[str, ...] = ()    # the paragraphs under it


@dataclass(frozen=True)
class Release:
    version: str
    date: str
    highlights: tuple[Highlight, ...]


def releases() -> list[Release]:
    """Every release in ``TEXT``, newest first. Under a bullet, indented lines run on into one
    paragraph and an indented ``- `` starts the next (older releases wrote their detail so)."""
    found: list[tuple[str, str, list[list]]] = []
    for line in TEXT.splitlines():
        heading = _HEADING.match(line)
        if heading:
            found.append((heading[1], heading[2], []))
        elif not found or not line.strip():
            continue
        elif line.startswith("- "):
            found[-1][2].append([line[2:].strip(), []])
        elif line[0].isspace() and found[-1][2]:
            words = line.strip()
            detail = found[-1][2][-1][1]
            if words.startswith("- ") or not detail:
                detail.append(words.removeprefix("- "))
            else:
                detail[-1] += " " + words
    return [Release(version, date, tuple(Highlight(text, tuple(detail))
                                         for text, detail in items))
            for version, date, items in found]


def app_release(version: str) -> str:
    """The app release a version belongs to: a core-only release (``X.Y.Z.N``, GGF
    2026-11-30) adds no section of its own, so it is ``X.Y.Z``'s."""
    return ".".join(version.split(".")[:3])


def heading(release: Release) -> str:
    return f"Version {release.version} ({release.date})"


def fill(text: tk.Text, palette: dict) -> None:
    """Write every release into ``text``: headings, bold highlights, the detail indented."""
    text.tag_configure("h", font=theme.HEADING_FONT, spacing1=px(12), spacing3=px(4))
    text.tag_configure("b", font=theme.BOLD_FONT, spacing1=px(6))
    text.tag_configure("d", lmargin1=px(18), lmargin2=px(18), spacing1=px(2))
    text.tag_configure("k", foreground=palette["muted"], spacing1=px(16))
    for release in releases():
        text.insert("end", heading(release) + "\n", "h")
        for item in release.highlights:
            text.insert("end", item.text.replace("`", "") + "\n", "b")
            for paragraph in item.detail:
                text.insert("end", paragraph.replace("`", "") + "\n", "d")
    text.insert("end", EARLIER, "k")


TEXT = """\
## 0.7.5 - 2026-12-29

- On a Mac, waiting for work no longer freezes.
  While an operation or an update download ran, the window could keep redrawing without end
  on a Mac, so a short job seemed to take minutes. Found by a Mac tester.
- On a Mac, the game check is faster and starts nothing.
  The app asks the system's own process list whether No Man's Sky runs, instead of starting
  another program for it.
- On a Mac, no more warning about other apps' data.
  Looking for the game's saves, the app searched inside every Mac app's private folder: macOS
  warned that it "tried to access data from other apps", and each search took seconds. It now
  looks only where No Man's Sky keeps its saves. First released as core 0.7.4.1.
- NMS Savecraft shows a held change faster.
  It no longer reads a whole big save again for each change it holds, only the part the
  change touched. First released as core 0.7.4.2.
- An update is checked against GitHub's checksum.
  Install update now refuses a download whose SHA-256 is not the one GitHub lists for it, before
  anything is unpacked.

## 0.7.4 - 2026-12-24

- A backup is restored into the folder it came from.
  Restoring a whole backup now always writes into the save folder it was taken of, whichever
  folder is selected: a GOG backup goes to GOG, a Steam one to its Steam account, an Xbox one
  to Xbox. Before, it went into the selected folder: a GOG backup restored with Steam selected
  replaced the Steam saves (they were kept in the vault first, so nothing was lost).
- The whole-folder restore's progress bar moves.
  It shows the restore's steps as they run, instead of standing still until the end.
- Savecraft can tell whether the Vault is set up here.
  NMS Savecraft says the Vault was not told of a change only when there is a Vault to tell. First
  released as core 0.7.3.1.

## 0.7.3 - 2026-12-11

- One NMS Save Vault window at a time.
  Starting the app while it is open says so and points at the open window, so two windows
  can no longer write the same settings or get in each other's way.
- Install update waits for you.
  It is refused while an operation is running, and a note you have not saved is asked about
  before the app closes for the update. What's new shows each version's heading in bold.
- Your typed version labels and comments are kept.
  The Notes window asks to save, discard or keep editing a version's label, comment or pin
  before you pick another version or close it, as it already did for the save's note.
- Clearer when the game is running.
  If the game is running, the app says to close it, instead of offering to go on and then
  refusing. If it cannot tell, it asks. The command line's --force now works together with
  --yes.
- Linux and Mac: the mouse wheel and right button work.
  The wheel scrolls the live saves on Linux, and the right button (or Control-click) opens
  the menus on a Mac.
- The kits carry the license and say where backups are.
  Your backups are in your vault, a folder of its own, not in the program's folder: moving
  or copying the program does not take them along. The command-line tool in the kits prints
  its error messages properly.
- Fixes from an independent review of the core.
  All first released as core 0.7.2.1. On a Mac, a wide-column terminal setting could make the app think the game was closed while
  it ran. An Xbox write into two slots that the Xbox app had already uploaded, then undone,
  was reported as failed although it was put back; and a deleted Xbox save it was undone into
  stays deleted. Settings of every copy of NMS Save Vault follow a vault moved from its
  default folder. GOG saves get GOG's owner code. A panic restore with no backup named puts
  back the account data of the one it chose. Importing a vault and thinning never run at the
  same time. A restore of a slot with one save gives its copy a new file date (Steam Cloud
  wants new dates), and a save whose save time another tool zeroed is stamped like any
  other. An upgrade of an old vault cut off at one exact moment no longer leaves it marked
  damaged. Closing no longer waits for the search index to warm up. A refusal says GOG, not
  Steam, for GOG's folder.

## 0.7.2 - 2026-12-10

- See what's new before you update.
  The bar that offers a new version has a What's new button: it shows what changed in every
  version since yours, from the release notes on GitHub, and you install the update (or skip
  it) from that same window.
- On a Mac, the app can tell whether the game is running.
  It could not before, so NMS Savecraft on a Mac opened every save read-only. The game's
  program name on a Mac is our best guess, untested so far: if the app says the game is
  closed while it runs (or the other way round), please tell us. First released as core
  0.7.1.2.
- A vault moved from its default folder stays found.
  When NMS Savecraft moved NMS Save Vault's vault out of the folder it uses by default (one
  never chosen in File > Choose vault folder), NMS Save Vault's settings were left naming no
  vault, and it opened the old, empty folder. Now they name the vault's new folder. Nothing
  was lost: the vault was whole in its new folder. First released as core 0.7.1.1.

## 0.7.1 - 2026-12-08

- Move your vault to another folder.
  File > Choose vault folder... with an empty folder asks whether to move your vault there or
  start a new one. A move copies everything, NMS Savecraft's storage included, checks each
  file, and only then removes the old folder; stopped part way, the vault stays where it was.
  NMS Savecraft follows the vault. Apps sharing the vault can move it too (`move_vault()`).
- A parked base can go back into a save with no other base.
  NMS Savecraft gives a base it puts back into a save the owner the save's own bases carry. A
  save with no base of its player's now gives the owner of its player record instead, so NMS
  Savecraft keeps no owner ids of its own in its storage. On Xbox and GOG one of those ids
  comes from the player's newest discovery or settlement; a save with none is still refused.
  Additive: the core's API version stays 1. First released as core 0.7.0.1 (Steam) and
  0.7.0.2 (Xbox and GOG).

## 0.7.0 - 2026-12-06

- A storage for parked items, kept with your backups.
  The vault has a storage folder where NMS Savecraft parks single items (a ship, a multi-tool,
  a companion), one file each, instead of in a save. A Storage row beside your live folders,
  and the Organizer's live bar, say how many items it holds and when it last changed. Every
  full backup keeps a dated copy of it when it changed, and File > Storage copies... puts an
  older copy back; the storage as it was is kept first, so putting it back can be undone. The
  core's calls: `storage_dir()`, `storage_lock()`, `storage_summary()`, `copy_storage()`,
  `storage_copies()` and `restore_storage()`; `back_up_live()` and `zip_live_folders()` take
  the storage along unless `include_storage=False`. Additive: the core's API version stays 1.
  First released as core 0.6.9.1.

## 0.6.9 - 2026-12-05

- Buttons explain what they do on hover.
  Every button whose label alone does not say what it does now shows a short explanation when
  the pointer rests on it: the main window's toolbar, the Organizer, History, Correct, Notes,
  the vault window and Thin the vault. A greyed-out Organizer button still says why it is off.
  Hover texts wrap and stay on the screen; a long one near the edge no longer runs off it.
- Export a backup out of the vault.
  File > Export a backup... (and Export... beside Import...) copies the selected backup out of
  the vault as plain save files into a folder you pick. Every file is checked after it is
  written; nothing in the vault or your save folders changes.
- The details stay readable in a smaller window.
  The Organizer's details keep a few lines of each page however small the window; the live
  lists scroll instead of pushing them down to one line.
- Empty slot starts with: you are safe.
  The window that shows how to empty a slot yourself now opens, in large letters, with "You
  are safe! I cannot empty a slot.": nothing in it changes your saves.
- Apps sharing the vault can back up and zip your saves.
  The core library lets an app such as NMS Savecraft make a full backup of every live save
  folder into the vault, as File > Back up all live folders now does (`back_up_live()`), and
  one zip of them outside the vault, each file checked in it (`zip_live_folders()`). Both
  only read your save folders. Additive: the core's API version stays 1.
- Clearer messages when another app changes your saves.
  The core's words, as NMS Savecraft and NMS Save Vault both show them: a change NMS
  Savecraft made is called its change, never "a move"; nothing sends you to a command only NMS
  Save Vault has; each note about a slot names the slot (and which cloud has not uploaded it);
  "Leave it" says what it leaves; the vault's trouble is said as it is (not connected, newer,
  read-only), never "damaged" as a guess; and an edit no longer asks about pins or expeditions,
  as the save never leaves its slot. The codes apps key on are unchanged. First released as
  core 0.6.8.1.
- A squadron pilot stays itself when its traits change.
  A pilot is now known by its NPC and its ship, as the game tells them apart; its traits and
  class are details of it. So when NMS Savecraft changes a pilot's traits or class, the vault
  shows the same pilot changed, not one removed and another added, and it stays linked across
  saves. Apps that keep the core's asset keys read every save again once (`INDEX_VERSION` 3).
  First released as core 0.6.8.2.

## 0.6.8 - 2026-12-04

- Untested game versions now warn instead of refusing.
  Every change the app makes writes only what it needs and copies the rest of the save as it
  is, so a save from before No Man's Sky 7.00, or from a game newer than the app knows, is no
  longer refused: the app warns first. Still refused: a save going into a game that may be too
  old to load it (a newer Steam save into GOG or Xbox before they update), and a save whose
  file layout is newer than the app knows. Apps sharing the vault get the same rule; the core
  says which kind a save is (`game_version_status()`). Additive: the core's API version stays 1.
- Xbox saves from the 7.16 update are supported.
  The Xbox app updated to No Man's Sky 7.16: its saves can be moved, restored and edited
  without a warning, and a Steam or GOG 7.16 save can go into Xbox again.

## 0.6.7 - 2026-12-02

- GOG saves from the 7.16 update are supported.
  GOG updated to No Man's Sky 7.16 the same day as Steam: its 7.16 saves can be moved,
  restored and edited, and a Steam 7.16 save can go into the GOG folder again. The Xbox app is
  still on 7.15.
## 0.6.6 - 2026-12-02

- Steam saves from the 7.16 update are supported.
  Saves written by No Man's Sky 7.16 on Steam can be moved, restored and edited again. The
  Xbox app and GOG are still on 7.15: a 7.16 save is not put into their folders until they
  update, as their game could not load it.
- Apps sharing the vault can show the player's name.
  The core library gives the name the game stamped on the save's own player
  (`player_name()`), to show only, as the game shows it in a title; the core keeps it
  nowhere. Additive: the core's API version stays 1. First released as core 0.6.5.1.
- Edits by apps sharing the vault reach the load screen.
  When an app such as NMS Savecraft changes where a save says the player is (its summary,
  "Within ..."), the part of the save the game's load screen reads now says the same.
  First released as core 0.6.5.2.
- Apps sharing the vault can edit Xbox and Game Pass saves.
  An edit by an app such as NMS Savecraft is now made on Xbox as on Steam: kept in the
  vault first, written with the game's second copy of the slot, rolled back on any failure
  and undone exactly, and finished or put back after a crash or power cut. Several Xbox
  saves change together; a change across Steam and Xbox together is refused. First released
  as core 0.6.5.3.
- Apps sharing the vault can unlock rewards on Xbox.
  The core library reads an Xbox or Game Pass account's own data and writes an app's unlocks
  into it as on Steam: kept in the vault first, written with the game's second copy, rolled
  back on any failure, undone, and finished or put back after a crash or power cut. It waits
  while Xbox may be syncing. First released as core 0.6.5.4.

## 0.6.5 - 2026-11-30

- Help > Changelog shows what changed in every release.
  Each release under its own heading, with the detail under each highlight.
- What's new now shows the last three versions.
  The first time a new version starts, it shows the highlights of this version and the two
  before it, each under its version number, so an update that skipped a version still says
  what that one changed. Help > What's new shows them again.

## 0.6.4 - 2026-11-28

- Fixed: Linux could not tell the game was closed.
  On Linux and the Steam Deck the app now reads which programs are running, so it
  knows when No Man's Sky is closed. Before, it could never tell: it asked you to
  confirm every change, and NMS Savecraft stayed read-only. macOS still cannot tell,
  and asks.

## 0.6.3 - 2026-11-28

- Hardening: safer recovery after a crash or power cut.
  A restore cut off while it put the account data back is now always finished at the
  next start, or offered for you to decide; it no longer blocked every later change to
  that account without showing why. Recovery never overwrites account data the game
  changed after the restore, never takes over a restore still running in another window
  or app, and never removes a vault copy another program is still making. The command
  line's whole-folder restore with the account data is protected the same way.
- Fixed: issues found in a code review.
  What recovery finished or ended by itself is always said, also after a later look. The
  waiting pointer no longer stays on when a detail read is dropped. A save folder added at
  startup shows in the Organizer at once. The release kits are always built from the code
  the safety tests passed with.

## 0.6.2 - 2026-11-28

- Apps sharing the vault start faster.
  The core tells from its journal alone whether a change was cut off
  (`writes_open()`), so NMS Savecraft opens the vault only when there is one to
  settle. Additive: the core's API version stays 1.
- Fixed: Savecraft's changes were called moves.
  What recovery says of a change NMS Savecraft made now names it as such, and its
  start time reads as a plain local time.

## 0.6.1 - 2026-11-28

- Apps sharing the vault can say what recovery did.
  The core library lets an app such as NMS Savecraft list what the recovery of an
  interrupted change settled by itself (`LiveSession.settled()`), so it never settles
  one in silence either. Additive: the core's API version stays 1.

## 0.6.0 - 2026-11-28

- Fixed: other apps lost the vault after a test build.
  A copy of the app run from a development folder no longer changes the file that tells
  other apps (such as an editor sharing the vault) where the vault's settings are. If that
  file names settings that were deleted, the installed app's settings are used, and with
  none the message says the settings file is missing and where it was expected, instead of
  asking to connect a drive.
- Fixed: every restore step now survives a power cut.
  The account data a restore puts back (Steam and Xbox), and the repair of a damaged Xbox
  save index, are now recorded before they are written: if the power goes or the program
  is killed half-way, the next start finishes them or puts them back. Every file the app
  replaces is on the disk before it goes on (Windows writes it through; Linux and macOS sync
  the folder).
- An interrupted restore is always settled, and said.
  A restore stopped by a crash, End task or a power cut is finished or put back at the next
  start, its account data with it (Steam and Xbox), and the app says what it did. Before
  each release, every restore and backup is killed at every step it takes, and at random
  moments, by an automatic test that checks the saves come out whole.
- A cut-off copy into an old vault is removed and said.
  In a vault not yet upgraded to the version store, a backup cut off by a power cut left a
  half-written folder behind; it is now found at the next start, removed, and named.
- The waiting pointer shows in every window of the app.
  Dialogs and the History, Search and Notes windows show it while their work runs, and a
  few slow actions that showed nothing (sorting, Find, deeper detail, a save file's
  history, the update download) now show it too.

## 0.5.1 - 2026-11-26

- Xbox saves from the 7.15 update are supported.
  - The Xbox game (7.15.0) is not the Steam build, so the app waited for an Xbox save from it;
    it writes the same save version as Steam's 7.15.
- A new save folder is found at startup and offered.
  - A GOG install or another Steam account that the settings do not list yet is offered once.
    Adding it makes a backup of it at once; if you say no you are not asked again, and Live >
    Rescan live folders adds it any time.
- Fixed: the Organizer's Live buttons crept right.
  - Every click of One / Two, and every refresh, added another 10-pixel gap.

## 0.5.0 - 2026-11-26

- GOG is supported, live and in the vault.
  - The GOG edition keeps its saves in the DefaultUser folder beside the Steam ones, in the
    same format; the app finds it by itself.
- GOG is counted on its own, never as Steam.
  - Its slots read G1 to G15 in purple, its backups are named full-gog-..., and the Organizer
    has a GOG filter beside Steam and Xbox ("On both" is now "On several").
- A save on Steam and GOG shows each copy's progress.
  - For example "GOG behind 2h", as Steam and Xbox copies already did.
- Moving a save between Steam and GOG asks first.
  - As between two accounts. If GOG Galaxy asks at the next launch which copy to keep, keep the
    one on this PC.
- GOG's game version is checked on its own.
  - A save from a newer game than GOG's is not put into the GOG folder.
"""
