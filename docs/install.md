# Installing

Back to the [README](../README.md).

## Windows

Download **`NMSSaveVault-Setup-v0.6.2.zip`** from the
[**Releases**](https://github.com/GoodGuysFree/nms-save-vault/releases) page (under the
release's **Assets**) and extract it. Open the `NMSSaveVault` folder and run
**`NMSSaveVault.exe`** — that is all. Everything (Python + Tkinter) is bundled, nothing is
installed, and the config (`state.json`, `accounts.ini`) is written beside the program, so the folder is
self-contained: move it, put it on a USB stick, delete it to be rid of it. Beside the GUI
launcher sits `nmsvault-cli.exe`, the same tool on the command line (see [Usage](cli.md)).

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

## Linux, Steam Deck and macOS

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

## Building the distributable yourself

```pwsh
pwsh -ExecutionPolicy Bypass -File packaging\build_portable.ps1     # -> dist\NMSSaveVault\
pwsh -ExecutionPolicy Bypass -File packaging\make_installer_zip.ps1 # -> dist\NMSSaveVault-Setup.zip
```

`build_portable.ps1` downloads the official runtime from python.org (the embeddable package,
plus `tcltk.msi` for Tkinter, which that package omits), caches both under
`build\runtime-cache\`, refuses to package anything not validly signed by the Python Software
Foundation, and lays the result out around a copy of `src\nms_save_vault`. Nothing needs to be
installed to build it.
