# Installing

Back to the [README](../README.md).

## Windows

1. Download **`NMSSaveVault-Setup-v0.7.2.zip`** from the
   [latest release](https://github.com/GoodGuysFree/nms-save-vault/releases/latest) (under
   **Assets**).
2. Extract it.
3. Open the `NMSSaveVault` folder and run **`NMSSaveVault.exe`**.

That is all. Nothing is installed and you don't need Python. The app keeps its settings in
the same folder, so you can move the folder, put it on a USB stick, or delete it to be rid of
it. Next to the app is `nmsvault-cli.exe`, the [command line](cli.md) version.

**Shortcuts (optional).** Run **`install.bat`** from the zip. It copies the app to
`%LOCALAPPDATA%\Programs\NMSSaveVault` and offers a Desktop shortcut and a Start Menu entry.
Installing over an older version keeps your settings. No admin rights are needed, and nothing
is written to the registry. Windows may warn about running a `.bat` from a downloaded zip;
running `NMSSaveVault.exe` directly avoids that.

**Uninstalling.** Run **`uninstall.bat`**. It removes the app, its settings and the shortcuts.
Your game saves and your vault are not touched.

**Updating.** The app can update itself: when the update bar appears, press **Install update**.
See [Look, feel and updates](user-guide.md#look-feel-and-updates).

### Why Windows does not warn about an unknown publisher

`NMSSaveVault.exe` is an unchanged, renamed copy of the official Python program `pythonw.exe`,
which the Python Software Foundation signs. Windows trusts that signature, so it does not warn.
You can check it yourself in PowerShell:

```pwsh
Get-AuthenticodeSignature .\NMSSaveVault\NMSSaveVault.exe
# Status: Valid   SignerCertificate: CN=Python Software Foundation, ...
```

The signature vouches for Python, not for this app; signing the app itself would need a paid
certificate. Because the launcher is plain Python, it only works next to the `_runtime` folder
and the `.dll` files that come with it, and the file in the folder shows Python's icon (the
shortcuts use the app's own).

## Linux, Steam Deck and macOS

The portable kits are on the
[latest release](https://github.com/GoodGuysFree/nms-save-vault/releases/latest):

| Platform | Download |
|---|---|
| Linux / Steam Deck (x86_64) | `NMSSaveVault-v0.7.2-linux-x86_64.tar.gz` |
| macOS (Apple Silicon) | `NMSSaveVault-v0.7.2-macos-arm64.tar.gz` |

### First, back up your saves by hand

**Do this before you run the app for the first time.** The app has months of real use on
Windows, but has been run only a few times on Linux and **never on a Mac**. Its safety
checks are the same everywhere, but they are not yet proven on your system.

```sh
# Linux (Proton). If the game is on another drive or an SD card, run
# ./nmsvault-cli status first: it prints the folder it found. Copy that one.
cp -a ~/.local/share/Steam/steamapps/compatdata/275850/pfx/drive_c/users/steamuser/AppData/Roaming/HelloGames/NMS \
      ~/nms-save-backup-$(date +%F)

# macOS
cp -a ~/Library/Application\ Support/HelloGames/NMS ~/nms-save-backup-$(date +%F)
```

Check the copy is not empty: `ls ~/nms-save-backup-*/st_*/` should list `save*.hg` and
`mf_save*.hg` files. Keep it until you are sure all is well. To go back to it: close the game,
empty the live save folder, and copy your backup into it.

Steam Cloud is not a backup: it syncs, and will replace a good save with whatever it saw last.

### Then run it

```sh
tar -xzf NMSSaveVault-v0.7.2-linux-x86_64.tar.gz
cd NMSSaveVault
./NMSSaveVault          # the app; ./nmsvault-cli status for the command line
```

On macOS, open `NMSSaveVault.app`. The first time, **right-click it and choose Open**, because
it is not signed by a registered Apple developer. Keep it in the folder it came in.

Python and Tk come with the kit, and nothing is installed. The app's settings stay in the kit's
folder. Your backups do not: the vault is a folder of its own, by default
`~/.local/share/NMSSaveVault/Vault` on Linux and `~/Library/Application Support/NMSSaveVault/Vault`
on macOS, unless you choose another. Delete the kit's folder to be rid of the app; the vault stays. Self-updating is Windows only for now.

**Please tell us how it went**, working or not:
[open an issue](https://github.com/GoodGuysFree/nms-save-vault/issues). The most useful line
to include is the output of:

```sh
./_runtime/python/bin/python3 -c "import tkinter; print(tkinter.TkVersion); tkinter.Tk()"
```

The window's text is plain ASCII on every platform, because the Tk in the kits can only draw
basic Latin characters.

## Building it yourself

Windows kit (needs only Windows and an internet connection):

```pwsh
pwsh -ExecutionPolicy Bypass -File packaging\build_portable.ps1     # -> dist\NMSSaveVault\
pwsh -ExecutionPolicy Bypass -File packaging\make_installer_zip.ps1 # -> dist\NMSSaveVault-Setup.zip
```

The build downloads the official Python runtime from python.org and refuses anything not
validly signed by the Python Software Foundation.

Linux and macOS kits (builds on any OS, Windows included):

```sh
python packaging/build_posix_kit.py all
```

A release build also needs the automatic kill tests to have passed; see
[RELEASING.md](../RELEASING.md).
