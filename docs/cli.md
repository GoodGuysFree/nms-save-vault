# Command line

`nmsvault-cli` does everything the window does. Back to the [README](../README.md).

The Organizer's commands are: `saves`, `versions`, `board`, `history`,
`lineage`, `place`, `swap`, `keep`, `undo`, `ops`, `recover`, `index`, `store` and
`selftest`. Options go after the command:

```pwsh
nmsvault-cli saves --vault D:\Vault                 # every save file, one line each
nmsvault-cli versions "Main Save" --vault D:\Vault  # its versions
nmsvault-cli history "Main Save" --vault D:\Vault   # what changed between them
nmsvault-cli swap steam:3 steam:9 --vault D:\Vault
nmsvault-cli selftest --vault D:\Vault
```

## All commands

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
