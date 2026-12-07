from __future__ import annotations

import json
from pathlib import Path

from tape.models import (
    Song,
    Take,
    format_db,
    format_duration,
    next_take_id,
    slugify,
)

GOLDEN = Path(__file__).parent / "golden"


def test_slugify_accents_and_symbols():
    assert slugify("Miedo y Hambre") == "miedo-y-hambre"
    assert slugify("Óxido") == "oxido"
    assert slugify("  Déjà Vu!! ") == "deja-vu"
    assert slugify("Pilliч / Obelisco") == "pilli-obelisco"
    assert slugify("") == "song"


def test_next_take_id_no_gaps():
    assert next_take_id([]) == "take-001"
    assert next_take_id(["take-001", "take-002"]) == "take-003"


def test_next_take_id_never_renumbers():
    assert next_take_id(["take-001", "take-003"]) == "take-004"
    assert next_take_id({"take-009"}) == "take-010"


def test_format_duration():
    assert format_duration(0) == "0:00"
    assert format_duration(42.3) == "0:42"
    assert format_duration(70) == "1:10"
    assert format_duration(3661) == "1:01:01"


def test_format_db():
    assert format_db(-6.1) == "-6.1 dB"
    assert format_db(None) == "—"
    assert format_db(float("-inf")) == "—"


def test_song_golden():
    song = Song(
        slug="obelisco",
        title="Obelisco",
        created="2026-12-03T00:00:00-06:00",
    )
    golden = json.loads((GOLDEN / "song.json").read_text())
    assert song.to_dict() == golden
    assert Song.from_dict(golden).to_dict() == golden


def test_take_golden(take):
    golden = json.loads((GOLDEN / "take-001.json").read_text())
    assert take.to_dict() == golden
    assert Take.from_dict(golden).to_dict() == golden


def test_take_from_dict_tolerates_missing_fields():
    take = Take.from_dict({"id": "take-007"})
    assert take.file == "take-007.wav"
    assert take.samplerate == 44100
    assert take.loop_of is None
    assert take.offset_ms == 0


def test_take_flags_roundtrip():
    take = Take(id="take-001", file="take-001.wav", flags={"1": 1.5, "9": 42.0})
    data = take.to_dict()
    assert data["flags"] == {"1": 1.5, "9": 42.0}
    assert Take.from_dict(data).flags == {"1": 1.5, "9": 42.0}


def test_take_regions_roundtrip():
    take = Take(
        id="take-001",
        file="take-001.wav",
        regions={"1→2": "Intro", "2→3": "Verso"},
    )
    data = take.to_dict()
    assert data["regions"] == {"1→2": "Intro", "2→3": "Verso"}
    assert Take.from_dict(data).regions == {"1→2": "Intro", "2→3": "Verso"}


def test_take_regions_skip_blank():
    take = Take(id="take-001", file="take-001.wav", regions={"1→2": "  "})
    assert take.to_dict()["regions"] == {}
    assert Take.from_dict({"id": "take-001", "regions": {"1→2": ""}}).regions == {}
