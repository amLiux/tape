"""Audio backend selection."""

from __future__ import annotations

import os

from .base import Device, Engine, Player, Recorder
from .fake import FakeEngine

__all__ = ["Device", "Engine", "Player", "Recorder", "FakeEngine", "make_engine"]


def make_engine(config=None) -> Engine:
    backend = os.environ.get("TAPE_AUDIO")
    if backend is None and config is not None:
        backend = getattr(config, "backend", "real")
    if backend == "fake":
        return FakeEngine()
    try:
        from .real import RealEngine

        device = getattr(config, "device", "") if config is not None else ""
        return RealEngine(device)
    except Exception as exc:
        # No hardware or PortAudio unavailable: keep the app usable, but say why.
        engine = FakeEngine()
        engine.fallback_reason = str(exc)
        return engine
