"""Offline overdub mixing: loop a base region under a dry performance."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

BACKGROUND_GAIN = 0.75


class MixError(Exception):
    """The dry take and the base region could not be mixed."""


def mix_overdub(
    dry_path: Path | str,
    base_path: Path | str,
    start: float,
    end: float,
    output_path: Path | str,
    background_gain: float = BACKGROUND_GAIN,
) -> Path:
    """Loop the base region under the dry take and write a mixed WAV.

    The dry performance keeps its duration; the background is repeated from
    `start` to `end` as many times as needed and scaled by `background_gain`.
    The mix is peak-normalized only when it would clip.
    """
    dry, dry_rate = sf.read(
        str(dry_path), always_2d=True, dtype="float32"
    )
    if len(dry) == 0:
        raise MixError("La grabación está vacía")
    base, base_rate = sf.read(
        str(base_path), always_2d=True, dtype="float32"
    )
    if base_rate != dry_rate:
        base = _resample(base, base_rate, dry_rate)
    background = _loop_region(base, float(start), float(end), len(dry), dry_rate)
    background = _match_channels(background, dry.shape[1])
    mixed = dry.astype(np.float64) + background.astype(np.float64) * float(
        background_gain
    )
    peak = float(np.max(np.abs(mixed))) if mixed.size else 0.0
    if peak > 0.999:
        mixed *= 0.999 / peak
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output), mixed.astype(np.float32), dry_rate, subtype="PCM_24")
    return output


def _loop_region(
    base: np.ndarray, start: float, end: float, frames: int, samplerate: int
) -> np.ndarray:
    first = max(0, int(round(start * samplerate)))
    last = min(len(base), int(round(end * samplerate)))
    if last - first < 2:
        raise MixError("La región del loop es demasiado corta")
    body = base[first:last]
    repeats = int(np.ceil(frames / len(body)))
    return np.tile(body, (repeats, 1))[:frames]


def _match_channels(data: np.ndarray, channels: int) -> np.ndarray:
    if data.shape[1] == channels:
        return data
    if data.shape[1] == 1:
        return np.repeat(data, channels, axis=1)
    if data.shape[1] > channels:
        return data[:, :channels]
    repeats = int(np.ceil(channels / data.shape[1]))
    return np.tile(data, (1, repeats))[:, :channels]


def _resample(data: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    if source_rate == target_rate or len(data) == 0:
        return data
    length = max(1, int(round(len(data) * target_rate / source_rate)))
    old = np.linspace(0.0, 1.0, len(data), endpoint=False)
    new = np.linspace(0.0, 1.0, length, endpoint=False)
    channels = [
        np.interp(new, old, data[:, index]).astype(np.float32)
        for index in range(data.shape[1])
    ]
    return np.column_stack(channels)
