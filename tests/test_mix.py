from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from tape.mix import MixError, mix_overdub


def _write(path, data, samplerate=8000):
    sf.write(str(path), data, samplerate, subtype="PCM_24")
    return path


def test_mix_overdub_loops_region_under_dry_take(tmp_path):
    rate = 8000
    base = _write(tmp_path / "base.wav", np.full((rate * 2, 1), 0.2))
    dry = _write(tmp_path / "dry.wav", np.zeros((int(rate * 1.25), 2)))

    output = mix_overdub(dry, base, 0.5, 1.0, tmp_path / "mix.wav")
    mixed, mixed_rate = sf.read(str(output), always_2d=True)

    assert mixed_rate == rate
    assert len(mixed) == int(rate * 1.25)
    assert np.allclose(mixed, 0.15, atol=1e-3)


def test_mix_overdub_normalizes_only_when_clipping(tmp_path):
    rate = 8000
    base = _write(tmp_path / "base.wav", np.full((rate, 2), 0.9))
    dry = _write(tmp_path / "dry.wav", np.full((rate, 2), 0.9))

    output = mix_overdub(dry, base, 0.0, 1.0, tmp_path / "mix.wav")
    mixed, _ = sf.read(str(output), always_2d=True)

    assert float(np.max(np.abs(mixed))) <= 0.9991
    assert float(np.max(np.abs(mixed))) > 0.9


def test_mix_overdub_rejects_short_region(tmp_path):
    rate = 8000
    base = _write(tmp_path / "base.wav", np.zeros((rate, 2)))
    dry = _write(tmp_path / "dry.wav", np.zeros((rate, 2)))

    with pytest.raises(MixError):
        mix_overdub(dry, base, 0.2, 0.2, tmp_path / "mix.wav")


def test_mix_overdub_keeps_source_intact(tmp_path):
    rate = 8000
    base = _write(tmp_path / "base.wav", np.full((rate, 1), 0.3))
    dry = _write(tmp_path / "dry.wav", np.zeros((rate, 2)))
    before = dry.read_bytes()

    mix_overdub(dry, base, 0.0, 0.5, tmp_path / "mix.wav")

    assert dry.read_bytes() == before
