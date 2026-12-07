from __future__ import annotations

from pathlib import Path

import pytest

from tape.bucket import BucketError, FolderBucket
from tape.config import Config
from tape.models import Take
from tape.storage import Storage
from tape.sync import SyncService


def _storage(path) -> Storage:
    store = Storage(path)
    store.ensure()
    return store


def _take(store: Storage, slug: str, take_id: str, data: bytes, **fields) -> Take:
    take = Take(id=take_id, file=f"{take_id}.wav", duration=10.0, **fields)
    store.save_take(slug, take)
    store.wav_path(slug, take_id).write_bytes(data)
    return store.get_take(slug, take_id)


def _config(root: Path) -> Config:
    return Config(
        bucket_backend="folder",
        bucket_name=str(root),
        bucket_prefix="tape/v1",
    )


def test_folder_bucket_roundtrip(tmp_path):
    bucket = FolderBucket(tmp_path / "bucket")
    source = tmp_path / "source.txt"
    source.write_text("hello")

    bucket.put("a/b/file.txt", source)
    objects = bucket.list("a")

    assert [item.key for item in objects] == ["a/b/file.txt"]
    destination = tmp_path / "copy.txt"
    bucket.get("a/b/file.txt", destination)
    assert destination.read_text() == "hello"

    with pytest.raises(BucketError):
        bucket.get("../escape.txt", tmp_path / "no.txt")


def test_share_take_and_badge_lifecycle(tmp_path, storage, song):
    take = _take(storage, song.slug, "take-001", b"RIFF-one")
    bucket_root = tmp_path / "bucket"
    sync = SyncService(
        storage,
        _config(bucket_root),
        state_path=tmp_path / "state.json",
        device_id="dev-a",
    )

    assert sync.status_for(song.slug, take) == "local"

    sync.share_take(song.slug, "take-001")
    assert sync.status_for(song.slug, storage.get_take(song.slug, "take-001")) == "uploaded"

    updated = storage.get_take(song.slug, "take-001")
    updated.label = "riff"
    storage.update_take(song.slug, updated)
    assert sync.status_for(song.slug, storage.get_take(song.slug, "take-001")) == "modified"

    sync.share_take(song.slug, "take-001")
    assert sync.status_for(song.slug, storage.get_take(song.slug, "take-001")) == "uploaded"

    files = sorted(p.relative_to(bucket_root).as_posix() for p in bucket_root.rglob("*") if p.is_file())
    assert files == [
        "tape/v1/devices/dev-a/index.json",
        "tape/v1/devices/dev-a/takes/obelisco/take-001.zip",
    ]


def test_refresh_diff_and_import_between_devices(tmp_path):
    first = _storage(tmp_path / "first")
    second = _storage(tmp_path / "second")
    song_a = first.create_song("Obelisco")
    _take(first, song_a.slug, "take-001", b"RIFF-one", label="riff")
    bucket_root = tmp_path / "bucket"

    sync_a = SyncService(
        first,
        _config(bucket_root),
        state_path=tmp_path / "state-a.json",
        device_id="dev-a",
    )
    sync_b = SyncService(
        second,
        _config(bucket_root),
        state_path=tmp_path / "state-b.json",
        device_id="dev-b",
    )

    sync_a.share_take(song_a.slug, "take-001")
    entries = sync_b.refresh()
    assert len(entries) == 1
    assert entries[0].take_id == "take-001"
    assert entries[0].status == "new"
    assert entries[0].device == "dev-a"

    report = sync_b.import_keys([entries[0].key])
    assert report.added == 1
    assert second.get_take(song_a.slug, "take-001") is not None
    assert sync_b.refresh() == []


def test_refresh_detects_reuploaded_take(tmp_path):
    first = _storage(tmp_path / "first")
    second = _storage(tmp_path / "second")
    song_a = first.create_song("Obelisco")
    _take(first, song_a.slug, "take-001", b"RIFF-one", label="riff")

    sync_a = SyncService(
        first,
        _config(tmp_path / "bucket"),
        state_path=tmp_path / "state-a.json",
        device_id="dev-a",
    )
    sync_b = SyncService(
        second,
        _config(tmp_path / "bucket"),
        state_path=tmp_path / "state-b.json",
        device_id="dev-b",
    )

    sync_a.share_take(song_a.slug, "take-001")
    entries = sync_b.refresh()
    sync_b.import_keys([entries[0].key])

    take = first.get_take(song_a.slug, "take-001")
    take.label = "riff v2"
    first.update_take(song_a.slug, take)
    sync_a.share_take(song_a.slug, "take-001")

    updated = sync_b.refresh()
    assert len(updated) == 1
    assert updated[0].status == "updated"


def test_refresh_without_bucket_raises(tmp_path, storage):
    sync = SyncService(
        storage,
        Config(bucket_backend=""),
        state_path=tmp_path / "state.json",
        device_id="dev-a",
    )
    with pytest.raises(Exception):
        sync.refresh()
