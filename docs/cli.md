# Command line

`nmsvault-cli` does what the window does, from a terminal. Back to the
[README](../README.md).

On Windows it is `nmsvault-cli.exe`, next to `NMSSaveVault.exe`. On Linux and macOS it is
`./nmsvault-cli` in the kit folder. Running from source, `nmsvault-cli` (or the older name
`nmsvault`) and `nmsvault-gui` for the window.

## The basics

* **Options go after the command:** `nmsvault-cli saves --vault D:\Vault`. The Windows
  launcher rejects an option placed before the command.
* **Your folders** come from the app's settings. `--live <folder>` and `--vault <folder>`
  override them for one command, and must name something that exists.
* **Slots** are named as in the Organizer: `S7` (or `steam:7`), `G7` (`gog:7`), `X4`
  (`xbox:4`). With more than one Steam account: `S2.7` or `steam:<account>:7`.
* **Changes ask first.** A command that writes to a slot prints its warnings and asks. In a
  script, add `--yes`, plus `--confirm CODE` for each confirmation the command names.
* **Close the game first.** A change is refused while it runs. `--force` only helps when the
  app cannot tell whether the game is running.

## Common tasks

```pwsh
nmsvault-cli status                          # your live folder: 15 slots, both saves each
nmsvault-cli backup --label "before update"  # back up the live folder
nmsvault-cli saves                           # every save file, one line each
nmsvault-cli versions "Main Save"            # its versions
nmsvault-cli history "Main Save"             # what changed between them
nmsvault-cli place S3 --from <backup-id> --src-slot 9   # put a save into slot S3
nmsvault-cli swap S3 S9                      # exchange two slots
nmsvault-cli undo --to S9                    # undo the last change to S9
nmsvault-cli selftest                        # after a game update: does the app read every save?
```

## All commands

**Looking**

| Command | What it shows |
|---|---|
| `status` | The live folder: its 15 slots and both saves in each |
| `sources [--rescan]` | Your live folders (Steam, GOG, Xbox accounts); `--rescan` finds new ones |
| `list` | The backups in the vault |
| `show <backup-id\|live>` | The slots of one backup |
| `saves [--sort play_time] [--live-only] [--find TEXT] [--json]` | Every save file, one line each |
| `versions "Main Save" [--all]` | A save's versions (`--all` for every one); a slot such as `S9` works too |
| `board` | The 15 slots of every live folder |
| `history "Main Save" [--key\|--all] [--json]` | What changed between a save's versions |
| `ops S9` | The changes made to a slot, newest first |
| `playtime` | Total play time, one row per playthrough |
| `verify [live\|<backup-id>\|<folder>]` | Check a folder or backup can be read |
| `selftest` | Read every save and version, write nothing, report what it could not read |

**Backing up**

| Command | What it does |
|---|---|
| `backup [--label L]` | Back up the live folder |
| `extract 9 [--label L]` | Copy one slot into the vault |
| `keep S9` | Copy a live slot into the vault, changing nothing live |
| `import <folder> [--copy] [--label L]` | Add a backup folder, or a whole copied vault |
| `discover --add` | Find backup folders next to the Steam save folder and add them |

**Changing slots** (each one keeps what it replaces in the vault first, and can be undone)

| Command | What it does |
|---|---|
| `place S3 --from <id> --src-slot 9 [--member A\|B]` | Put a save into a slot |
| `swap S3 S9` | Exchange two slots |
| `promote --slot 9 --member B` | Make the slot's other save the one the game loads |
| `restore <backup-id> [--with-accountdata]` | Put a single-slot copy back in its slot, or a whole backup slot by slot; `--with-accountdata` also rolls back the account data |
| `panic-restore [<backup-id>]` | Put a whole backup back, slot by slot (the newest one if none is named) |
| `undo [--to S9 \| --op <op-id>]` | Undo one change (an undo can be undone too) |
| `undo --whole-folder` | Restore the newest backup of this folder |
| `recover [--op <op-id> --choice forward\|back\|leave]` | Settle a change that was cut off |
| `clear S9` | Show the steps to empty a slot yourself (deletes nothing) |
| `repopulate --from <id> --src-slot 9 --to-slot 3` | The old name of `place`, kept for scripts |

**Notes and names**

| Command | What it does |
|---|---|
| `note S9 --set "Next: Atlas"` | A save's note (`--append`, `--history`); a version's `--label`, `--comment`, `--pin` |
| `pin S9 [--off]` | Never suggest that save's slot for another save |
| `accounts [--set <id>=NAME] [--clear <id>]` | Show your own names instead of account ids |
| `lineage list` | Corrections: also `set-parent`, `comes-from`, `unrelated`, `combine`, `uncombine`, `split`, `unsplit`, `undo` |

**The vault**

| Command | What it does |
|---|---|
| `store upgrade` | The one-time vault upgrade; also `rollback`, `free-old-folders`, `fold`, `copy-in`, `fsck` |
| `store thin [--dry-run] [--yes]` | Delete old backups by the schedule (lists them, then asks) |
| `scan` | Record what the live slots hold now |
| `organizer bootstrap [--dry-run]` | Read in the history of an existing vault |
| `index status` | The facts index; also `build`, `show`, `changes` |

## Exit codes and errors

| Code | Meaning |
|---|---|
| 0 | Done |
| 1 | An error, a refusal, a declined prompt, or `verify` / `selftest` found a problem |
| 2 | The game is running, a change was blocked, or the command line was wrong |
| 3 | A feature not available yet |

Errors print one plain line. Set `NMSVAULT_DEBUG=1` for the full details.

Listing commands never write to the vault; `scan`, notes and pins write only their own
records. Changes wait for one another, so only one runs at a time.
