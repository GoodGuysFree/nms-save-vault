"""core.saveedit: a save rebuilt after a content edit - data compressed again, meta sizes
set as the game sets them, everything else in the meta kept."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

from nms_save_vault.core import formats, lz4_block, meta, msstore, savedir, savejson
from nms_save_vault.core import saveedit, savepatch, slotmap
from nms_save_vault.core.hashname import key as K

from .conftest import chunked, steam_save

UNITS = ("PlayerStateData", "Units")


def payload(units: int) -> bytes:
    return json.dumps({K("PlayerStateData"): {K("Units"): units, K("SaveName"): "Main"}},
                      separators=(",", ":")).encode() + b"\x00"


def steam_member(folder: Path, *, units: int = 5, base_version: int = 4233):
    steam_save(folder, 1, 0, "Main", 3600, 0x1234, 1_790_000_000, payload=payload(units),
               base_version=base_version)
    m = savedir.scan(folder).slots[1].a
    data = Path(m.data_path).read_bytes()
    plain = meta.decrypt(Path(m.meta_path).read_bytes(), m.ref.storage_ordinal)
    return m, data, plain


def test_a_steam_save_takes_an_edit_and_its_meta_gets_the_game_s_sizes(tmp_path):
    m, data, plain = steam_member(tmp_path / "st_1")
    out = saveedit.rebuild("steam", data, plain, [savepatch.Replace(UNITS, b"99999")])
    root = savejson.decode_save(out.data).root
    assert root[K("PlayerStateData")][K("Units")] == 99999
    assert (out.size_decompressed, out.size_disk) == (len(payload(99999)), len(out.data))
    u = lambda off: struct.unpack_from("<I", out.meta, off)[0]
    assert u(0x38) == u(0x54) == out.size_decompressed and u(0x3C) == len(out.data)
    changed = {i - i % 4 for i in range(len(plain)) if plain[i] != out.meta[i]}
    assert changed <= {0x38, 0x3C, 0x54}
    before, after = meta.parse(plain, 0), meta.parse(out.meta, 0)
    assert (after.slot_identifier, after.timestamp, after.save_name, after.total_play_time) == (
        before.slot_identifier, before.timestamp, before.save_name, before.total_play_time)


def test_a_rebuilt_steam_save_reads_back_as_a_valid_save_once_written(tmp_path):
    m, data, plain = steam_member(tmp_path / "st_1")
    out = saveedit.rebuild("steam", data, plain, [savepatch.Replace(UNITS, b"7")])
    folder = tmp_path / "rebuilt"
    folder.mkdir()
    ordinal = m.ref.storage_ordinal
    (folder / slotmap.data_filename(m.ref.file_no)).write_bytes(out.data)
    (folder / slotmap.meta_filename(m.ref.file_no)).write_bytes(meta.encrypt(out.meta, ordinal))
    again = savedir.scan(folder).slots[1].a
    assert again.valid and again.info.size_decompressed == out.size_decompressed
    assert again.info.size_disk == len(out.data)


def test_an_xbox_save_takes_an_edit_and_its_size_field_follows(tmp_path, make_wgs_account):
    text = payload(5).decode()
    folder = make_wgs_account(tmp_path, [("Slot1Auto", text, "Main", "", 60, 1_790_000_000)])
    m = msstore.scan(folder).slots[1].a
    data, stored = Path(m.data_path).read_bytes(), Path(m.meta_path).read_bytes()
    stored = bytearray(stored)
    struct.pack_into("<I", stored, msstore.MS_OFF_BASE_VERSION, 4233)
    out = saveedit.rebuild("xbox", data, bytes(stored), [savepatch.Replace(UNITS, b"123")])
    fields = msstore.parse_ms_meta(out.meta)
    assert fields["size_field"] == out.size_decompressed == len(payload(123))
    assert savejson.decode_save(out.data).root[K("PlayerStateData")][K("Units")] == 123
    assert {k: v for k, v in fields.items() if k != "size_field"} == {
        k: v for k, v in msstore.parse_ms_meta(bytes(stored)).items() if k != "size_field"}


def test_a_save_of_a_newer_or_older_game_is_edited(tmp_path):
    """The edit changes only its own spans; whether the version was tested is the plan's
    warning (owner 2026-12-04), not a refusal here."""
    for bv in (99_999, 4100):
        _m, data, plain = steam_member(tmp_path / f"st_{bv}", base_version=bv)
        out = saveedit.rebuild("steam", data, plain, [savepatch.Replace(UNITS, b"1")])
        assert savejson.decode_save(out.data).root[K("PlayerStateData")][K("Units")] == 1


def test_a_save_of_a_newer_meta_format_is_refused(tmp_path):
    import struct

    _m, data, plain = steam_member(tmp_path / "st_1")
    bumped = bytearray(plain)
    for off in (formats.OFF_META_FORMAT, formats.OFF_META_FORMAT_TAIL):
        struct.pack_into("<I", bumped, off, formats.META_FORMAT_4 + 1)
    with pytest.raises(saveedit.EditRefused, match="newer game version"):
        saveedit.rebuild("steam", data, bytes(bumped), [savepatch.Replace(UNITS, b"1")])


def test_a_meta_that_disagrees_with_its_data_is_refused(tmp_path):
    _m, data, plain = steam_member(tmp_path / "st_1")
    wrong = bytearray(plain)
    struct.pack_into("<I", wrong, formats.OFF_SIZE_DECOMPRESSED, 1)
    with pytest.raises(saveedit.EditRefused, match="does not match its own data"):
        saveedit.rebuild("steam", data, bytes(wrong), [savepatch.Replace(UNITS, b"1")])


@pytest.mark.parametrize("data, why", [
    (lz4_block.compress_block(payload(5)), "old save container"),
    (lz4_block.HGSAVEV2_HEADER + b"rest", "old save container"),
    (chunked(payload(5) + b"stale"), "exactly one NUL"),
    (chunked(payload(5)[:-1]), "exactly one NUL"),
])
def test_an_old_or_odd_container_is_refused(data, why):
    with pytest.raises(saveedit.EditRefused, match=why):
        saveedit.body_of(data)


def test_metas_this_core_does_not_rebuild_are_refused(tmp_path):
    _m, data, plain = steam_member(tmp_path / "st_1")
    edit = [savepatch.Replace(UNITS, b"1")]
    with pytest.raises(saveedit.EditRefused, match="432-byte"):
        saveedit.rebuild("steam", data, plain[:384], edit)
    with pytest.raises(saveedit.EditRefused, match="not decrypted"):
        saveedit.rebuild("steam", data, bytes(len(plain)), edit)
    with pytest.raises(saveedit.EditRefused, match="360-byte"):
        saveedit.rebuild("xbox", data, b"\x00" * 296, edit)
    with pytest.raises(saveedit.EditRefused, match="platform"):
        saveedit.rebuild("ps5", data, plain, edit)


def test_an_edit_that_cannot_be_made_stops_the_rebuild(tmp_path):
    _m, data, plain = steam_member(tmp_path / "st_1")
    with pytest.raises(savepatch.PatchRefused):
        saveedit.rebuild("steam", data, plain, [savepatch.Replace(("Nope",), b"1")])



def test_rebuild_names_an_old_container_as_old(tmp_path):
    _m, _data, plain = steam_member(tmp_path / "st_1")
    with pytest.raises(saveedit.EditRefused, match="old save container"):
        saveedit.rebuild("steam", lz4_block.compress_block(payload(5)), plain,
                         [savepatch.Replace(UNITS, b"1")])


NAME_AT = ("CommonStateData", "SaveName")


def named_member(folder: Path):
    body = json.dumps({K("CommonStateData"): {K("SaveName"): "Main"},
                       K("PlayerStateData"): {K("Units"): 5}}, separators=(",", ":"))
    steam_save(folder, 1, 0, "Main", 3600, 0x1234, 1_790_000_000,
               payload=body.encode() + b"\x00", base_version=4233)
    m = savedir.scan(folder).slots[1].a
    return Path(m.data_path).read_bytes(), meta.decrypt(Path(m.meta_path).read_bytes(),
                                                         m.ref.storage_ordinal)


@pytest.mark.parametrize("edit", [
    savepatch.Replace(NAME_AT, savepatch.dumps("Ålesund Base")),
    savepatch.Replace(NAME_AT[:1], json.dumps({K("SaveName"): "Ålesund Base"}).encode()),
])
def test_a_new_save_name_goes_into_the_meta_as_the_game_keeps_it(tmp_path, edit):
    data, plain = named_member(tmp_path / "st_1")
    out = saveedit.rebuild("steam", data, plain, [edit])
    assert savejson.decode_save(out.data).root[K("CommonStateData")][K("SaveName")] == \
        "Ålesund Base"
    before, after = meta.parse(plain, 0), meta.parse(out.meta, 0)
    assert after.save_name == "Ålesund Base"
    name_words = set(range(formats.OFF_SAVE_NAME, formats.OFF_SAVE_NAME + 0x80, 4))
    changed = {i - i % 4 for i in range(len(plain)) if plain[i] != out.meta[i]}
    assert changed <= {0x38, 0x3C, 0x54} | name_words
    assert out.meta[formats.OFF_SAVE_NAME + len("Ålesund Base".encode()):
                    formats.OFF_SAVE_NAME + 0x80] == bytes(0x80 - len("Ålesund Base".encode()))
    assert (after.slot_identifier, after.timestamp, after.total_play_time, after.save_summary) == (
        before.slot_identifier, before.timestamp, before.total_play_time, before.save_summary)


def test_an_edit_elsewhere_leaves_the_meta_name_alone(tmp_path):
    data, plain = named_member(tmp_path / "st_1")
    odd = bytearray(plain)                          # a meta name the save does not hold
    odd[formats.OFF_SAVE_NAME:formats.OFF_SAVE_NAME + 4] = b"Odd\x00"
    out = saveedit.rebuild("steam", data, bytes(odd), [savepatch.Replace(UNITS, b"6")])
    assert meta.parse(out.meta, 0).save_name == "Odd"


@pytest.mark.parametrize("length, fits", [(127, True), (128, False)])
def test_a_save_name_must_fit_the_meta(tmp_path, length, fits):
    data, plain = named_member(tmp_path / "st_1")
    edit = [savepatch.Replace(NAME_AT, savepatch.dumps("é" * (length // 2) + "x" * (length % 2)))]
    if fits:
        assert len(meta.parse(saveedit.rebuild("steam", data, plain, edit).meta,
                              0).save_name.encode()) == length
    else:
        with pytest.raises(saveedit.EditRefused, match="under 128 bytes"):
            saveedit.rebuild("steam", data, plain, edit)


def test_an_xbox_save_s_new_name_goes_into_its_meta(tmp_path, make_wgs_account):
    text = json.dumps({K("CommonStateData"): {K("SaveName"): "Main"}},
                      separators=(",", ":")) + "\x00"
    folder = make_wgs_account(tmp_path, [("Slot1Auto", text, "Main", "", 60, 1_790_000_000)])
    m = msstore.scan(folder).slots[1].a
    data, stored = Path(m.data_path).read_bytes(), bytearray(Path(m.meta_path).read_bytes())
    struct.pack_into("<I", stored, msstore.MS_OFF_BASE_VERSION, 4233)
    out = saveedit.rebuild("xbox", data, bytes(stored),
                           [savepatch.Replace(NAME_AT, savepatch.dumps("Renamed"))])
    before, after = msstore.parse_ms_meta(bytes(stored)), msstore.parse_ms_meta(out.meta)
    assert after["name"] == "Renamed" and after["size_field"] == out.size_decompressed
    assert {k: v for k, v in after.items() if k not in ("name", "size_field")} == {
        k: v for k, v in before.items() if k not in ("name", "size_field")}


def test_a_raw_nul_never_reaches_a_rebuilt_save(tmp_path):
    _m, data, plain = steam_member(tmp_path / "st_1")
    with pytest.raises(savepatch.PatchRefused, match="NUL"):
        saveedit.rebuild("steam", data, plain,
                         [savepatch.Replace(("PlayerStateData", "SaveName"), b'"Ma\x00in"')])


@pytest.mark.slow
def test_a_real_steam_save_is_rebuilt_with_one_edit(live_save_dir):
    """Read-only: a real save's Units raised by one; sizes and every other meta field right."""
    view = savedir.scan(live_save_dir)
    m = next(s.newest for s in view.occupied_slots if s.newest is not None and s.newest.valid)
    data = Path(m.data_path).read_bytes()
    plain = meta.decrypt(Path(m.meta_path).read_bytes(), m.ref.storage_ordinal)
    root = savejson.decode_save(data).root
    where = ("BaseContext",) + UNITS if K("BaseContext") in root else UNITS
    body = saveedit.body_of(data)
    old = int(savepatch.value_bytes(body, where))
    out = saveedit.rebuild("steam", data, plain, [savepatch.Replace(where, str(old + 1).encode())])
    assert lz4_block.decompress(out.data) == savepatch.apply(
        body, [savepatch.Replace(where, str(old + 1).encode())]) + b"\x00"
    assert meta.parse(out.meta, 0).size_decompressed == out.size_decompressed


@pytest.mark.slow
def test_a_real_steam_save_renamed_shows_the_new_name_in_its_meta(live_save_dir):
    """Read-only: a real save renamed in memory; the meta's name follows the save's."""
    view = savedir.scan(live_save_dir)
    m = next(s.newest for s in view.occupied_slots if s.newest is not None and s.newest.valid)
    data = Path(m.data_path).read_bytes()
    plain = meta.decrypt(Path(m.meta_path).read_bytes(), m.ref.storage_ordinal)
    out = saveedit.rebuild("steam", data, plain,
                           [savepatch.Replace(NAME_AT, savepatch.dumps("Renamed Save"))])
    assert savejson.decode_save(out.data).root[K("CommonStateData")][K("SaveName")] == \
        "Renamed Save"
    assert meta.parse(out.meta, 0).save_name == "Renamed Save"


def test_a_rebuild_decodes_the_new_container_once(tmp_path, monkeypatch):
    """Responsiveness (2026-11-23): lz4_block.compress decodes its container back and checks
    it gives the edited JSON; rebuild decoded the same bytes a second time right after. Now
    once: the old save's decode and compress's own check, no third."""
    _m, data, plain = steam_member(tmp_path / "st_1")
    calls = []
    real = lz4_block.decompress
    monkeypatch.setattr(lz4_block, "decompress", lambda d, *a, **k: calls.append(len(d)) or
                        real(d, *a, **k))
    out = saveedit.rebuild("steam", data, plain, [savepatch.Replace(UNITS, b"77")])
    assert len(calls) == 2
    assert savejson.decode_save(out.data).root[K("PlayerStateData")][K("Units")] == 77


def test_an_edit_that_puts_a_nul_in_the_json_is_still_refused(tmp_path, monkeypatch):
    _m, data, plain = steam_member(tmp_path / "st_1")
    real = savepatch.apply_steps
    monkeypatch.setattr(saveedit.savepatch, "apply_steps",
                        lambda body, steps: real(body, steps).replace(b"Main", b"Ma\x00n"))
    with pytest.raises(saveedit.EditRefused):
        saveedit.rebuild("steam", data, plain, [savepatch.Replace(UNITS, b"78")])


# --- the summary follows the played context's (GGF 2026-11-30, NMS Savecraft's request) ------
# The load screen reads the meta's summary; the game writes the same text into the SaveSummary
# of the context it plays (ActiveContext "Season": the expedition, else the main game).

BASE_SUMMARY = ("BaseContext", "PlayerStateData", "SaveSummary")
EXP_SUMMARY = ("ExpeditionContext", "PlayerStateData", "SaveSummary")
OLD_SUMMARY = "Within Old Place"


def context_member(folder: Path, active: str = "Main"):
    body = json.dumps({
        K("ActiveContext"): active,
        K("CommonStateData"): {K("SaveName"): "Main"},
        K("BaseContext"): {K("GameMode"): 1, K("PlayerStateData"): {
            K("SaveSummary"): OLD_SUMMARY, K("Units"): 5}},
        K("ExpeditionContext"): {K("GameMode"): 6, K("PlayerStateData"): {
            K("SaveSummary"): "On Expedition Planet", K("Units"): 1}},
    }, separators=(",", ":"))
    steam_save(folder, 1, 0, "Main", 3600, 0x1234, 1_790_000_000,
               payload=body.encode() + b"\x00", base_version=4233)
    m = savedir.scan(folder).slots[1].a
    plain = bytearray(meta.decrypt(Path(m.meta_path).read_bytes(), m.ref.storage_ordinal))
    text = OLD_SUMMARY.encode()
    plain[formats.OFF_SAVE_SUMMARY:formats.OFF_SAVE_SUMMARY + len(text)] = text
    return Path(m.data_path).read_bytes(), bytes(plain)


def test_a_new_summary_of_the_main_game_goes_into_the_meta(tmp_path):
    data, plain = context_member(tmp_path / "st_1")
    out = saveedit.rebuild("steam", data, plain,
                           [savepatch.Replace(BASE_SUMMARY, savepatch.dumps("Within Ålesund"))])
    before, after = meta.parse(plain, 0), meta.parse(out.meta, 0)
    assert after.save_summary == "Within Ålesund"
    summary_words = set(range(formats.OFF_SAVE_SUMMARY, formats.OFF_SAVE_SUMMARY + 0x80, 4))
    changed = {i - i % 4 for i in range(len(plain)) if plain[i] != out.meta[i]}
    assert changed <= {0x38, 0x3C, 0x54} | summary_words
    assert (after.save_name, after.slot_identifier, after.timestamp, after.total_play_time) == (
        before.save_name, before.slot_identifier, before.timestamp, before.total_play_time)


def test_in_an_expedition_the_expedition_s_summary_is_the_meta_s(tmp_path):
    data, plain = context_member(tmp_path / "st_1", active="Season")
    out = saveedit.rebuild("steam", data, plain,
                           [savepatch.Replace(EXP_SUMMARY, savepatch.dumps("Aboard the Ship"))])
    assert meta.parse(out.meta, 0).save_summary == "Aboard the Ship"
    out = saveedit.rebuild("steam", data, plain,      # the main game is not the one played
                           [savepatch.Replace(BASE_SUMMARY, savepatch.dumps("Within Elsewhere"))])
    assert meta.parse(out.meta, 0).save_summary == OLD_SUMMARY


def test_the_summary_of_the_context_not_played_leaves_the_meta_alone(tmp_path):
    data, plain = context_member(tmp_path / "st_1")
    out = saveedit.rebuild("steam", data, plain,
                           [savepatch.Replace(EXP_SUMMARY, savepatch.dumps("Aboard the Ship"))])
    assert meta.parse(out.meta, 0).save_summary == OLD_SUMMARY


def test_a_summary_replaced_with_its_whole_context_goes_into_the_meta(tmp_path):
    data, plain = context_member(tmp_path / "st_1")
    psd = json.dumps({K("SaveSummary"): "Within New Place", K("Units"): 5}).encode()
    out = saveedit.rebuild("steam", data, plain,
                           [savepatch.Replace(BASE_SUMMARY[:2], psd)])
    assert meta.parse(out.meta, 0).save_summary == "Within New Place"


def test_an_edit_elsewhere_leaves_the_meta_summary_alone(tmp_path):
    data, plain = context_member(tmp_path / "st_1")
    odd = bytearray(plain)                          # a meta summary the save does not hold
    odd[formats.OFF_SAVE_SUMMARY:formats.OFF_SAVE_SUMMARY + 0x80] = b"Odd".ljust(0x80, b"\x00")
    out = saveedit.rebuild("steam", data, bytes(odd),
                           [savepatch.Replace(("BaseContext", "PlayerStateData", "Units"), b"6")])
    assert meta.parse(out.meta, 0).save_summary == "Odd"


@pytest.mark.parametrize("length, fits", [(127, True), (128, False)])
def test_a_summary_must_fit_the_meta(tmp_path, length, fits):
    data, plain = context_member(tmp_path / "st_1")
    text = "é" * (length // 2) + "x" * (length % 2)
    edit = [savepatch.Replace(BASE_SUMMARY, savepatch.dumps(text))]
    if fits:
        out = saveedit.rebuild("steam", data, plain, edit)
        assert meta.parse(out.meta, 0).save_summary == text
        assert out.meta[formats.OFF_SAVE_SUMMARY + length:
                        formats.OFF_SAVE_SUMMARY + 0x80] == bytes(0x80 - length)
    else:
        with pytest.raises(saveedit.EditRefused, match="under 128 bytes"):
            saveedit.rebuild("steam", data, plain, edit)


def test_an_xbox_save_s_new_summary_goes_into_its_meta(tmp_path, make_wgs_account):
    text = json.dumps({K("ActiveContext"): "Main",
                       K("BaseContext"): {K("PlayerStateData"): {K("SaveSummary"): OLD_SUMMARY}}},
                      separators=(",", ":")) + "\x00"
    folder = make_wgs_account(tmp_path, [("Slot1Auto", text, "Main", "", 60, 1_790_000_000)])
    m = msstore.scan(folder).slots[1].a
    data, stored = Path(m.data_path).read_bytes(), bytearray(Path(m.meta_path).read_bytes())
    struct.pack_into("<I", stored, msstore.MS_OFF_BASE_VERSION, 4233)
    out = saveedit.rebuild("xbox", data, bytes(stored),
                           [savepatch.Replace(BASE_SUMMARY, savepatch.dumps("Within Ålesund"))])
    before, after = msstore.parse_ms_meta(bytes(stored)), msstore.parse_ms_meta(out.meta)
    assert after["summary"] == "Within Ålesund" and after["size_field"] == out.size_decompressed
    assert {k: v for k, v in after.items() if k not in ("summary", "size_field")} == {
        k: v for k, v in before.items() if k not in ("summary", "size_field")}


@pytest.mark.slow
def test_a_real_steam_save_s_new_summary_shows_in_its_meta(live_save_dir):
    """Read-only: a real save's played summary changed in memory; the meta's follows."""
    view = savedir.scan(live_save_dir)
    m = next(s.newest for s in view.occupied_slots if s.newest is not None and s.newest.valid)
    data = Path(m.data_path).read_bytes()
    plain = meta.decrypt(Path(m.meta_path).read_bytes(), m.ref.storage_ordinal)
    root = savejson.decode_save(data).root
    where = EXP_SUMMARY if root.get(K("ActiveContext")) == "Season" else BASE_SUMMARY
    out = saveedit.rebuild("steam", data, plain,
                           [savepatch.Replace(where, savepatch.dumps("Within Test Place"))])
    after = meta.parse(out.meta, 0)
    assert after.save_summary == "Within Test Place"
    assert after.save_name == meta.parse(plain, 0).save_name
