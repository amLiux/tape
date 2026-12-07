"""Real audio backend using sounddevice + soundfile."""

from __future__ import annotations

import math
import re
import threading
import time
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

from .base import Device

HW_SUFFIX = re.compile(r"\s*\(hw:\d+,\d+\)\s*$")


def _without_hw(name: str) -> str:
    return HW_SUFFIX.sub("", name).lower()


class RealRecorder:
    def __init__(self, device: int | None = None):
        self.device = device
        self._stream: sd.InputStream | None = None
        self._chunks: list[np.ndarray] = []
        self._path: Path | None = None
        self._samplerate = 44100
        self._channels = 2
        self._bit_depth = 24
        self._start = 0.0
        self._recording = False
        self._last_elapsed = 0.0
        self._level = -120.0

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
        self._path = Path(path)
        self._samplerate = samplerate
        self._channels = channels
        self._bit_depth = bit_depth
        self._chunks = []
        self._level = -120.0
        self._stream = sd.InputStream(
            device=self.device,
            samplerate=samplerate,
            channels=channels,
            dtype="float32",
            callback=self._callback,
        )
        try:
            self._stream.start()
        except Exception:
            try:
                self._stream.close()
            except Exception:
                pass
            self._stream = None
            raise
        self._start = time.monotonic()
        self._recording = True

    def _callback(self, indata, frames, time_info, status) -> None:
        self._chunks.append(indata.copy())
        if indata.size:
            rms = float(np.sqrt(np.mean(indata.astype(np.float64) ** 2)))
            self._level = 20 * math.log10(rms) if rms > 0 else -120.0

    def level_db(self) -> float:
        return self._level

    def elapsed(self) -> float:
        if self._recording:
            return time.monotonic() - self._start
        return self._last_elapsed

    def stop(self) -> Path:
        if self._path is None:
            raise RuntimeError("not recording")
        self._last_elapsed = self.elapsed()
        if self._stream is not None:
            stream = self._stream
            self._stream = None
            try:
                stream.stop()
                stream.close()
            except Exception:
                # Device may have been unplugged; keep what we captured.
                pass
        self._recording = False
        if self._chunks:
            data = np.concatenate(self._chunks, axis=0)
        else:
            data = np.zeros((0, self._channels), dtype=np.float32)
        subtype = "PCM_24" if self._bit_depth == 24 else "PCM_16"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(self._path), data, self._samplerate, subtype=subtype)
        return self._path


class RealPlayer:
    def __init__(self, device: int | None = None):
        self.device = device
        self._data: np.ndarray | None = None
        self._samplerate = 44100
        self._position = 0
        self._stream: sd.OutputStream | None = None
        self._playing = False
        self._loop: tuple[int, int] | None = None
        self._lock = threading.Lock()

    @property
    def playing(self) -> bool:
        with self._lock:
            return self._playing

    @property
    def duration(self) -> float:
        if self._data is None or self._samplerate == 0:
            return 0.0
        return len(self._data) / self._samplerate

    def load(self, path: Path) -> None:
        self.stop()
        data, samplerate = sf.read(str(path), always_2d=True, dtype="float32")
        with self._lock:
            self._data = data
            self._samplerate = int(samplerate)
            self._position = 0
            self._loop = None

    def play(self) -> None:
        if self._stream is not None:
            self.stop()
        with self._lock:
            if self._data is None or self._playing:
                return
            if self._loop is not None:
                if not self._loop[0] <= self._position < self._loop[1]:
                    self._position = self._loop[0]
            elif self._position >= len(self._data):
                self._position = 0
            channels = self._data.shape[1]
            samplerate = self._samplerate
        self._stream = sd.OutputStream(
            device=self.device,
            samplerate=samplerate,
            channels=channels,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()
        with self._lock:
            self._playing = True

    def _callback(self, outdata, frames, time_info, status) -> None:
        with self._lock:
            if self._data is None:
                outdata.fill(0)
                return
            data = self._data
            length = len(data)
            position = self._position
            loop = self._loop
            filled = 0
            while filled < frames:
                if loop is not None:
                    start, end = loop
                    if position < start or position >= end:
                        position = start
                    limit = end
                else:
                    limit = length
                    if position >= limit:
                        self._playing = False
                        break
                count = min(frames - filled, limit - position)
                if count <= 0:
                    break
                outdata[filled : filled + count] = data[position : position + count]
                filled += count
                position += count
            if filled < frames:
                outdata[filled:].fill(0)
            self._position = position
            if loop is None and position >= length:
                self._playing = False

    def set_loop(self, start: float, end: float) -> None:
        with self._lock:
            if self._data is None:
                return
            first = max(0, int(float(start) * self._samplerate))
            last = min(len(self._data), int(float(end) * self._samplerate))
            if last - first >= 2:
                self._loop = (first, last)

    def clear_loop(self) -> None:
        with self._lock:
            self._loop = None

    def stop(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                try:
                    stream.abort()
                except Exception:
                    pass
            try:
                stream.close()
            except Exception:
                pass
        with self._lock:
            self._playing = False

    def seek(self, seconds: float) -> None:
        with self._lock:
            if self._data is None:
                return
            frame = int(max(0.0, float(seconds)) * self._samplerate)
            self._position = min(frame, len(self._data))

    def position(self) -> float:
        with self._lock:
            return self._position / self._samplerate if self._samplerate else 0.0


class RealClick:
    """Metronome: a short beep looped on the output, never written to the take."""

    SAMPLE_RATE = 44100

    def __init__(self, device: int | None = None):
        self.device = device
        self._stream: sd.OutputStream | None = None
        self._buffer: np.ndarray | None = None
        self._position = 0
        self._running = False
        self._lock = threading.Lock()
        self.bpm = 120.0
        self.beats = 4
        self.beat_unit = 4

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    def _make_buffer(self, bpm: float, beats: int, beat_unit: int) -> np.ndarray:
        sr = self.SAMPLE_RATE
        # BPM is the quarter-note tempo; the beat unit subdivides it.
        unit = max(1, int(beat_unit))
        samples_per_beat = int(
            round(sr * 60.0 / max(20.0, bpm) * 4.0 / unit)
        )
        samples_per_beat = max(1, samples_per_beat)
        length = samples_per_beat * max(1, beats)
        buffer = np.zeros((length, 2), dtype=np.float32)
        click_len = min(int(sr * 0.03), max(1, samples_per_beat // 3))
        decay = np.exp(-np.linspace(0.0, 6.0, click_len)).astype(np.float32)
        for beat in range(beats):
            freq = 1000.0 if beat == 0 else 700.0
            tone = np.arange(click_len, dtype=np.float32) / sr
            tone = (0.35 * np.sin(2 * math.pi * freq * tone) * decay).astype(np.float32)
            start = beat * samples_per_beat
            buffer[start : start + click_len, 0] += tone
            buffer[start : start + click_len, 1] += tone
        return buffer

    def start(
        self, bpm: float = 120.0, beats: int = 4, beat_unit: int = 4
    ) -> None:
        self.stop()
        self.bpm = float(bpm)
        self.beats = int(beats)
        self.beat_unit = int(beat_unit)
        buffer = self._make_buffer(self.bpm, self.beats, self.beat_unit)
        with self._lock:
            self._buffer = buffer
            self._position = 0
        self._stream = sd.OutputStream(
            device=self.device,
            samplerate=self.SAMPLE_RATE,
            channels=2,
            dtype="float32",
            callback=self._callback,
        )
        self._stream.start()
        with self._lock:
            self._running = True

    def _callback(self, outdata, frames, time_info, status) -> None:
        with self._lock:
            buffer = self._buffer
            if buffer is None:
                outdata.fill(0)
                return
            length = len(buffer)
            pos = self._position
            for index in range(frames):
                outdata[index] = buffer[pos]
                pos += 1
                if pos >= length:
                    pos = 0
            self._position = pos

    def set_loop(self, start: float, end: float) -> None:
        with self._lock:
            if self._data is None:
                return
            first = max(0, int(float(start) * self._samplerate))
            last = min(len(self._data), int(float(end) * self._samplerate))
            if last - first >= 2:
                self._loop = (first, last)

    def clear_loop(self) -> None:
        with self._lock:
            self._loop = None

    def stop(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                try:
                    stream.abort()
                except Exception:
                    pass
            try:
                stream.close()
            except Exception:
                pass
        with self._lock:
            self._running = False
            self._buffer = None


class RealEngine:
    def __init__(self, device_query: str = ""):
        self._query = device_query
        self._devices = self._query_devices()
        self.device = self._match(device_query)
        self._recorder = RealRecorder(self._input_index())
        self._player = RealPlayer(self._output_index())
        self._click = RealClick(self._output_index())

    def _input_index(self) -> int | None:
        return self.device.index if self.device else None

    def _output_index(self) -> int | None:
        """Play through the same interface when it has outputs; else system default."""
        if self.device is None:
            return None
        try:
            info = sd.query_devices(self.device.index)
        except Exception:
            return None
        return self.device.index if int(info["max_output_channels"]) > 0 else None

    def rescan(self) -> Device | None:
        """Re-query devices without stopping streams (safe to poll)."""
        try:
            devices = self._query_devices()
        except Exception:
            return self.device
        self._devices = devices
        self.device = self._match(self._query)
        self._recorder.device = self._input_index()
        self._player.device = self._output_index()
        self._click.device = self._output_index()
        return self.device

    def refresh(self) -> None:
        """Re-scan devices and rebind streams (e.g. after replugging)."""
        try:
            devices = self._query_devices()
        except Exception:
            return
        self._devices = devices
        self.device = self._match(self._query)
        self._recorder.device = self._input_index()
        self._player.stop()
        self._player.device = self._output_index()
        self._click.stop()
        self._click.device = self._output_index()

    def set_device(self, query: str) -> Device | None:
        self._query = query
        self.device = self._match(query)
        self._recorder.device = self._input_index()
        self._player.stop()
        self._player.device = self._output_index()
        self._click.stop()
        self._click.device = self._output_index()
        return self.device

    @staticmethod
    def _query_devices() -> list[Device]:
        devices: list[Device] = []
        for index, info in enumerate(sd.query_devices()):
            if info["max_input_channels"] > 0:
                devices.append(
                    Device(
                        index=index,
                        name=str(info["name"]),
                        max_input_channels=int(info["max_input_channels"]),
                        default_samplerate=float(info["default_samplerate"]),
                    )
                )
        return devices

    def list_devices(self) -> list[Device]:
        return list(self._devices)

    def _match(self, query: str | None) -> Device | None:
        if query:
            needle = query.lower()
            needle_base = _without_hw(query)
            for device in self._devices:
                name = device.name.lower()
                if (
                    needle in name
                    or needle in _without_hw(device.name)
                    or (needle_base and needle_base in name)
                ):
                    return device
            # Configured device is not present: report it honestly.
            return None
        try:
            default_index = sd.default.device[0]
        except (TypeError, IndexError):
            default_index = None
        if default_index is not None:
            for device in self._devices:
                if device.index == default_index:
                    return device
        return self._devices[0] if self._devices else None

    def find_device(self, query: str | None = None) -> Device | None:
        return self._match(query)

    @property
    def recorder(self) -> RealRecorder:
        return self._recorder

    @property
    def player(self) -> RealPlayer:
        return self._player

    @property
    def click(self) -> RealClick:
        return self._click

    def close(self) -> None:
        if self._recorder.recording:
            try:
                self._recorder.stop()
            except Exception:
                pass
        self._player.stop()
        self._click.stop()
