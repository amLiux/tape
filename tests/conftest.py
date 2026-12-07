from __future__ import annotations

import pytest

from tape.audio import FakeEngine
from tape.config import Config
from tape.models import Take
from tape.storage import Storage


@pytest.fixture(autouse=True)
def _isolate_config(monkeypatch, tmp_path):
    """Never let a test read or write the user's real config.toml."""
    monkeypatch.setenv("TAPE_CONFIG", str(tmp_path / "config.toml"))


@pytest.fixture
def storage(tmp_path):
    store = Storage(tmp_path / "tape")
    store.ensure()
    return store


@pytest.fixture
def song(storage):
    return storage.create_song("Obelisco")


@pytest.fixture
def take():
    return Take(
        id="take-001",
        file="take-001.wav",
        created="2026-12-03T00:42:13-06:00",
        duration=42.3,
        samplerate=44100,
        channels=2,
        bit_depth=24,
        peak_db=-6.1,
        mean_db=-22.2,
        device="BlackBox",
    )


@pytest.fixture
def engine():
    return FakeEngine(fixed_duration=1.0)


@pytest.fixture
def config(tmp_path):
    return Config(device="", backend="fake", storage_dir=tmp_path / "tape")
