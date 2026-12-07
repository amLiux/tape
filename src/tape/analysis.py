"""WAV analysis with numpy/soundfile. No external binaries."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

BARS = "▁▂▃▄▅▆▇█"


@dataclass
class Analysis:
    duration: float
    samplerate: int
    channels: int
    bit_depth: int
    peak_db: float
    mean_db: float

    def to_dict(self) -> dict:
        return {
            "duration": self.duration,
            "samplerate": self.samplerate,
            "channels": self.channels,
            "bit_depth": self.bit_depth,
            "peak_db": self.peak_db if math.isfinite(self.peak_db) else None,
            "mean_db": self.mean_db if math.isfinite(self.mean_db) else None,
        }


def _bit_depth(subtype: str) -> int:
    mapping = {
        "PCM_16": 16,
        "PCM_24": 24,
        "PCM_32": 32,
        "FLOAT": 32,
        "DOUBLE": 64,
    }
    return mapping.get(subtype.upper(), 24)


def analyze_wav(path: Path | str) -> Analysis:
    path = Path(path)
    info = sf.info(str(path))
    data, samplerate = sf.read(str(path), always_2d=True, dtype="float64")
    duration = len(data) / samplerate if samplerate else 0.0
    peak = float(np.max(np.abs(data))) if data.size else 0.0
    rms = float(np.sqrt(np.mean(data**2))) if data.size else 0.0
    peak_db = 20 * math.log10(peak) if peak > 0 else float("-inf")
    mean_db = 20 * math.log10(rms) if rms > 0 else float("-inf")
    return Analysis(
        duration=duration,
        samplerate=int(samplerate),
        channels=int(data.shape[1]) if data.ndim == 2 else 1,
        bit_depth=_bit_depth(info.subtype),
        peak_db=peak_db,
        mean_db=mean_db,
    )


def envelope_from_data(data: np.ndarray, buckets: int = 64) -> list[float]:
    if data.size == 0:
        return [0.0] * buckets
    mono = np.abs(data).mean(axis=1) if data.ndim == 2 else np.abs(data)
    buckets = max(1, buckets)
    chunks = np.array_split(mono, buckets)
    return [float(chunk.max()) if chunk.size else 0.0 for chunk in chunks]


def envelope_from_file(path: Path | str, buckets: int = 64) -> list[float]:
    data, _ = sf.read(str(path), always_2d=True, dtype="float32")
    return envelope_from_data(data, buckets=buckets)


def sparkline(values: list[float], width: int | None = None) -> str:
    if width is not None:
        values = values[-width:] if width > 0 else []
    if not values:
        return ""
    peak = max(values)
    if peak <= 0:
        return BARS[0] * len(values)
    return "".join(
        BARS[min(len(BARS) - 1, int((value / peak) * (len(BARS) - 1)))]
        for value in values
    )


def db_to_unit(db: float, floor: float = -60.0) -> float:
    if not math.isfinite(db):
        return 0.0
    return max(0.0, min(1.0, (db - floor) / -floor))
