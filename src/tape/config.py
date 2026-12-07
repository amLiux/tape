"""Configuration loading and persistence."""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from platformdirs import user_config_dir

APP_NAME = "tape"
DEFAULT_STORAGE = "~/Music/tape"


def default_storage_dir() -> Path:
    return Path(os.environ.get("TAPE_DIR", DEFAULT_STORAGE)).expanduser()


def config_path() -> Path:
    override = os.environ.get("TAPE_CONFIG")
    if override:
        return Path(override).expanduser()
    return Path(user_config_dir(APP_NAME)) / "config.toml"


@dataclass
class Config:
    device: str = ""
    backend: str = "real"
    samplerate: int = 44100
    channels: int = 2
    bit_depth: int = 24
    storage_dir: Path = field(default_factory=default_storage_dir)
    max_seconds: float = 0.0
    theme: str = "textual-dark"
    metronome: bool = False
    bpm: float = 120.0
    beats: int = 4
    beat_unit: int = 4
    count_in: int = 1

    def __post_init__(self) -> None:
        self.storage_dir = Path(self.storage_dir).expanduser()


def load_config(path: Path | str | None = None) -> Config:
    target = Path(path).expanduser() if path else config_path()
    cfg = Config()
    if target.exists():
        with target.open("rb") as handle:
            data = tomllib.load(handle)
        audio = data.get("audio", {})
        storage = data.get("storage", {})
        recording = data.get("recording", {})
        ui = data.get("ui", {})
        metronome = data.get("metronome", {})
        cfg.device = str(audio.get("device", cfg.device))
        cfg.backend = str(audio.get("backend", cfg.backend))
        cfg.samplerate = int(audio.get("samplerate", cfg.samplerate))
        cfg.channels = int(audio.get("channels", cfg.channels))
        cfg.bit_depth = int(audio.get("bit_depth", cfg.bit_depth))
        if storage.get("dir"):
            cfg.storage_dir = Path(str(storage["dir"])).expanduser()
        cfg.max_seconds = float(recording.get("max_seconds", cfg.max_seconds))
        cfg.theme = str(ui.get("theme", cfg.theme))
        cfg.metronome = bool(metronome.get("enabled", cfg.metronome))
        cfg.bpm = float(metronome.get("bpm", cfg.bpm))
        cfg.beats = int(metronome.get("beats", cfg.beats))
        cfg.beat_unit = int(metronome.get("beat_unit", cfg.beat_unit))
        cfg.count_in = int(metronome.get("count_in", cfg.count_in))

    if "TAPE_DIR" in os.environ:
        cfg.storage_dir = Path(os.environ["TAPE_DIR"]).expanduser()
    if "TAPE_DEVICE" in os.environ:
        cfg.device = os.environ["TAPE_DEVICE"]
    if "TAPE_AUDIO" in os.environ:
        cfg.backend = os.environ["TAPE_AUDIO"]
    return cfg


def save_config(cfg: Config, path: Path | str | None = None) -> Path:
    target = Path(path).expanduser() if path else config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    text = "\n".join(
        [
            "[audio]",
            f"device = {_toml_string(cfg.device)}",
            f"backend = {_toml_string(cfg.backend)}",
            f"samplerate = {int(cfg.samplerate)}",
            f"channels = {int(cfg.channels)}",
            f"bit_depth = {int(cfg.bit_depth)}",
            "",
            "[storage]",
            f"dir = {_toml_string(str(cfg.storage_dir))}",
            "",
            "[recording]",
            f"max_seconds = {float(cfg.max_seconds)}",
            "",
            "[ui]",
            f"theme = {_toml_string(cfg.theme)}",
            "",
            "[metronome]",
            f"enabled = {str(bool(cfg.metronome)).lower()}",
            f"bpm = {float(cfg.bpm)}",
            f"beats = {int(cfg.beats)}",
            f"beat_unit = {int(cfg.beat_unit)}",
            f"count_in = {int(cfg.count_in)}",
            "",
        ]
    )
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, target)
    return target


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)
