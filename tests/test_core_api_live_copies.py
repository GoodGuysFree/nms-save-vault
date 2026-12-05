"""The user's own copies, for an app sharing the vault (NMS Savecraft's beta, GGF 2026-12-05):
``api.back_up_live`` makes a full backup of each live save folder into the vault, as NMS Save
Vault's File > Back up all live folders now does; ``api.zip_live_folders`` makes one zip of them
outside the vault. Both only read the live folders."""
from __future__ import annotations

import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from nms_save_vault.core import api, appinfo, livezip
from nms_save_vault.core.hashname import key

from .store_helpers import STEAM_ACCOUNT, fingerprint, new_vault, steam_live


@pytest.fixture
def as_savecraft():
    previous = appinfo.set_app("nms-savecraft", "0.1.0")
    yield
    appinfo.set_app(previous.name, previous.version)


# --- back_up_live -----------------------------------------------------------------------------------


def test_each_live_folder_is_backed_up_in_full_and_only_read(tmp_path, as_savecraft):
    root = new_vault(tmp_path)
    live = steam_live(tmp_path / "live")
    empty = tmp_path / "live2" / "st_76561198000000002"
    empty.mkdir(parents=True)
    before = fingerprint(live)
    done = api.back_up_live(root, [live, empty, live], label="before Savecraft")
    assert [(d.folder, bool(d.entry_id), d.skipped, d.error) for d in done] == [
        (live, True, "", ""), (empty, False, "it holds no saves", "")]   # twice: once
    assert fingerprint(live) == before
    entry = next(e for e in api.open_vault(root, live_roots=()).entries()
                 if e.id == done[0].entry_id)
    assert entry.kind == "full" and entry.label == "before Savecraft"
    assert api.app_of(entry.app_version) == "nms-savecraft"


def test_a_folder_that_fails_is_reported_and_the_others_still_go(tmp_path, as_savecraft):
    root = new_vault(tmp_path)
    live = steam_live(tmp_path / "live")
    gone = tmp_path / "gone" / "st_76561198000000003"
    done = api.back_up_live(root, [gone, live])
    assert done[0].entry_id is None and (done[0].error or done[0].skipped)
    assert done[1].entry_id is not None


def test_no_backup_without_a_vault_or_an_app_name(tmp_path, as_savecraft):
    live = steam_live(tmp_path / "live")
    with pytest.raises(api.StoreUnavailable):
        api.back_up_live(tmp_path / "no-vault-here", [live])
    previous = appinfo.set_app("nms-save-vault", "0.0.1")
    try:
        with pytest.raises(ValueError, match="set_app"):
            api.back_up_live(new_vault(tmp_path), [live])
    finally:
        appinfo.set_app(previous.name, previous.version)


# --- zip_live_folders ---------------------------------------------------------------------------------


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_every_file_of_each_folder_is_in_the_zip_under_a_readable_folder(tmp_path,
                                                                          make_wgs_account):
    root = new_vault(tmp_path)
    steam = steam_live(tmp_path / "live")
    payload = json.dumps({key("PlayerStateData"): {key("Units"): 7}})
    xbox = make_wgs_account(tmp_path, [("Slot1Auto", payload, "Main", "", 60, 1_790_000_000)])
    before = {f: fingerprint(f) for f in (steam, xbox)}
    seen = []
    made = api.zip_live_folders([steam, xbox, steam], tmp_path / "out" / "mine.zip",
                                vault_root=root, progress=lambda d, t: seen.append((d, t)))
    assert made.folders == (f"Steam - {STEAM_ACCOUNT}", f"Xbox - {xbox.name}")
    files = {**{f"{made.folders[0]}/{k}": v for k, v in fingerprint(steam).items()},
             **{f"{made.folders[1]}/{k}": v for k, v in fingerprint(xbox).items()}}
    with zipfile.ZipFile(made.path) as z:
        assert sorted(z.namelist()) == sorted(files)
        for name, (size, _mtime, sha) in files.items():
            data = z.read(name)
            assert (len(data), _sha(data)) == (size, sha)
    assert any(n.endswith("/containers.index") for n in files)
    assert (made.files, made.bytes) == (len(files), sum(s for s, _m, _h in files.values()))
    assert seen[-1] == (len(files), len(files))
    assert {f: fingerprint(f) for f in (steam, xbox)} == before        # only read
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == ["mine.zip"]


def test_a_zip_never_goes_into_the_vault_or_a_save_folder_or_over_a_file(tmp_path):
    root = new_vault(tmp_path)
    steam = steam_live(tmp_path / "live")
    for where in (root / "copy.zip", steam / "copy.zip", steam / "cache" / "copy.zip"):
        with pytest.raises(api.LiveZipError) as err:
            api.zip_live_folders([steam], where, vault_root=root)
        assert err.value.refused and not where.exists()
    existing = tmp_path / "mine.zip"
    existing.write_bytes(b"keep me")
    with pytest.raises(api.LiveZipError) as err:
        api.zip_live_folders([steam], existing, vault_root=root)
    assert err.value.refused and existing.read_bytes() == b"keep me"
    made = api.zip_live_folders([steam], existing, vault_root=root, replace=True)
    assert zipfile.is_zipfile(made.path)


def test_a_failed_zip_leaves_nothing_behind(tmp_path, monkeypatch):
    root = new_vault(tmp_path)
    steam = steam_live(tmp_path / "live")
    real = zipfile.ZipFile.writestr
    count = {"n": 0}

    def failing(self, *a, **k):
        count["n"] += 1
        if count["n"] == 3:
            raise OSError(28, "No space left on device")
        return real(self, *a, **k)
    monkeypatch.setattr(zipfile.ZipFile, "writestr", failing)
    out = tmp_path / "out"
    with pytest.raises(api.LiveZipError) as err:
        api.zip_live_folders([steam], out / "mine.zip", vault_root=root)
    assert not err.value.refused and "No space left" in str(err.value)
    assert list(out.iterdir()) == []                          # no half zip, no temporary file


def test_the_folder_names_in_the_zip_say_the_platform_and_stay_apart(tmp_path):
    a = tmp_path / "one" / "DefaultUser"
    b = tmp_path / "two" / "DefaultUser"
    for f in (a, b):
        f.mkdir(parents=True)
    assert livezip._top_names([a, b]) == ["GOG - DefaultUser", "GOG - DefaultUser (2)"]
    assert isinstance(Path(), Path)
