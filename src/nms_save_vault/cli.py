"""Command-line front end for NMS Save Vault.

Examples:
    nmsvault-cli status
    nmsvault-cli list
    nmsvault-cli show <entry-id>          # or: show live
    nmsvault-cli backup --label "before X"
    nmsvault-cli restore <entry-id>
    nmsvault-cli extract 9 --label "main"
    nmsvault-cli clear steam:9                    # the steps to empty a slot yourself
    nmsvault-cli repopulate --from <entry-id|path> --src-slot 9 --to-slot 3 [--yes]
    nmsvault-cli promote --slot 9 --member A
    nmsvault-cli import "D:\\some\\st_backup" [--copy]
    nmsvault-cli import "E:\\Backup\\_SaveVault" [--copy]   # a whole copied vault
    nmsvault-cli discover [--add]
    nmsvault-cli accounts --set 7656119...=Main    # hide the real account ids
    nmsvault-cli undo [--to steam:7 | --op OP_ID | --whole-folder]
    nmsvault-cli verify [live|<entry-id>|<path>]

  Live operations (what a slot is replaced by is kept in the vault first):
    nmsvault-cli place steam:7 --from <entry-id> --src-slot 3 [--member A|B] [--yes]
    nmsvault-cli swap steam:3 steam:7
    nmsvault-cli keep steam:7
    nmsvault-cli ops steam:7                      # the moves made to a slot
    nmsvault-cli recover [--op OP_ID --choice forward|back|leave]
    nmsvault-cli panic-restore [<entry-id>]       # a whole snapshot back, slot by slot

  The organizer (every save file, its versions and history):
    nmsvault-cli saves [--sort play_time] [--live-only] [--find TEXT] [--json]
    nmsvault-cli versions "Main Save" [--all]     # or a live slot: S9, X4
    nmsvault-cli board
    nmsvault-cli note "Main Save" --set "Next: Atlas path"
    nmsvault-cli note S9 --label "before the Atlas" --pin
    nmsvault-cli pin S9 [--off]
    nmsvault-cli history "Main Save" [--key | --all] [--json]   # the recorded tree, in lanes
    nmsvault-cli lineage comes-from <version> <parent> | --none  # your word over the record
    nmsvault-cli lineage unrelated <version> <version>
    nmsvault-cli lineage combine <save> <into-save> | split <version> [--name N]
    nmsvault-cli scan                             # record what the live slots hold now
    nmsvault-cli organizer bootstrap [--dry-run]  # read in the history of an existing vault
    nmsvault-cli index status | build | show <version> | changes <version>
"""
from __future__ import annotations

import argparse
import builtins
import json
import os
import re
import sys
import time
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

from . import cli_live
from .core import aliases, catalog, discover, locations, operations as ops
from .core import playtime, savedir, slotmap
from .core import state as appstate
from .core.catalog import Vault
from .core.organizer import Organizer
from .core.organizer.history import format_history
from .core.organizer.lineage import Corrections
from .core.organizer.notes import NoteConflict
from .core.organizer.readmodel import (
    SORT_KEYS,
    LineFilter,
    RefError,
    filter_lines,
    resolve_save,
    resolve_version,
    sort_lines,
)
from .core.liveops.errors import TargetError
from .core.organizer.store import StoreBusy, StoreReadOnly

_print = builtins.print


def print(*args, **kwargs) -> None:  # noqa: A001 - deliberate module-wide output filter
    """Print through the account-alias filter.

    Shadowing the builtin is what makes the guarantee structural: every line this
    module emits -- existing or added later -- is filtered, so a configured alias
    cannot leak a real account id. ``cmd_accounts`` calls ``_print`` directly; it is
    the one command meant to show the real ids.
    """
    _print(*(aliases.redact(a) for a in args), **kwargs)


def _die(message: str):
    """Exit with an error message, filtered like everything else the CLI prints."""
    sys.exit(aliases.redact(message))


def _err(message: str) -> None:
    """A note or refusal: stderr, so a script reading the result does not mistake it for one."""
    print(message, file=sys.stderr)


# --- formatting helpers ------------------------------------------------------


def _fmt_playtime(seconds: int) -> str:
    if not seconds:
        return "-"
    h, rem = divmod(int(seconds), 3600)
    m = rem // 60
    return f"{h}h{m:02d}"


def _fmt_ts(unix: int) -> str:
    if not unix:
        return "-"
    try:
        return datetime.fromtimestamp(unix).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return str(unix)


def _print_view(view: savedir.SaveDirView, where: str | None = None) -> None:
    """``where`` replaces the folder path when that is a temporary copy (a store backup)."""
    cloud = "   (Steam Cloud: on)" if view.steam_cloud else ""
    print(f"{'Backup' if where else 'Save folder'}: {where or view.path}   (account data: {'yes' if view.account_present else 'no'}){cloud}")
    print(f"{'Slot':<5}{'Name':<28}{'Difficulty':<11}{'Play Time':<10}{'Newest':<15}{'Saved':<18}Notes")
    print("-" * 100)
    for slot in sorted(view.slots):
        sv = view.slots[slot]
        if not sv.occupied:
            print(f"{slot:<5}{'<empty>':<28}")
            continue
        n = sv.newest
        notes = []
        for m in sv.members:
            if m.exists and m.note:
                notes.append(f"{m.save_type_label}:{m.note}")
        name = sv.display_name
        difficulty = n.info.difficulty_label if (n and n.info) else ""
        play = n.info.total_play_time if (n and n.info) else 0
        print(
            f"{slot:<5}{name[:27]:<28}{difficulty:<11}{_fmt_playtime(play):<10}"
            f"{(n.save_type_label if n else '?'):<15}"
            f"{_fmt_ts(n.effective_timestamp if n else 0):<18}{'; '.join(notes)}"
        )
        # show both members
        for m in sv.members:
            if m.exists:
                tag = "*" if (n and m.label == n.label) else " "
                sync = f"  [cloud: {m.cloud_status}]" if m.cloud_status else ""
                print(
                    f"    {tag}{m.save_type_label:<14}{m.save_name[:24]:<25} "
                    f"{('valid' if m.valid else 'INVALID'):<8} "
                    f"{_fmt_ts(m.effective_timestamp)}{sync}  {m.info.save_summary if m.info else ''}"
                )


# --- resolution helpers ------------------------------------------------------


def _resolve_live(args) -> Path:
    if args.live:
        return Path(args.live)
    # Prefer the active writable source (Steam or Xbox) recorded in the config.
    st = appstate.load()
    if st is not None:
        for s in st.live_sources:
            if s.writable and s.exists:
                return Path(s.path)
    d = locations.default_live_save_dir()
    if d is None:
        _die("error: could not locate a live NMS save folder; pass --live <dir>")
    return d


def _resolve_vault(args) -> Vault:
    if args.vault:
        root = Path(args.vault)
    else:
        st = appstate.load()
        root = Path(st.vault) if (st and st.vault) else locations.default_vault_dir()
    if (root / catalog.PRE_UPGRADE_COPY).is_file():
        _die("error: this is the pre-upgrade copy of a vault, not a vault to use; to go back "
             "to it run: nmsvault-cli store rollback")
    _upgrade_notice(root)
    return Vault(root).load()


def _upgrade_notice(root: Path) -> None:
    """An upgrade interrupted by a crash is cleaned up (only its own leftovers) and said."""
    from .core.store import upgrade

    notice = upgrade.startup_notice(root)
    if notice:
        print(f"note: {notice}", file=sys.stderr)


def _resolve_source(vault: Vault, value: str) -> Path:
    entry = vault.get(value)
    if entry is not None:
        return Path(entry.path)
    p = Path(value)
    if p.is_dir():
        return p
    _die(f"error: '{value}' is neither a backup id nor a folder (see: nmsvault-cli list)")


@contextmanager
def _source_folder(vault: Vault, value: str):
    """The folder of an entry id (a version-store entry through a verified temporary copy) or
    of a folder path."""
    from .core.store import classic

    entry = classic.find_entry(vault, value)
    if entry is None:
        yield _resolve_source(vault, value)
        return
    with classic.entry_folder(vault, entry) as folder:
        yield folder


# --- commands ----------------------------------------------------------------


def cmd_status(args) -> int:
    live = _resolve_live(args)
    vault = _resolve_vault(args)
    running = ops.safety.is_game_running()
    state = {True: "RUNNING (writes blocked)", False: "not running", None: "unknown"}[running]
    print(f"Game: {state}")
    from .core.store import classic

    count = len(classic.list_entries(vault))
    print(f"Vault: {vault.root}   ({count} backup{'' if count == 1 else 's'})")
    _print_view(savedir.scan_any(live))
    return 0


def cmd_list(args) -> int:
    from .core.store import classic

    vault = _resolve_vault(args)
    entries = sorted(classic.list_entries(vault), key=lambda e: e.id)
    if not entries:
        print("(the vault holds no backups; use 'backup', 'import' or 'discover --add')")
        return 0
    wide = max(26, max(len(e.id) for e in entries) + 2)
    print(f"{'ID':<{wide}}{'Kind':<10}{'Slots':<6}{'Label'}")
    print("-" * (wide + 40))
    for e in entries:
        print(f"{e.id:<{wide}}{e.kind:<10}{len(e.occupied_slots):<6}{e.label}")
    return 0


def cmd_show(args) -> int:
    if args.target == "live":
        _print_view(savedir.scan_any(_resolve_live(args)))
        return 0
    from .core.store import classic

    vault = _resolve_vault(args)
    entry = classic.find_entry(vault, args.target)
    if entry is None:
        _print_view(savedir.scan_any(_resolve_source(vault, args.target)))
        return 0
    print(f"{entry.id}  [{entry.kind}]  {entry.label}")
    print(f"path: {entry.path or '(in the version store)'}")
    print(f"{'Slot':<5}{'Name':<28}{'Newest':<15}{'Saved'}")
    print("-" * 70)
    for s in entry.slots:
        if s.occupied:
            ts = max((m.timestamp for m in s.members if m.present), default=0)
            newest = slotmap.save_type_label_of(s.newest_label or "") or "?"
            print(f"{s.slot:<5}{s.name[:27]:<28}{newest:<15}{_fmt_ts(ts)}")
    return 0


def cmd_backup(args) -> int:
    live = _resolve_live(args)
    vault = _resolve_vault(args)
    if not savedir.scan_any(live).occupied_slots:
        _die("error: that live folder holds no saves, so there is nothing to back up "
             "(check --live)")
    warns: list[str] = []
    entry = ops.create_full_backup(vault, live, label=args.label or "", include_cache=not args.no_cache, warnings=warns)
    print(f"created full backup '{entry.id}' ({len(entry.occupied_slots)} slots) "
          f"{('at ' + str(entry.path)) if entry.path else 'in the vault'}")
    _print_warnings(warns)
    return 0


def cmd_restore(args) -> int:
    from .core.store import classic

    live = _resolve_live(args)
    vault = _resolve_vault(args)
    entry = classic.find_entry(vault, args.entry_id)
    if entry is None:
        _die(f"error: no catalog entry '{args.entry_id}'")
    if entry.kind in classic.SLOT_KINDS:
        # A single-slot extract goes back into its own slot; mirroring the live folder
        # onto it would delete every other save.
        res = ops.restore_entry(
            vault, entry, live, allow_game_running=args.force, restore_accountdata=args.with_accountdata
        )
    else:
        res = ops.restore_full(
            vault, entry, live, mirror=not args.no_mirror, allow_game_running=args.force,
            restore_accountdata=args.with_accountdata,
        )
    _report(res)
    return 0


def cmd_extract(args) -> int:
    vault = _resolve_vault(args)
    warns: list[str] = []
    st = appstate.load()
    live_dirs = [Path(s.path) for s in st.live_sources] if st is not None else []
    with ExitStack() as stack:
        if args.source:
            source = stack.enter_context(_source_folder(vault, args.source))
        else:
            source = _resolve_live(args)
            live_dirs.append(source)                     # the live folder itself
        label = args.label or ""
        if not label and args.source:
            from .core.store import classic

            if classic.find_entry(vault, args.source) is not None:
                label = f"slot {args.slot} from {args.source}"
        entry = ops.extract_slot(vault, source, args.slot, label=label, warnings=warns, live_dirs=live_dirs)
    print(f"extracted slot {args.slot} -> '{entry.id}' at {entry.path or '(the version store)'}")
    _print_warnings(warns)
    return 0


def cmd_playtime(args) -> int:
    """Total play time across the live folders and the vault, one row per playthrough."""
    vault = _resolve_vault(args)
    st = appstate.load()
    if args.live:
        live = [args.live]
    else:
        live = [s.path for s in st.live_sources if s.exists] if st else [str(_resolve_live(args))]
    report = playtime.collect(vault, live)

    print(f"{'Play time':>10}  {'Platform':<12}{'Copies':>7}  Save")
    print("-" * 78)
    for p in report.playthroughs:
        mark = "" if p.identified else "  (by name)"
        print(
            f"{_fmt_playtime(p.play_time):>10}  {','.join(p.platforms):<12}{p.copies:>7}  "
            f"{aliases.redact(p.name)}{mark}"
        )
    print()
    print(
        f"{len(report.playthroughs)} playthroughs in {report.saves} save files across "
        f"{report.folders} folders (live + vault), totalling "
        f"{_fmt_playtime(report.total_play_time)} of play time."
    )
    if report.unidentified:
        n, u = report.unidentified, report.unsupported
        if u:
            print(
                f"{n} of them {'is' if n == 1 else 'are'} counted by name, so two runs with the same "
                "name would merge: no save id could be read, as a save predates the id the game now "
                "writes or is in the Xbox HGSAVEV2 container this version cannot read "
                f"({u} save file{'' if u == 1 else 's'})."
            )
        else:
            print(
                f"{n} of them {'is' if n == 1 else 'are'} counted by name: {'it predates' if n == 1 else 'they predate'} "
                "the save id the game now writes, so two runs with the same name would merge."
            )
    return 0


def _confirm(question: str) -> bool:
    """Ask on the terminal. A non-interactive run must pass --yes rather than be assumed
    to have agreed, so every way stdin can fail to produce an answer -- redirected from
    nowhere (EOFError), closed (ValueError), detached (OSError), interrupted -- answers no.
    """
    try:
        answer = input(f"{question} [y/N] ")
    except (EOFError, KeyboardInterrupt, ValueError, OSError):
        return False
    return answer.strip().lower() in ("y", "yes")


def cmd_repopulate(args) -> int:
    """Today's repopulate, as a ``place``: the plan is printed and confirmed first."""
    from . import cli_live
    from .core.liveops import classic, plan_place

    live = _resolve_live(args)
    vault = _resolve_vault(args)
    with ExitStack() as stack:
        source = stack.enter_context(_source_folder(vault, args.source)) if args.source else live
        ops._check_slot(args.src_slot)
        ops._check_slot(args.to_slot)
        ops._guard_same_platform(Path(source), live)
        ctx, ref = classic.open_context(vault, live)
        plan = plan_place(ctx, classic.folder_pair(Path(source), args.src_slot),
                          ref.target(args.to_slot))
        return cli_live._run(ctx, plan, args)


def cmd_promote(args) -> int:
    live = _resolve_live(args)
    vault = _resolve_vault(args)
    member = {"A": 0, "B": 1}[args.member.upper()]
    res = ops.promote_member(vault, live, args.slot, member, allow_game_running=args.force)
    _report(res)
    return 0


def cmd_import(args) -> int:
    vault = _resolve_vault(args)
    path = Path(args.path)
    if catalog.looks_like_vault_dir(path):
        res = ops.import_vault(vault, path, copy_into_vault=args.copy)
        _report(res)
        return 0
    warns: list[str] = []
    entry = ops.import_backup(vault, path, label=args.label or "", copy_into_vault=args.copy, warnings=warns)
    print(f"imported '{entry.id}' [{entry.kind}] ({len(entry.occupied_slots)} slots)")
    _print_warnings(warns)
    return 0


def cmd_discover(args) -> int:
    vault = _resolve_vault(args)
    live = discover.live_folders(discover.all_live_paths(appstate.load()))
    search = discover.find_backups(live=live, exclude=[vault.root])
    found = search.backups
    if not found:
        where = ", ".join(str(r) for r in search.roots) or "any NMS save folder (none found)"
        print(f"(no backups found under {where}; Xbox folders hold only live saves and are not searched)")
    known = {Path(e.path).resolve() for e in vault.entries}
    for d in found:
        new = d.resolve() not in known
        print(f"{'[+]' if new else '   '} {d}")
        if new and args.add:
            warns: list[str] = []
            entry = ops.import_backup(vault, d, label=d.name, copy_into_vault=False, warnings=warns)
            print(f"      added as {entry.id}")
            _print_warnings(warns)
    if search.skipped_live:
        n = len(search.skipped_live)
        print(f"skipped {n} live save folder{'' if n == 1 else 's'} (not backups)")
    vault_is_live, aliased = discover.entries_in_live_folders(vault, live)
    if vault_is_live:
        _err(
            f"note: the vault {vault.root} is or lies inside a live save folder; its entries "
            "are left as they are."
        )
    for e in aliased:
        _err(
            f"note: catalog entry '{e.id}' ({e.path}) is or lies inside a live save folder, "
            "not a backup; it is left as it is."
        )
    return 0


def cmd_verify(args) -> int:
    target = args.target or "live"
    where = None
    with ExitStack() as stack:
        if target == "live":
            path = _resolve_live(args)
        else:
            vault = _resolve_vault(args)
            path = stack.enter_context(_source_folder(vault, target))
            from .core.store import classic

            where = target if classic.find_entry(vault, target) is not None else None
        view = savedir.scan_any(path)
        bad = [
            (sv.slot, m.save_type_label, m.note)
            for sv in view.slots.values()
            for m in sv.present_members
            if not m.valid
        ]
        _print_view(view, where)
    if bad:
        print("\nINVALID saves:")
        for slot, label, note in bad:
            print(f"  slot {slot} {label}: {note}")
        return 1
    print("\nall present saves valid.")
    return 0


def _print_warnings(warnings: list[str]) -> None:
    for w in warnings:
        print(f"  warning: {w}")


_OP_WORDS = {
    "restore_extract": "restored a slot", "restore_full": "restored", "undo": "undone",
    "promote_member": "made newest", "import_vault": "imported a vault",
    "panic_restore": "restored from a snapshot",
}


def _report(res: ops.OpResult) -> None:
    what = _OP_WORDS.get(res.op, res.op.replace("_", " "))
    print(f"{what}: {'done' if res.ok else 'FAILED'} - {res.detail}")
    if res.changed:
        print(f"  changed: {', '.join(res.changed)}")
    _print_warnings(res.warnings)
    if res.op_id:
        print(f"  (undo available: nmsvault-cli undo --op {res.op_id})")
    elif res.snapshot_id:
        print(f"  (undo available: nmsvault-cli undo  -> restores snapshot {res.snapshot_id})")


def cmd_sources(args) -> int:
    """List the configured live sources; optionally (re)discover and merge new ones."""
    st = appstate.load()
    if st is None:
        st = discover.bootstrap_state()
        appstate.save(st)
        print("Initialised config by auto-discovery.")
    if args.rescan:
        added = discover.merge_live_sources(st)
        appstate.save(st)
        print(f"Rescan: added {added} new live source(s).")
    print(f"Config: {appstate.default_state_path()}")
    print(f"Vault:  {st.vault}\n")
    print(f"{'Role':<7}{'Platform':<9}{'Write':<7}{'Account':<20}Path")
    print("-" * 92)
    for s in st.sources:
        missing = "" if s.exists else "   (MISSING)"
        # Redact before padding: the column width has to be measured on what is shown.
        account = aliases.redact(s.account) or "-"
        print(
            f"{s.role:<7}{s.platform:<9}{('yes' if s.writable else 'no'):<7}"
            f"{account:<20}{s.path}{missing}"
        )
    if not st.sources:
        print("(none found)")
    return 0


def cmd_accounts(args) -> int:
    """List / set the display names that replace the real account ids.

    This is the one command that prints the real identifiers -- it is where they are
    configured, so it uses the unfiltered ``_print``.
    """
    path = aliases.default_path()
    amap = aliases.load(path)

    changed = False
    for pair in args.set or []:
        account, sep, alias = pair.partition("=")
        if not sep or not account.strip():
            _die(f"error: --set expects <account-id>=<display name>, got '{pair}'")
        amap.set(account, alias)
        changed = True
    for account in args.clear or []:
        amap.clear(account)
        changed = True
    if changed:
        aliases.save(amap, path)
        aliases.set_active(amap)

    st = appstate.load()
    known = [(s.platform, s.account) for s in (st.sources if st else []) if s.account]
    seen = {account for _p, account in known}
    known += [("-", account) for account in amap.entries if account not in seen]

    _print(f"Config: {path}" + ("" if path.is_file() else "   (not created yet)"))
    if not known:
        _print("(no accounts known yet -- run 'nmsvault-cli sources' first)")
        return 0
    _print("")
    _print(f"{'Platform':<9}{'Account id':<52}Shows as")
    _print("-" * 92)
    for platform, account in known:
        _print(f"{platform:<9}{account:<52}{amap.alias_for(account) or '(not set)'}")
    _print("")
    _print('Set:   nmsvault-cli accounts --set <account-id>="Display name"')
    _print("Clear: nmsvault-cli accounts --clear <account-id>")
    return 0


# --- the organizer -----------------------------------------------------------

_METHOD_WORDS = {"journal": "seen in the slot", "capture-sequence": "seen in backups",
                 "op": "put live by the app", "oplog": "put live by the app",
                 "owner": "set by you"}


def _organizer(args, *, writable: bool = False) -> Organizer:
    """The organizer over the configured vault. Only the commands that write (scan, note and
    pin changes, bootstrap) open it ``writable``; everything else opens it read-only, so not
    even the catalog is tidied (D1 2.14.2) - the per-machine scan cache is still kept."""
    st = appstate.load()
    if args.vault:
        root = Path(args.vault)
    else:
        root = Path(st.vault) if (st and st.vault) else locations.default_vault_dir()
    if args.live:
        # --live names the one live folder to look at, instead of the configured sources.
        live = Path(args.live)
        sources = [appstate.Source(id="live", platform=savedir.platform_of(live) or "steam",
                                   account=discover.steam_account_id(live) or live.name,
                                   path=str(live), label="Live")]
    else:
        sources = st.live_sources if st is not None else discover.discover_live_sources()
    keep_cache = not getattr(args, "no_cache", False)
    org = Organizer(root, sources, read_only=not writable, machine_cache=keep_cache)
    for problem in org.problems:
        print(f"note: {problem}", file=sys.stderr)
    return org


def _model(args, *, writable: bool = False):
    """Listings look and never record (D1 O-D1-3): only the per-machine cache is written."""
    org = _organizer(args, writable=writable)
    return org, org.refresh(record=False)


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=1))


def _resolve(fn, model, ref):
    try:
        return fn(model, cli_live.badge_ref(ref))
    except RefError as exc:
        _die(f"error: {exc}")


def cmd_saves(args) -> int:
    _, model = _model(args)
    wanted = LineFilter(live=True if args.live_only else None, store=args.platform,
                        text=args.find or "")
    lines = sort_lines(filter_lines(model.lines(), wanted), args.sort)
    if args.json:
        _print_json(model.to_dict(lines))
        return 0
    if not lines:
        print("(no save files found)")
        return 0
    print(f"{'Name':<30}{'Live':<12}{'Versions':<10}{'Play':<9}{'Last played':<18}"
          f"{'Difficulty':<12}Note")
    print("-" * 110)
    for line in lines:
        live = ",".join(b.label for b in line.live) or "-"
        versions = f"{line.version_count}" + (f"+{line.gone_count}" if line.gone_count else "")
        mark = "*" if line.pinned else " "
        print(f"{mark}{line.name[:28]:<29}{live:<12}{versions:<10}"
              f"{_fmt_playtime(line.play_time):<9}{_fmt_ts(line.last_played):<18}"
              f"{line.difficulty[:11]:<12}{line.note_preview[:40]}")
    return 0


def cmd_versions(args) -> int:
    _, model = _model(args)
    pid = _resolve(resolve_save, model, args.save)
    rows = model.versions(pid)
    if not args.all:
        rows = tuple(r for r in rows if r.key)
    if args.json:
        _print_json(model.to_dict(rows))
        return 0
    line = model.line(pid)
    shown = "" if args.all else f" ({len(rows)} key versions; --all for every one)"
    print(f"{line.name}: {line.version_count} versions{shown}")
    print(f"{'Saved':<18}{'Play':<9}{'Version':<10}{'Parent':<22}{'Where':<34}Notes")
    print("-" * 110)
    for r in rows:
        parent = _METHOD_WORDS.get(r.parent_method or "", "") if r.parent else "by date"
        where = r.locations[0].label if r.locations else ("gone" if "gone" in r.flags else "-")
        flags = sorted("pinned" if f == "locked" else f      # a version's pin (GGF 2026-11-20)
                       for f in r.flags & {"live", "tip", "fork", "edited", "locked", "placed",
                                           "evicted"})
        flags += [f"edited-by:{a}" for a in r.edited_by]
        notes = " ".join(filter(None, [r.label, ",".join(flags)]))
        print(f"{_fmt_ts(r.saved_at):<18}{_fmt_playtime(r.play_time):<9}{r.head[:8]:<10}"
              f"{parent:<22}{where[:33]:<34}{notes}")
    return 0


_VAULT_WORDS = {"durable": "yes", "partial": "some", "outside-vault": "outside only",
                "none": "NO BACKUP"}


def cmd_board(args) -> int:
    _, model = _model(args)
    board = model.live_board()
    if args.json:
        _print_json(model.to_dict(board))
        return 0
    for source in board.sources:
        cloud = {True: "  (Steam Cloud: on)", False: "", None: ""}[source.steam_cloud]
        print(f"{source.label}{cloud}")
        print(f"  {'Slot':<7}{'Save':<30}{'Play':<9}{'Saved':<18}{'In vault':<15}Free first")
        for slot in source.slots:
            name = {"empty": "<empty>", "unreadable": "<cannot be read>"}.get(slot.state,
                                                                                slot.name)
            pin = " (pinned)" if slot.pinned else ""
            held = "-" if slot.state == "empty" else _VAULT_WORDS.get(slot.vault_copy, slot.vault_copy)
            rank = "" if slot.suggest_rank is None else str(slot.suggest_rank + 1)
            print(f"  {slot.label:<7}{(name + pin)[:29]:<30}{_fmt_playtime(slot.play_time):<9}"
                  f"{_fmt_ts(slot.saved_at):<18}{held:<15}{rank}")
    return 0


def cmd_note(args) -> int:
    version_flags = (args.label is not None or args.comment is not None or args.lock
                     or args.unlock)
    writes = version_flags or args.set is not None or args.append is not None
    org, model = _model(args, writable=writes)
    try:
        if version_flags:
            row = _resolve(resolve_version, model, args.ref)
            note = org.notes.set_version_note(
                row.head, pair=row.pair, pid=row.pid, label=args.label, comment=args.comment,
                locked=True if args.lock else (False if args.unlock else None))
            state = "pinned" if note.locked else "not pinned"
            label = f"label {note.label!r}" if note.label else "no label"
            print(f"Version {row.head[:8]}: {label}, {state}")
            if args.set is None and args.append is None:
                return 0
            pid = row.pid                            # --set/--append go to its save file
        else:
            pid = _resolve(resolve_save, model, args.ref)
        current = org.notes.save_note(pid)
        if args.history:
            for rev in (current.history if current else ()):
                print(f"--- revision {rev.rev}, {_fmt_ts(rev.at)}")
                print(rev.text)
            if current and current.rev:
                print(f"--- revision {current.rev} (now), {_fmt_ts(current.at)}")
                print(current.text)
            return 0
        if args.set is None and args.append is None:
            print(current.text if current and current.text else "(no note)")
            return 0
        before = current.text if current else ""
        text = args.set if args.set is not None else "\n".join(filter(None, [before, args.append]))
        saved = org.notes.set_save_note(pid, text, base_rev=current.rev if current else None)
        print(f"Note saved (revision {saved.rev}).")
        return 0
    except (NoteConflict, StoreBusy, StoreReadOnly, ValueError) as exc:
        _die(f"error: {exc}")


def cmd_pin(args) -> int:
    org, model = _model(args, writable=True)
    pid = _resolve(resolve_save, model, args.save)
    try:
        org.notes.set_pinned(pid, not args.off)
    except (StoreBusy, StoreReadOnly) as exc:
        _die(f"error: {exc}")
    state = "no longer pinned" if args.off else "pinned: never suggested as the save to replace"
    print(f"{model.line(pid).name}: {state}")
    return 0


class _LocalTime(tzinfo):
    """This machine's time zone for any date (daylight saving included), the way every other
    time this program prints is shown; ``format_history`` only formats through ``fromtimestamp``."""

    def utcoffset(self, dt):
        return timedelta(0)

    def dst(self, dt):
        return timedelta(0)

    def tzname(self, dt):
        return "local"

    def fromutc(self, dt):
        seconds = (dt.replace(tzinfo=None) - datetime(1970, 1, 1)).total_seconds()
        return datetime.fromtimestamp(seconds).replace(tzinfo=self)


_LOCAL = _LocalTime()


def cmd_history(args) -> int:
    _, model = _model(args)
    pid = _resolve(resolve_save, model, args.save)
    mode = "key" if args.key else ("all" if args.all else "default")
    graph = model.history(pid, mode)
    if args.json:
        _print_json(model.to_dict(graph))
        return 0
    line = model.line(pid)
    live: dict[str, list[str]] = {}
    for badge in line.live:
        live.setdefault(badge.head, []).append(badge.label)
    behind = {tip.head: tip.behind_by for tip in line.platform_tips if tip.behind_by}
    for text in format_history(graph, line.name, live=live, behind=behind, tz=_LOCAL):
        print(text)
    for problem in graph.problems:
        _err(f"note: {problem}")
    return 0


def _vid_of(model, ref: str) -> str:
    """A version id for ``ref``: the head of the version it names, or the partner when the
    reference is that member's own id (a fork point can be one)."""
    row = _resolve(resolve_version, model, ref)
    prefix = ref.strip().lower()
    if row.partner and row.partner.startswith(prefix) and not row.head.startswith(prefix):
        return row.partner
    return row.head


def cmd_lineage(args) -> int:
    org, model = _model(args, writable=True)
    cor = Corrections(org.store, org.clock)
    action = args.lineage_command
    try:
        if action in ("set-parent", "comes-from"):
            child = _vid_of(model, args.version)
            if args.parent is None and not args.none:
                _die("error: give the version it comes from, or --none if it comes from nothing")
            parent = None if args.none else _vid_of(model, args.parent)
            cor.set_parent(child, parent, note=args.note or "", graph=model.graph,
                           line_of=model.line_of)
            print(f"{child[:8]}: " + ("no known parent" if parent is None
                                     else f"comes from {parent[:8]}"))
        elif action == "unrelated":
            a, b = _vid_of(model, args.version), _vid_of(model, args.other)
            cor.mark_unrelated(a, b, note=args.note or "")
            print(f"{a[:8]} and {b[:8]}: no longer linked (any link you drew between them "
                  "is taken back)")
        elif action == "list":
            if not cor.state().corrections:
                print("(no corrections)")
            for c in cor.state().corrections:
                what = (f"{c.get('child', '')[:8]} comes from "
                        f"{(c.get('parent') or 'nothing')[:8]}" if c.get("kind") == "set_parent"
                        else f"{c.get('a', '')[:8]} and {c.get('b', '')[:8]} are not related")
                print(f"{c.get('id')}  {what}")
        elif action == "undo":
            ids = [c["id"] for c in cor.state().corrections
                   if isinstance(c.get("id"), str) and c["id"].startswith(args.correction)]
            if len(ids) != 1:
                _die(f"error: {len(ids)} corrections start with {args.correction!r} "
                     "(see: lineage list)")
            cor.remove_correction(ids[0])
            print(f"Correction {ids[0]} undone.")
        elif action == "combine":
            pid = _resolve(resolve_save, model, args.save)
            into = _resolve(resolve_save, model, args.into)
            cor.combine([pid], into, names={pid: model.line(pid).name})
            print(f"{model.line(pid).name} is now part of {model.line(into).name} "
                  f"(to separate them: nmsvault-cli lineage uncombine {pid[:8]})")
        elif action == "uncombine":
            joined = [a["pid"] for a in cor.state().aliases if isinstance(a.get("pid"), str)]
            ref = args.save.strip().upper()
            found = [p for p in joined if len(ref) >= 6 and p.upper().startswith(ref)]
            lines: list = []
            named = not found
            if not found:       # a name: the one it was combined as, or the save file it joined
                lines = [ln for ln in model.lines()
                         if args.save.strip().casefold() in
                         {n.casefold() for n in (ln.name, *ln.former_names)}]
                found = sorted({p for ln in lines for p in ln.raw_pids if p in joined})
            if not found and not lines:
                line = model.line(_resolve(resolve_save, model, args.save))
                found = [p for p in line.raw_pids if p in joined]
            if len(found) != 1:
                _die("error: name the save file to separate by its name or the start of its id "
                     "(6+ hex digits) - " + (f"{len(found)} are joined here"
                                              if found else "none was combined"))
            cor.uncombine(found[0])
            print(f"{args.save if named else found[0][:8]} is a save file of its own again")
        elif action == "split":
            vid = _vid_of(model, args.version)
            pid = model.line_of(vid)
            branch = sorted({v for r in model.versions(pid) for v in r.pair
                             if v and model.graph.descends_from(v, vid)})
            new = cor.split(model.raw_pid_of(vid), branch, args.name or "")
            print(f"{len(branch)} version(s) are now the save file {new}")
            print(f"  to take it back: nmsvault-cli lineage unsplit {new}")
        elif action == "unsplit":
            try:
                pid = _resolve(resolve_save, model, args.save)
            except SystemExit:
                known = {sp.get("pid") for sp in cor.state().splits}
                if args.save.strip() not in known:
                    raise
                pid = args.save.strip()         # the id `split` printed
            cor.unsplit(pid)
            print("The split is undone.")
    except (StoreBusy, StoreReadOnly, ValueError) as exc:
        _die(f"error: {exc}")
    return 0


def cmd_scan(args) -> int:
    org = _organizer(args, writable=True)
    try:
        model = org.refresh(record=True)
    except (StoreBusy, StoreReadOnly) as exc:
        _die(f"error: {exc}")
    observed = org.observed
    if observed is None:
        why = "; ".join(org.problems) or "the vault cannot be written"
        _die(f"error: nothing was recorded - the organizer is read-only here ({why})")
    labels = {slot.target: slot.label for src in model.live_board().sources for slot in src.slots}
    print(f"Journaled {observed.written} live slot(s).")
    for event in observed.events:
        if event.kind != "first-seen":
            print(f"  {labels.get(event.target, '?'):<6}{event.kind}")
    reasons: dict[str, int] = {}
    for _, reason in observed.skipped:
        reasons[reason] = reasons.get(reason, 0) + 1
    for reason, count in sorted(reasons.items()):
        print(f"  not recorded ({reason}): {count} slot(s)")
    return 0


def cmd_organizer_bootstrap(args) -> int:
    org = _organizer(args, writable=not args.dry_run)
    try:
        report = org.bootstrap(dry_run=args.dry_run)
    except (StoreBusy, StoreReadOnly) as exc:
        _die(f"error: {exc}")
    edges = report.edges_by_method
    print(("Would build" if report.dry_run else "Built") +
          f" the history of {report.lines} save files from {report.folders_scanned} folders "
          f"({report.versions} versions) in {report.seconds:.1f} s.")
    print(f"  links seen in backups: {edges.get('capture-sequence', 0)}; put live by the app: "
          f"{edges.get('oplog', 0) + edges.get('op', 0)}; branch points: {len(report.forks)}")
    print(f"  journal records: {report.journal_records}; old log lines placed: "
          f"{report.ops_resolved}, not placed: {len(report.ops_unresolved)}")
    print(f"  live saves with no copy in the vault: {report.at_risk_live}")
    for line, reason in report.ops_unresolved:
        print(f"  not placed - {line}: {reason}")
    for entry, reason in report.entries_skipped:
        print(f"  backup {entry}: {reason}")
    return 0


# --- argument parser ---------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="nmsvault-cli", description="NMS Save Vault",
        epilog="A live slot is written steam:7 or S7, gog:7 or G7, xbox:4 or X4 (S2.7 for the "
               "second account's slot 7); every command that takes a slot accepts both forms.")
    p.add_argument("--live", help="path to the live st_<id> (or GOG DefaultUser) save folder")
    p.add_argument("--vault", help="path to the vault folder")
    sub = p.add_subparsers(dest="command", required=True)
    from . import cli_live, cli_store
    cli_store.add_commands(sub)
    cli_live.add_commands(sub)

    sub.add_parser("status", help="show the live folder and slot table").set_defaults(func=cmd_status)
    sub.add_parser("list", help="list the backups in the vault").set_defaults(func=cmd_list)
    sub.add_parser(
        "playtime", help="total play time across live saves and the vault, deduplicated"
    ).set_defaults(func=cmd_playtime)

    s = sub.add_parser("sources", help="list configured live sources (Steam/Xbox accounts)")
    s.add_argument("--rescan", action="store_true", help="re-detect live folders and merge any new ones")
    s.set_defaults(func=cmd_sources)

    s = sub.add_parser("show", help="show slots of an entry (or 'live')")
    s.add_argument("target", help="a backup id, a folder, or 'live'")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("backup", help="full backup of the live folder")
    s.add_argument("--label", default="", help="a name for the backup in the catalog")
    s.add_argument("--no-cache", action="store_true", help="exclude the cache/ thumbnails")
    s.set_defaults(func=cmd_backup)

    s = sub.add_parser("restore", help="restore a backup into the live folder")
    s.add_argument("entry_id", help="the backup to put back (see: nmsvault-cli list)")
    s.add_argument("--no-mirror", action="store_true", help="kept for old scripts: slots the backup does not hold are always left alone")
    s.add_argument("--force", action="store_true", help="go on when it cannot be checked whether the game is running "
                                          "(a running game always refuses)")
    s.add_argument(
        "--with-accountdata", action="store_true",
        help="also roll the account data (unlocks, settings) back to the backup's",
    )
    s.set_defaults(func=cmd_restore)

    s = sub.add_parser("extract", help="extract a single slot aside")
    s.add_argument("slot", type=int, help="the slot number to lift aside")
    s.add_argument("--from", dest="source", help="source entry id or folder (default: live)")
    s.add_argument("--label", default="", help="a name for the extract in the catalog")
    s.set_defaults(func=cmd_extract)

    s = sub.add_parser("repopulate", help="write a slot from a backup into a live slot")
    s.add_argument("--from", dest="source", help="source entry id or folder (default: live)")
    s.add_argument("--src-slot", type=int, required=True, help="the slot to take the save from")
    s.add_argument("--to-slot", type=int, required=True, help="the live slot to put it in")
    s.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    s.add_argument("--confirm", action="append", default=[], metavar="CODE",
                   help="answer a confirmation the plan asks (repeatable)")
    s.add_argument("--force", action="store_true",
                   help="go on when it cannot be checked whether the game is running")
    s.set_defaults(func=cmd_repopulate)

    s = sub.add_parser("promote", help="force a slot member to be the newest")
    s.add_argument("--slot", type=int, required=True, help="the live slot")
    s.add_argument("--member", choices=["A", "B", "a", "b"], required=True,
                   help="the save to make the newest (the game loads that one)")
    s.add_argument("--force", action="store_true",
                   help="go on when it cannot be checked whether the game is running")
    s.set_defaults(func=cmd_promote)

    s = sub.add_parser("import", help="register a save folder, or a whole copied vault, in the catalog")
    s.add_argument("path", help="the save folder (or copied vault) to register")
    s.add_argument("--copy", action="store_true", help="copy files into the vault instead of indexing in place")
    s.add_argument("--label", default="", help="a name for the entry in the catalog")
    s.set_defaults(func=cmd_import)

    s = sub.add_parser("discover", help="find existing backups under the NMS root")
    s.add_argument("--add", action="store_true", help="add newly found backups to the catalog (in place)")
    s.set_defaults(func=cmd_discover)

    s = sub.add_parser(
        "accounts",
        help="show/set the display names that hide the real Steam/Xbox account ids",
    )
    s.add_argument("--set", action="append", metavar="ID=NAME",
                   help="show NAME wherever account ID would appear (repeatable)")
    s.add_argument("--clear", action="append", metavar="ID",
                   help="drop an account's display name (repeatable)")
    s.set_defaults(func=cmd_accounts)

    s = sub.add_parser("verify", help="scan and validate a folder (live/entry/path)")
    s.add_argument("target", nargs="?", help="'live' (default), a backup id, or a folder")
    s.set_defaults(func=cmd_verify)

    s = sub.add_parser("saves", help="every save file, live and in the vault, one line each")
    s.add_argument("--sort", choices=SORT_KEYS, default="last_played", help="what to order by")
    s.add_argument("--live-only", action="store_true", help="only save files that are live")
    s.add_argument("--platform", choices=["steam", "gog", "xbox"],
                   help="only this platform (GOG is its own, never counted as Steam)")
    s.add_argument("--find", help="text in the name, a former name or the note")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.add_argument("--no-cache", action="store_true", help="hash everything; keep no cache")
    s.set_defaults(func=cmd_saves)

    s = sub.add_parser("versions", help="the versions of one save file")
    s.add_argument("save", help="its name, 6+ hex digits of its id, or a live slot like S9")
    s.add_argument("--all", action="store_true", help="every version, not only the key ones")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.add_argument("--no-cache", action="store_true", help="hash everything; keep no cache")
    s.set_defaults(func=cmd_versions)

    s = sub.add_parser("board", help="the 15 slots of every live folder")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.add_argument("--no-cache", action="store_true", help="hash everything; keep no cache")
    s.set_defaults(func=cmd_board)

    s = sub.add_parser("note", help="show or write the note of a save file or a version")
    s.add_argument("ref", help="a save file, or with --label/--comment/--pin a version")
    group = s.add_mutually_exclusive_group()
    group.add_argument("--set", help="replace the save file's note")
    group.add_argument("--append", help="add a line to the save file's note")
    group.add_argument("--history", action="store_true", help="every revision of the note")
    s.add_argument("--label", help="a version's label")
    s.add_argument("--comment", help="a version's comment")
    lock = s.add_mutually_exclusive_group()
    # --lock / --unlock: the older names, still taken (GGF 2026-11-20: lock is called pin)
    lock.add_argument("--pin", "--lock", dest="lock", action="store_true",
                      help="pin the version: thinning never deletes it")
    lock.add_argument("--unpin", "--unlock", dest="unlock", action="store_true",
                      help="take the version's pin off")
    s.set_defaults(func=cmd_note)

    s = sub.add_parser("pin", help="never suggest a save file's slot for another save")
    s.add_argument("save", help="the save file: its name, 6+ hex digits of its id, or S9 / steam:9")
    s.add_argument("--off", action="store_true", help="remove the pin")
    s.set_defaults(func=cmd_pin)

    s = sub.add_parser("history", help="the recorded history of a save file, as a tree")
    s.add_argument("save", help="the save file: its name, 6+ hex digits of its id, or S9 / steam:9")
    group = s.add_mutually_exclusive_group()
    group.add_argument("--key", action="store_true", help="only the key versions")
    group.add_argument("--all", action="store_true", help="fold nothing")
    s.add_argument("--json", action="store_true", help="machine-readable output")
    s.add_argument("--no-cache", action="store_true", help="hash everything; keep no cache")
    s.set_defaults(func=cmd_history)

    s = sub.add_parser("lineage", help="correct the history: what comes from what, and which "
                                       "save files are one")
    lin = s.add_subparsers(dest="lineage_command", required=True)
    for name in ("set-parent", "comes-from"):
        c = lin.add_parser(name, help="say which version a version comes from")
        c.add_argument("version", help="the version (8+ hex digits, S9, or <save>@YYYY-MM-DD)")
        c.add_argument("parent", nargs="?", help="the version it comes from")
        c.add_argument("--none", "--root", dest="none", action="store_true",
                       help="it comes from nothing known")
        c.add_argument("--note", help="why, for your own record")
    c = lin.add_parser("unrelated", help="two versions are not related; drop any link")
    c.add_argument("version", help="the first version")
    c.add_argument("other", help="the second version")
    c.add_argument("--note", help="why, for your own record")
    lin.add_parser("list", help="the corrections you have made")
    c = lin.add_parser("undo", help="take back one correction (an id, or its start)")
    c.add_argument("correction", help="the correction's id (see: lineage list)")
    c = lin.add_parser("combine", help="make a save file part of another")
    c.add_argument("save", help="the save file to join")
    c.add_argument("into", help="the save file it becomes part of")
    c = lin.add_parser("uncombine", help="undo a combine")
    c.add_argument("save", help="the joined save file: its name or 6+ hex digits of its id")
    c = lin.add_parser("split", help="split a version and what came after it into a new save file")
    c.add_argument("version", help="the version where the new save file starts")
    c.add_argument("--name", help="a name for the new save file")
    c = lin.add_parser("unsplit", help="undo a split")
    c.add_argument("save", help="the split save file: its name, or the id 'split' printed")
    s.set_defaults(func=cmd_lineage)

    s = sub.add_parser("scan", help="record what the live slots hold now")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("organizer", help="organizer upkeep")
    org_sub = s.add_subparsers(dest="organizer_command", required=True)
    b = org_sub.add_parser("bootstrap", help="read in the history of an existing vault")
    b.add_argument("--dry-run", action="store_true", help="compute and report; write nothing")
    b.set_defaults(func=cmd_organizer_bootstrap)

    from . import index_cli
    index_cli.add_arguments(sub.add_parser("index", help="the content index: facts read from every save version"))
    sub.add_parser(
        "selftest", help="read-only: does this app still understand every live save and vault "
                         "version? (counts only; exit 1 means an app update is needed)"
    ).set_defaults(func=cmd_selftest)
    _show_globals(p)
    return p


def _show_globals(parser: argparse.ArgumentParser) -> None:
    """--live and --vault are read before the subcommand is parsed (see ``parse_args``); listing
    them on every command only makes --help tell where they go."""
    subs = next((a for a in parser._actions if isinstance(a, argparse._SubParsersAction)), None)
    if subs is None:
        group = parser.add_argument_group("where (also accepted before the command)")
        group.add_argument("--live", metavar="FOLDER", default=argparse.SUPPRESS,
                           help="the live st_<id> save folder (default: the configured one)")
        group.add_argument("--vault", metavar="FOLDER", default=argparse.SUPPRESS,
                           help="the vault folder (default: the configured one)")
        return
    for sub in subs.choices.values():
        _show_globals(sub)


def cmd_selftest(args) -> int:
    """Decode every live save and vault version in memory and report counts (no ids, no names,
    nothing written anywhere)."""
    from .core import locations
    from .core import selftest
    from .core import state as appstate
    from .core.index import vaultlink

    state = appstate.load()
    vault = Path(args.vault) if args.vault else (
        Path(state.vault) if (state and state.vault) else locations.default_vault_dir())
    if args.live:
        sources = [vaultlink.Source(id="live", platform=savedir.platform_of(args.live) or "steam",
                                    account="", path=args.live)]
    else:
        sources = vaultlink.default_sources()
    report = selftest.run(vault, sources)
    for line in report.lines():
        print(line)
    return report.exit_code


def _absolutize(args) -> None:
    """Relative paths given on the command line mean the current directory, resolved here at
    the boundary; the core never reads a relative or empty path (it would read whatever the
    process happens to be in). ``--from`` is an entry id or a folder: a folder only when it
    exists as one."""
    for name in ("live", "vault", "path", "copy", "copy_to"):
        value = getattr(args, name, None)
        if isinstance(value, str) and value.strip():
            setattr(args, name, str(Path(value).resolve()))
    source = getattr(args, "source", None)
    if isinstance(source, str) and source.strip() and not Path(source).is_absolute()             and Path(source).exists():
        args.source = str(Path(source).resolve())
    fallbacks = getattr(args, "fallbacks", None)
    if isinstance(fallbacks, list):
        args.fallbacks = [str(Path(v).resolve()) if isinstance(v, str) and v.strip() else v
                          for v in fallbacks]


def parse_args(argv=None):
    """Parse the command line. ``--live`` and ``--vault`` may stand before or after the
    subcommand: the packaged ``nmsvault-cli.exe`` is CPython's own launcher, which rejects an
    unknown first option ("unknown option --vault") before the app runs, so the kit's users
    write ``nmsvault-cli.exe index build --vault V``."""
    argv = sys.argv[1:] if argv is None else list(argv)
    globals_ = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    globals_.add_argument("--live")
    globals_.add_argument("--vault")
    found, rest = globals_.parse_known_args(argv)
    args = build_parser().parse_args(rest)
    for name in ("live", "vault"):
        if getattr(found, name) is not None:
            setattr(args, name, getattr(found, name))
    return args


#: Commands that may start a vault at a path that does not exist yet.
_MAY_START_VAULT = {"backup", "import", "extract", "store", "selftest", "discover", "sources",
                    "accounts"}


def _check_paths(args) -> None:
    """--live and --vault must name what they say before anything reads them: a missing
    folder would otherwise read as an empty vault, or a clean live folder."""
    live = getattr(args, "live", None)
    if live:
        p = Path(live)
        if not p.exists():
            _die(f"error: --live {p} does not exist; give the path of a live save folder "
                 "(st_<id> on Steam)")
        if not p.is_dir():
            _die(f"error: --live {p} is a file, not a save folder")
    vault = getattr(args, "vault", None)
    if vault:
        p = Path(vault)
        if p.exists() and not p.is_dir():
            _die(f"error: --vault {p} is a file, not a vault folder")
        if not p.exists():
            if not p.parent.exists():
                _die(f"error: --vault {p}: its parent folder does not exist; is the drive "
                     "connected?")
            if getattr(args, "command", None) not in _MAY_START_VAULT:
                _die(f"error: there is no vault at {p}; 'nmsvault-cli backup --vault ...' starts one")


def main(argv=None) -> int:
    # Save names/summaries can contain Unicode the Windows console (cp1252) can't encode.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, ValueError):
            pass
    args = parse_args(argv)
    _absolutize(args)
    try:
        _check_paths(args)
        return args.func(args)
    except ops.FeatureNotYetAvailableError as e:
        print(str(e), file=sys.stderr)
        return 3
    except ops.GameRunningError as e:
        hint = ("(if you are sure the game is closed, run the command again with --force)"
                if e.unknown else "(close the game, then run the command again)")
        print(f"refused: {e}\n{hint}", file=sys.stderr)
        return 2
    except TargetError as e:
        print(f"error: {cli_live.explain(e)}", file=sys.stderr)
        return 1
    except ops.OperationError as e:
        print(f"error: {cli_live.cli_words(str(e))}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("cancelled", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, EOFError) as e:
        if cli_live.debugging():
            raise
        text = cli_live.explain(e)
        hint = "" if "NMSVAULT_DEBUG" in text else " (NMSVAULT_DEBUG=1 shows the full trace)"
        print(f"error: {text}{hint}", file=sys.stderr)
        return 1
    finally:
        for notice in appstate.take_notices():       # e.g. a damaged state.json put aside
            print(f"note: {notice}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
