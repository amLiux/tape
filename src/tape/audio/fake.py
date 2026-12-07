"""Deterministic fake audio backend for tests and UI demos."""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from .base import Device


class FakeRecorder:
    def __init__(self, fixed_duration: float | None = None):
        self.fixed_duration = fixed_duration
        self.path: Path | None = None
        self._recording = False
        self._start = 0.0
        self._last_elapsed = 0.0
        self._samplerate = 44100
        self._channels = 2
        self._bit_depth = 24

    @property
    def recording(self) -> bool:
        return self._recording

    def start(
        self,
        path: Path,
        samplerate: int = 44100,
        channels: int = 2,
        bit_depth: int = 24,
    ) -> None:
        self.path = Path(path)
        self._samplerate = samplerate
        self._channels = channels
        self._bit_depth = bit_depth
        self._start = time.monotonic()
        self._recording = True

    def elapsed(self) -> float:
        if self._recording:
            return time.monotonic() - self._start
        return self._last_elapsed

    def level_db(self) -> float:
        return -6.0

    def stop(self) -> Path:
        if not self._recording or self.path is None:
            raise RuntimeError("not recording")
        duration = self.fixed_duration
        if duration is None:
            duration = max(self.elapsed(), 0.25)
        frames = max(1, int(self._samplerate * duration))
        timeline = np.arange(frames, dtype=np.float64) / self._samplerate
        signal = 0.5 * np.sin(2 * math.pi * 440.0 * timeline)
        data = np.column_stack([signal] * self._channels)
        subtype = "PCM_24" if self._bit_depth == 24 else "PCM_16"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(self.path), data, self._samplerate, subtype=subtype)
        self._recording = False
        self._last_elapsed = duration
        return self.path


class FakePlayer:
    def __init__(self):
        self._duration = 0.0
        self._position = 0.0
        self._playing = False
        self._last_tick = 0.0
        self._loop: tuple[float, float] | None = None

    @property
    def duration(self) -> float:
        return self._duration

    @property
    def playing(self) -> bool:
        self._sync()
        return self._playing

    def load(self, path: Path) -> None:
        info = sf.info(str(path))
        self._duration = info.frames / info.samplerate if info.samplerate else 0.0
        self._position = 0.0
        self._playing = False
        self._loop = None

    def play(self) -> None:
        if self._duration <= 0:
            return
        if self._loop is not None:
            if not self._loop[0] <= self._position < self._loop[1]:
                self._position = self._loop[0]
        elif self._position >= self._duration:
            self._position = 0.0
        self._last_tick = time.monotonic()
        self._playing = True

    def stop(self) -> None:
        self._sync()
        self._playing = False

    def seek(self, seconds: float) -> None:
        self._sync()
        self._position = max(0.0, min(self._duration, float(seconds)))

    def position(self) -> float:
        self._sync()
        return self._position

    def set_loop(self, start: float, end: float) -> None:
        self._sync()
        first = max(0.0, float(start))
        last = min(self._duration, float(end))
        if last - first > 0:
            self._loop = (first, last)

    def clear_loop(self) -> None:
        self._loop = None

    def _sync(self) -> None:
        if not self._playing:
            return
        now = time.monotonic()
        self._position += now - self._last_tick
        self._last_tick = now
        if self._loop is not None:
            start, end = self._loop
            if self._position >= end:
                span = end - start
                self._position = start + (self._position - start) % span
        elif self._position >= self._duration:
            self._position = self._duration
            self._playing = False


class FakeClick:
    def __init__(self):
        self.running = False
        self.bpm = 120.0
        self.beats = 4
        self.beat_unit = 4
        self.starts = 0

    def start(
        self, bpm: float = 120.0, beats: int = 4, beat_unit: int = 4
    ) -> None:
        self.bpm = float(bpm)
        self.beats = int(beats)
        self.beat_unit = int(beat_unit)
        self.running = True
        self.starts += 1

    def stop(self) -> None:
        self.running = False


class FakeEngine:
    def __init__(
        self,
        fixed_duration: float | None = None,
        devices: list[Device] | None = None,
    ):
        self._recorder = FakeRecorder(fixed_duration)
        self._player = FakePlayer()
        self._click = FakeClick()
        self._devices = devices or [Device(0, "Fake Input", 2, 44100.0)]
        self._query = ""
        self.fallback_reason = ""

    def list_devices(self) -> list[Device]:
        return list(self._devices)

    def set_device(self, query: str) -> Device | None:
        self._query = query
        return self.find_device(query)

    def refresh(self) -> None:
        return None

    def rescan(self):
        return self.find_device(self._query)

    def find_device(self, query: str | None = None) -> Device | None:
        if not query:
            return self._devices[0] if self._devices else None
        needle = query.lower()
        for device in self._devices:
            if needle in device.name.lower():
                return device
        return None

    @property
    def recorder(self) -> FakeRecorder:
        return self._recorder

    @property
    def player(self) -> FakePlayer:
        return self._player

    @property
    def click(self) -> FakeClick:
        return self._click

    def close(self) -> None:
        if self._recorder.recording:
            self._recorder.stop()
        self._player.stop()
        self._click.stop()
