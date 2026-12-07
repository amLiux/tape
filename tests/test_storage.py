from __future__ import annotations

import pytest

from tape.models import Take


def test_create_song(storage):
    song = storage.create_song("Miedo y Hambre")
    assert song.slug == "miedo-y-hambre"
    assert song.title == "Miedo y Hambre"
    assert storage.song_json(song.slug).exists()
    assert storage.get_song(song.slug).title == "Miedo y Hambre"


def test_create_song_unique_slug(storage):
    first = storage.create_song("Obelisco")
    second = storage.create_song("Obelisco")
    assert first.slug == "obelisco"
    assert second.slug == "obelisco-2"


def test_next_id_never_renumbers(storage, song):
    for take_id in ("take-001", "take-003"):
        storage.save_take(song.slug, Take(id=take_id, file=f"{take_id}.wav"))
    assert storage.take_ids(song.slug) == ["take-001", "take-003"]
    assert storage.next_id(song.slug) == "take-004"


def test_take_is_immutable(storage, song, take):
    storage.save_take(song.slug, take)
    with pytest.raises(FileExistsError):
        storage.save_take(song.slug, take)


def test_label_does_not_rename_file(storage, song, take):
    storage.save_take(song.slug, take)
    wav = storage.wav_path(song.slug, take.id)
    wav.write_bytes(b"not really a wav")
    storage.update_take_label(song.slug, take.id, "riff doom")
    updated = storage.get_take(song.slug, take.id)
    assert updated.label == "riff doom"
    assert updated.file == "take-001.wav"
    assert wav.exists()


def test_list_takes_sorted(storage, song):
    for take_id in ("take-003", "take-001", "take-002"):
        storage.save_take(song.slug, Take(id=take_id, file=f"{take_id}.wav"))
    assert [take.id for take in storage.list_takes(song.slug)] == [
        "take-001",
        "take-002",
        "take-003",
    ]


def test_delete_take(storage, song, take):
    storage.save_take(song.slug, take)
    wav = storage.wav_path(song.slug, take.id)
    wav.write_bytes(b"x")
    storage.delete_take(song.slug, take.id)
    assert storage.get_take(song.slug, take.id) is None
    assert not wav.exists()


def test_delete_song(storage, song, take):
    storage.save_take(song.slug, take)
    folder = storage.song_dir(song.slug)
    storage.delete_song(song.slug)
    assert not folder.exists()
    assert storage.get_song(song.slug) is None


def test_clean_tmp(storage, song):
    orphan = storage.song_dir(song.slug) / "take-004.tmp.wav"
    orphan.write_bytes(b"partial")
    keep = storage.song_dir(song.slug) / "take-001.wav"
    keep.write_bytes(b"good")
    removed = storage.clean_tmp()
    assert removed == 1
    assert not orphan.exists()
    assert keep.exists()


def test_total_duration(storage, song):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav", duration=10.5))
    storage.save_take(song.slug, Take(id="take-002", file="take-002.wav", duration=4.5))
    assert storage.total_duration(song.slug) == 15.0


def test_all_takes(storage):
    song = storage.create_song("Obelisco")
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav"))
    pairs = storage.all_takes()
    assert len(pairs) == 1
    assert pairs[0][0].slug == song.slug
    assert pairs[0][1].id == "take-001"
