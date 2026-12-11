# NMS Save Vault

**Unlimited save slots for No Man's Sky on PC.** NMS Save Vault backs up your saves, keeps
every version of every save, and puts any of them back into one of the game's 15 slots,
safely. It works with Steam, GOG and Xbox / Game Pass.

[![Watch the video on YouTube](https://img.youtube.com/vi/j2Rs282A-wA/maxresdefault.jpg)](https://youtu.be/j2Rs282A-wA)
*The app in action: [watch on YouTube](https://youtu.be/j2Rs282A-wA).*

## Download

**Windows:** download `NMSSaveVault-Setup-v0.7.2.zip` from the
[**latest release**](https://github.com/GoodGuysFree/nms-save-vault/releases/latest), extract
it, and run **`NMSSaveVault.exe`** in the `NMSSaveVault` folder. Nothing is installed and you
don't need Python. For Start Menu and Desktop shortcuts, run `install.bat` from the zip.

**Linux, Steam Deck and macOS:** portable kits are on the same page. They are much less tested
than Windows, so **copy your save folder somewhere safe by hand first**.
[How to install them](docs/install.md#linux-steam-deck-and-macos).

On Windows the app can update itself. It asks first whether it may check GitHub for new versions.

## What it does

* **Backs up** all your save folders (Steam, GOG and Xbox) in one click. A backup only
  stores what changed, so you can keep hundreds.
* **Shows every save you have**, in a slot or only in the vault, one line each, with its
  versions and what is inside: story progress, bases, ships, companions, play time.
* **Puts any version back** into any slot, swaps two slots, and moves saves between Steam,
  GOG and Xbox.
* **Undoes** any change it made to your saves. (Thinning the vault and removing old vault
  folders delete for good, and say so before they do.)
* **Finds things:** search the whole vault for a base, a ship or a galaxy, see a save's
  history and what changed, compare two versions, and keep notes.
* **Hides your account ids** behind names you choose, for screenshots and streams.

## Is it safe?

* **The save being replaced always goes to the vault first.**
* Every change is checked when it is done, and put back if it is wrong (on Xbox, the
  game's second copy of a save is the one exception: see the [known issues](docs/known-issues.md)).
* A change cut off by a crash or a power cut is finished or put back the next time the app
  starts, and the app tells you which. This is tested automatically before every release.
* It will not change anything while the game is running, and it never deletes a save in your game folders.
* Your save data is copied byte for byte, never re-encoded.
* It uses the network only to check GitHub for a new version, and only if you allow it.
  Nothing about you or your saves is sent.

## Before you change a save

1. **Close the game.** The app refuses to write while it runs.
2. If Steam Cloud or GOG Galaxy asks at the next launch which copy to keep, **keep the local
   one** (the one on this PC).
3. The app never empties a slot, because Steam Cloud would bring a deleted save back. To
   empty one, follow the steps the app shows you (**Empty a slot**).

## Platforms

| Platform | Status |
|---|---|
| **Steam** (Windows) | Supported and tested; the main target. |
| **GOG** (Windows) | Supported. Same save format as Steam, found automatically, shown as its own platform (slots G1-G15). |
| **Xbox / Game Pass** (Windows) | Supported, read and write, including moves between Steam and Xbox. |
| **Steam Deck / Linux** (Proton) | Runs, and finds saves in every Steam library. Lightly tested. |
| **macOS** (Apple Silicon) | Should work, but untested. |

If you use it on GOG, Linux or a Mac, please
[tell us how it went](https://github.com/GoodGuysFree/nms-save-vault/issues).

## Screenshots

All data below is invented (a demo world, not anyone's saves).

[![Organizer: every save file on one line, its versions and branches, live slots and what is inside](docs/img/organizer.png)](docs/img/organizer.png)
*The Organizer: one line per save, its versions, the live slots, and what each save holds.*

[![Move to live: the replace preview](docs/img/move-to-live.png)](docs/img/move-to-live.png)
*Moving a save into a slot: what goes in, and what goes to the vault first.*

[![History of one save with a branch and what changed](docs/img/history.png)](docs/img/history.png)
*History: the versions of one save, and what changed between them.*

[![Live saves and backups](docs/img/live-and-backups.png)](docs/img/live-and-backups.png)
*The classic tab: your live saves and every backup in the vault.*

## More

* [User guide](docs/user-guide.md): the Organizer, backups, the vault, Xbox, Steam Cloud,
  settings.
* [Command line](docs/cli.md): `nmsvault-cli`, the same features without the window.
* [Installing](docs/install.md): shortcuts, uninstalling, why Windows does not warn, Linux
  and macOS, building it yourself.
* [What's new](CHANGELOG.md), [version history](docs/version-history.md) and
  [known issues](docs/known-issues.md).
* [For developers](docs/developers.md): running from source, the tests, the core library.
* Want to help? See [Contributing](CONTRIBUTING.md).
* Found a problem? [Open an issue](https://github.com/GoodGuysFree/nms-save-vault/issues).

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

### Bug reports and suggestions

- Rubberduck traveler
