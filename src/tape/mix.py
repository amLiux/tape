"""Offline overdub mixing: loop a base region under a dry performance."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

BACKGROUND_GAIN = 0.75
TAKE_GAIN = 1.0


class MixError(Exception):
    """The dry take and the base region could not be mixed."""


def mix_overdub(
    dry_path: Path | str,
    base_path: Path | str,
    start: float,
    end: float,
    output_path: Path | str,
    background_gain: float = BACKGROUND_GAIN,
    take_gain: float = TAKE_GAIN,
) -> Path:
    """Loop the base region under the dry take and write a mixed WAV.

    The dry performance keeps its duration; the background is repeated from
    `start` to `end` as many times as needed. The mix is peak-normalized only
    when it would clip.
    """
    dry, dry_rate = load_audio(dry_path)
    if len(dry) == 0:
        raise MixError("La grabación está vacía")
    base, base_rate = load_audio(base_path)
    if base_rate != dry_rate:
        base = resample(base, base_rate, dry_rate)
    background = build_background(
        base, float(start), float(end), len(dry), dry_rate
    )
    mixed, _ = mix_arrays(dry, background, background_gain, take_gain)
    write_wav(output_path, mixed, dry_rate)
    return Path(output_path)


def load_audio(path: Path | str) -> tuple[np.ndarray, int]:
    data, samplerate = sf.read(str(path), always_2d=True, dtype="float32")
    return data, int(samplerate)


def write_wav(
    path: Path | str,
    data: np.ndarray,
    samplerate: int,
    subtype: str = "PCM_24",
) -> Path:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output), data.astype(np.float32), samplerate, subtype=subtype)
    return output


def build_background(
    base: np.ndarray, start: float, end: float, frames: int, samplerate: int
) -> np.ndarray:
    """Repeat the base region until it covers `frames` samples."""
    first = max(0, int(round(start * samplerate)))
    last = min(len(base), int(round(end * samplerate)))
    if last - first < 2:
        raise MixError("La región del loop es demasiado corta")
    body = base[first:last]
    repeats = int(np.ceil(frames / len(body)))
    return np.tile(body, (repeats, 1))[:frames]


def mix_arrays(
    dry: np.ndarray,
    background: np.ndarray,
    background_gain: float = BACKGROUND_GAIN,
    take_gain: float = TAKE_GAIN,
    normalize: bool = True,
) -> tuple[np.ndarray, float]:
    """Sum dry + background with gains. Returns (mixed, pre-normalize peak)."""
    background = match_channels(background, dry.shape[1])
    mixed = (
        dry.astype(np.float64) * float(take_gain)
        + background.astype(np.float64) * float(background_gain)
    )
    peak = float(np.max(np.abs(mixed))) if mixed.size else 0.0
    if normalize and peak > 0.999:
        mixed *= 0.999 / peak
    return mixed.astype(np.float32), peak


def match_channels(data: np.ndarray, channels: int) -> np.ndarray:
    if data.shape[1] == channels:
        return data
    if data.shape[1] == 1:
        return np.repeat(data, channels, axis=1)
    if data.shape[1] > channels:
        return data[:, :channels]
    repeats = int(np.ceil(channels / data.shape[1]))
    return np.tile(data, (1, repeats))[:, :channels]


def resample(data: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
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
