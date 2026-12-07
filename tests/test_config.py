from __future__ import annotations

from pathlib import Path

from tape.config import Config, load_config, save_config


def _clear_env(monkeypatch):
    for key in ("TAPE_DIR", "TAPE_DEVICE", "TAPE_AUDIO", "TAPE_CONFIG"):
        monkeypatch.delenv(key, raising=False)


def test_defaults(monkeypatch, tmp_path):
    _clear_env(monkeypatch)
    monkeypatch.setenv("TAPE_CONFIG", str(tmp_path / "missing.toml"))
    cfg = load_config()
    assert cfg.device == ""
    assert cfg.backend == "real"
    assert cfg.samplerate == 44100
    assert cfg.channels == 2
    assert cfg.bit_depth == 24
    assert cfg.max_seconds == 0
    assert cfg.theme == "textual-dark"
    assert cfg.metronome is False
    assert cfg.bpm == 120.0
    assert cfg.beats == 4
    assert cfg.count_in == 1
    assert cfg.storage_dir == Path("~/Music/tape").expanduser()


def test_roundtrip(tmp_path):
    cfg = Config(
        device="BlackBox",
        backend="fake",
        samplerate=48000,
        channels=1,
        bit_depth=16,
        storage_dir=tmp_path / "music",
        max_seconds=12,
        theme="nord",
        metronome=True,
        bpm=96.5,
        beats=3,
        beat_unit=8,
        count_in=2,
    )
    path = save_config(cfg, tmp_path / "config.toml")
    loaded = load_config(path)
    assert loaded.device == "BlackBox"
    assert loaded.backend == "fake"
    assert loaded.samplerate == 48000
    assert loaded.channels == 1
    assert loaded.bit_depth == 16
    assert loaded.storage_dir == (tmp_path / "music").expanduser()
    assert loaded.max_seconds == 12
    assert loaded.theme == "nord"
    assert loaded.metronome is True
    assert loaded.bpm == 96.5
    assert loaded.beats == 3
    assert loaded.beat_unit == 8
    assert loaded.count_in == 2


def test_env_overrides(monkeypatch, tmp_path):
    cfg = Config(device="BlackBox", backend="real", storage_dir=tmp_path / "a")
    path = save_config(cfg, tmp_path / "config.toml")
    monkeypatch.setenv("TAPE_DIR", str(tmp_path / "b"))
    monkeypatch.setenv("TAPE_DEVICE", "Yeti X")
    monkeypatch.setenv("TAPE_AUDIO", "fake")
    loaded = load_config(path)
    assert loaded.storage_dir == (tmp_path / "b").expanduser()
    assert loaded.device == "Yeti X"
    assert loaded.backend == "fake"


def test_config_file_is_atomic(tmp_path):
    cfg = Config(storage_dir=tmp_path / "music")
    path = save_config(cfg, tmp_path / "config.toml")
    assert path.exists()
    assert not (tmp_path / "config.toml.tmp").exists()


def test_bucket_config_roundtrip_and_env(monkeypatch, tmp_path):
    cfg = Config(
        storage_dir=tmp_path / "music",
        bucket_backend="folder",
        bucket_name=str(tmp_path / "bucket"),
        bucket_prefix="tape/v1",
    )
    path = save_config(cfg, tmp_path / "config.toml")
    loaded = load_config(path)
    assert loaded.bucket_backend == "folder"
    assert loaded.bucket_name == str(tmp_path / "bucket")
    assert loaded.bucket_prefix == "tape/v1"

    monkeypatch.setenv("TAPE_BUCKET_BACKEND", "compatible")
    monkeypatch.setenv("TAPE_BUCKET_NAME", "remote")
    monkeypatch.setenv("TAPE_BUCKET_PREFIX", "other")
    loaded = load_config(path)
    assert loaded.bucket_backend == "compatible"
    assert loaded.bucket_name == "remote"
    assert loaded.bucket_prefix == "other"
