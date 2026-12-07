from __future__ import annotations

import zipfile

import pytest

from tape.models import Take
from tape.storage import Storage
from tape.transfer import (
    TransferError,
    export_song,
    export_take,
    import_bundle,
)


def _add_take(storage, song, take_id, data, **fields):
    take = Take(id=take_id, file=f"{take_id}.wav", duration=10.0, **fields)
    storage.save_take(song.slug, take)
    storage.wav_path(song.slug, take_id).write_bytes(data)
    return storage.get_take(song.slug, take_id)


def _other_storage(tmp_path) -> Storage:
    store = Storage(tmp_path / "other")
    store.ensure()
    return store


def test_export_song_and_import_roundtrip(storage, song, tmp_path):
    _add_take(
        storage,
        song,
        "take-001",
        b"RIFF-one",
        label="riff",
        flags={"1": 0.0, "2": 10.0},
        regions={"1→2": "Intro"},
    )
    _add_take(storage, song, "take-002", b"RIFF-two")

    bundle = export_song(storage, song.slug, tmp_path / "obelisco")
    assert bundle.name == "obelisco.zip"
    assert bundle.exists()

    other = _other_storage(tmp_path)
    result = import_bundle(other, bundle)

    assert result.song.slug == song.slug
    assert result.added == ["take-001", "take-002"]
    assert result.skipped == []
    assert other.wav_path(song.slug, "take-001").read_bytes() == b"RIFF-one"
    imported = other.get_take(song.slug, "take-001")
    assert imported.label == "riff"
    assert imported.flags == {"1": 0.0, "2": 10.0}
    assert imported.regions == {"1→2": "Intro"}
    assert imported.file == "take-001.wav"


def test_export_take_contains_only_that_take(storage, song, tmp_path):
    _add_take(storage, song, "take-001", b"RIFF-one")
    _add_take(storage, song, "take-002", b"RIFF-two")

    bundle = export_take(storage, song.slug, "take-002", tmp_path / "solo")
    with zipfile.ZipFile(bundle) as archive:
        names = set(archive.namelist())

    assert "takes/take-002.wav" in names
    assert "takes/take-001.wav" not in names

    other = _other_storage(tmp_path)
    result = import_bundle(other, bundle)
    assert result.added == ["take-002"]
    assert other.take_ids(song.slug) == ["take-002"]


def test_import_merges_renumbers_and_is_idempotent(storage, song, tmp_path):
    _add_take(storage, song, "take-001", b"RIFF-mine")
    bundle = export_song(storage, song.slug, tmp_path / "mine")

    other = _other_storage(tmp_path)
    other_song = other.create_song(song.title)
    _add_take(other, other_song, "take-001", b"RIFF-theirs")

    result = import_bundle(other, bundle)
    assert result.added == ["take-002"]
    assert result.renumbered == {"take-001": "take-002"}
    assert other.wav_path(other_song.slug, "take-002").read_bytes() == b"RIFF-mine"
    assert other.wav_path(other_song.slug, "take-001").read_bytes() == b"RIFF-theirs"

    again = import_bundle(other, bundle)
    assert again.added == []
    assert again.skipped == ["take-002"]
    assert other.take_ids(other_song.slug) == ["take-001", "take-002"]


def test_import_remaps_loop_reference(storage, song, tmp_path):
    _add_take(storage, song, "take-001", b"RIFF-base")
    _add_take(
        storage,
        song,
        "take-002",
        b"RIFF-overdub",
        loop_of="take-001",
        offset_ms=500,
    )
    bundle = export_song(storage, song.slug, tmp_path / "loop")

    other = _other_storage(tmp_path)
    other_song = other.create_song(song.title)
    _add_take(other, other_song, "take-001", b"RIFF-local")

    result = import_bundle(other, bundle)
    assert result.added == ["take-002", "take-003"]
    imported = other.get_take(other_song.slug, "take-003")
    assert imported.loop_of == "take-002"


def test_import_rejects_non_zip(storage, tmp_path):
    source = tmp_path / "not-a-bundle.zip"
    source.write_bytes(b"hello")
    with pytest.raises(TransferError):
        import_bundle(storage, source)


def test_import_rejects_unexpected_members(storage, song, tmp_path):
    bundle = tmp_path / "evil.zip"
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("manifest.json", '{"format": "tape-bundle", "version": 1}')
        archive.writestr("song.json", '{"slug": "evil", "title": "Evil"}')
        archive.writestr("../../escape.txt", "boom")
    with pytest.raises(TransferError):
        import_bundle(storage, bundle)


def test_export_missing_audio_fails(storage, song, tmp_path):
    storage.save_take(
        song.slug, Take(id="take-001", file="take-001.wav", duration=1.0)
    )
    with pytest.raises(TransferError):
        export_song(storage, song.slug, tmp_path / "broken")
