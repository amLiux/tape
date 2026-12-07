from __future__ import annotations

import time

import pytest

from tape.analysis import analyze_wav, db_to_unit, sparkline
from tape.audio import FakeEngine


def test_fake_recording(tmp_path, engine):
    path = tmp_path / "take.wav"
    engine.recorder.start(path)
    assert engine.recorder.recording
    assert engine.recorder.level_db() < 0
    engine.recorder.stop()
    assert not engine.recorder.recording
    assert path.exists()

    analysis = analyze_wav(path)
    assert analysis.channels == 2
    assert analysis.bit_depth == 24
    assert analysis.samplerate == 44100
    assert abs(analysis.duration - 1.0) < 0.01
    # 440 Hz sine at amplitude 0.5: peak ≈ -6.02 dB, RMS ≈ -9.03 dB.
    assert -7.0 < analysis.peak_db < -5.0
    assert -10.0 < analysis.mean_db < -8.0


def test_fake_player(tmp_path, engine):
    path = tmp_path / "take.wav"
    engine.recorder.start(path)
    engine.recorder.stop()

    player = engine.player
    player.load(path)
    assert abs(player.duration - 1.0) < 0.01
    assert not player.playing
    player.play()
    assert player.playing
    time.sleep(0.05)
    assert player.position() > 0
    player.seek(0.5)
    assert abs(player.position() - 0.5) < 0.05
    player.stop()
    assert not player.playing


def test_fake_device_lookup(engine):
    assert engine.find_device("fake").name == "Fake Input"
    assert engine.find_device("") is not None
    assert engine.find_device("nope") is None


def test_sparkline_and_db_unit():
    assert sparkline([0, 0, 0]) == "▁▁▁"
    line = sparkline([0.0, 0.5, 1.0])
    assert len(line) == 3
    assert line[-1] == "█"
    assert db_to_unit(-120) == 0.0
    assert db_to_unit(0) == 1.0
    assert 0.0 < db_to_unit(-30) < 1.0


def test_analysis_of_silence(tmp_path):
    import numpy as np
    import soundfile as sf

    path = tmp_path / "silence.wav"
    sf.write(str(path), np.zeros((4410, 2)), 44100, subtype="PCM_24")
    analysis = analyze_wav(path)
    assert analysis.peak_db == float("-inf")
    assert analysis.mean_db == float("-inf")
