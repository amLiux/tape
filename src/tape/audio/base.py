"""Audio interfaces. Player and Recorder stay separate for future duplex/Jam."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass
class Device:
    index: int
    name: str
    max_input_channels: int = 2
    default_samplerate: float = 44100.0


@runtime_checkable
class Recorder(Protocol):
    @property
    def recording(self) -> bool: ...

    def start(
        self,
        path: Path,
        samplerate: int = 44100,
        channels: int = 2,
        bit_depth: int = 24,
    ) -> None: ...

    def stop(self) -> Path: ...

    def level_db(self) -> float: ...

    def elapsed(self) -> float: ...


@runtime_checkable
class Player(Protocol):
    @property
    def playing(self) -> bool: ...

    @property
    def duration(self) -> float: ...

    def load(self, path: Path) -> None: ...

    def play(self) -> None: ...

    def stop(self) -> None: ...

    def seek(self, seconds: float) -> None: ...

    def position(self) -> float: ...

    def set_loop(self, start: float, end: float) -> None: ...

    def clear_loop(self) -> None: ...


@runtime_checkable
class Click(Protocol):
    @property
    def running(self) -> bool: ...

    def start(
        self, bpm: float = 120.0, beats: int = 4, beat_unit: int = 4
    ) -> None: ...

    def stop(self) -> None: ...


@runtime_checkable
class Engine(Protocol):
    def list_devices(self) -> list[Device]: ...

    def find_device(self, query: str | None = None) -> Device | None: ...

    @property
    def recorder(self) -> Recorder: ...

    @property
    def player(self) -> Player: ...

    @property
    def click(self) -> Click: ...

    def close(self) -> None: ...
