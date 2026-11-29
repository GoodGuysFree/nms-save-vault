# Contributing

Thanks for wanting to help with NMS Save Vault. Bug reports, ideas and code are all welcome.

## Report a problem or suggest something

[Open an issue](https://github.com/GoodGuysFree/nms-save-vault/issues). Say what you did, what
you expected, and what happened instead. The app's log and the output of
`nmsvault-cli selftest` help a lot.

## Work on the code

1. Set up a checkout as [docs/developers.md](docs/developers.md) describes, and run the tests.
2. Read [`.agent/rules/consolidated.md`](.agent/rules/consolidated.md). These are the rules
   every change follows, whether a person or an AI agent writes it: write a test that fails
   first, keep the user's saves safe above everything, and commit one finished piece at a
   time.
3. [DESIGN.md](DESIGN.md) holds the save format and the architecture. The design documents
   under [docs/organizer/](docs/organizer/) explain the Organizer's parts.

Before you run the tests:

- **Protect your own backups.** Name any folders that hold copies of your saves in the
  environment variable `NMSVAULT_TEST_PROTECTED` (separated as in PATH: `;` on Windows). The
  test suite then refuses to write there, as it refuses to write into your real save folders.
- **NMS Savecraft shares this code.** It is a save editor that bundles this app's core and
  shares the vault's settings on the same machine. If you work on both, never run their test
  suites at the same time.

## Game data

Some of the app depends on data taken from the game's own files, not from saves:

- the game-version checks in `core/gameversion.py`, which must know each new game release
  (the Steam build, the Xbox version, and whether both are the same release);
- the name tables under `src/nms_save_vault/core/index/lookups/` (galaxies, expeditions,
  missions, base parts), which `tools/gen_lookups.py` regenerates.

That data comes from unpacking the game's files after each game update. The setup that does
the unpacking is not part of this repository. If you need it, contact GoodGuysFree, who can
explain how to set up the same thing:

1. [Discord](https://discord.gg/goodguysfree) (checked most often)
2. [X](https://x.com/GoodGuysFree)
3. Email: ggfsfvids@gmail.com

X and email are checked less often than Discord.

## License

NMS Save Vault is licensed under the GNU General Public License v3.0 (see [LICENSE](LICENSE)).
By contributing, you agree that your contribution is licensed the same way.
