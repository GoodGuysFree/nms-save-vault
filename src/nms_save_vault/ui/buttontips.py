"""What a button does, where its label alone does not say (GGF 2026-12-05: "tool tips on all
buttons where the action isn't obvious"). Shown when the pointer rests on it
(:func:`tooltip.tip`). Close, Cancel, OK, Save and the like have none: their label says it."""
from __future__ import annotations

# --- the main window's toolbar (Live saves and backups), by label ---------------------------
CLASSIC = {
    "Backup live": "Back up the whole active live folder into the vault now.",
    "Restore": "Put the selected backup back into the active live folder (an extract: only its "
               "slot). What is there now is kept in the vault first.",
    "Extract slot": "Keep a copy of the selected slot in the vault. The live slot is not "
                    "changed.",
    "Empty slot (steps)...": "The app never empties a slot: this shows how to do it yourself, "
                             "and offers to keep a copy in the vault first.",
    "Copy into live slot...": "Copy a slot's saves into a live slot, replacing what is there. "
                              "What the slot held is kept in the vault first.",
    "Import...": "Add a save-folder backup you made yourself: copied into the vault, or listed "
                 "where it is.",
    "Export...": "Copy the selected backup out of the vault, as plain save files, into a folder "
                 "you pick. Nothing in the vault or your save folders changes.",
    "Play time...": "Your play time, one row per playthrough, across every save the app can "
                    "see.",
    "Rescan": "Look for save folders again (a new account, GOG) and add any new one.",
    "Discover": "Find backup folders you copied by hand beside your save folders, and list "
                "them as backups where they are.",
    "Undo": "Undo the last change the app made to the active live folder.",
    "Refresh": "Read the live folders and the vault again.",
    "Accounts...": "Choose the name shown for each account instead of its id.",
}
THIN = ("List the old backups the thinning schedule would delete. Nothing is deleted until you "
        "press Delete there.")
COPY_FROM = "Choose the slot to copy from."

# --- the Organizer ------------------------------------------------------------------------
NOTES = ("Your label and comment for the selected save file, and the labels and pins of its "
         "versions.")
MOVE = ("Put the selected version into a slot of a live save folder. What the slot held is "
        "kept in the vault first.")
HISTORY = "Every version of the selected save file, and how they are linked."
COMPARE = "What changed between two versions of a save file."
SEARCH = "Find a ship, base, companion, galaxy or place by name in every save."
OPERATIONS = ("The moves the app made, to undo one, and any interrupted move to finish or put "
              "back.")
RESCAN = "Read the live folders and the vault again."
DEEP = ("Read every base part and inventory of this version (slower). The Facts tab then shows "
        "them.")
EDIT_NOTES = "Edit this save file's label and comment."
ONE = "Show one live save folder."
TWO = "Show two live save folders side by side."
SLOT_ORDER = "By slot number."
COLUMNS = "Choose which columns show, and their order."
RESET_COLUMNS = "Back to the default columns."
FACTS_PAUSE = "Pause, or go on, reading the saves' details (for Search, Facts and Compare)."
FACTS_CANCEL = "Stop reading the saves' details now. Resume goes on where it stopped."

# --- History and Correct ------------------------------------------------------------------
KEY_VERSIONS = ("Only the versions that matter: live, pinned or noted, renamed, moved, a "
                "branch's first and newest, and milestones.")
ALL_VERSIONS = "Every version, re-saves without play too."
COMPARE_VERSION = ("Compare the selected version with another (Ctrl+click a second one), or "
                   "with the live one.")
LABEL = "Give the selected version a short label."
PIN_VERSION = "A pinned version is never deleted by thinning."
CORRECT = ("Tell the app what it got wrong about this save file's history: where a version "
           "comes from, a split, or two save files that are one. No save is changed.")
COMPARE_WITH_LIVE = "Compare this version with the one live now."
SET_PARENT = "Record that the selected version comes from the one picked here."
SPLIT = "Make this version and every one after it a save file of its own, under the name given."
COMBINE = "Treat this save file and the one picked as one save file."
UNDO_CORRECTION = "Take back the correction selected above."

# --- moves and their outcome ----------------------------------------------------------------
RECOVER = "An earlier move was interrupted: finish it or put it back before this one."
DONE_CLOSE = "Close this bar."
DONE_HISTORY = "Show this move in the save file's history."
DONE_UNDO = "Put back what this move replaced."
UNDO_MOVE = "Put back what the selected move replaced."
APPLY_RECOVERY = "Do what is ticked for this interrupted move."

# --- Notes --------------------------------------------------------------------------------
REVERT = "Drop your changes to this note since it was last saved."
TAKE_THEIRS = "Use the note saved in the other window; your text here is dropped."
KEEP_MINE = "Save your text over the other window's (that one stays in the note's history)."

# --- the vault window and thinning ---------------------------------------------------------
FOLD = "Read the old backup folders into the vault's storage. The folders stay where they are."
COPY_FOLDERS = "Copy the ticked folders into the vault. The originals stay where they are."
UNDO_UPGRADE = "Go back to the vault as it was before the upgrade, from the copy made then."
THIN_DELETE = "Delete the backups ticked in the list. Pinned versions are never in it."


# The storage's window (NMS Savecraft's parked items).
STORAGE_COPY = "Keep a copy of the storage in the vault now; made only when it changed."
STORAGE_PUT_BACK = ("Put the storage back as it was in the selected copy; the storage as it is "
                    "now is kept as a copy first.")
STORAGE_BAR = "Items NMS Savecraft parked in the vault. Click to see the storage's copies."


# An update on offer: its notes, and the choice made in that window.
WHATS_NEW = "Read what changed in every version since yours, then install it or not."
INSTALL_FROM_NOTES = ("Download this version from GitHub, check it, and restart on it. Your "
                      "settings, vault and saves are not touched.")
PAGE_FROM_NOTES = "Open this version's download page on GitHub."
