"""Domain models and pure helpers."""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime

SCHEMA = 1
TAKE_RE = re.compile(r"^take-(\d+)$")


def now_iso() -> str:
    """Local timezone timestamp, second precision."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def slugify(text: str) -> str:
    """Turn a display title into a stable folder slug."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text or "song"


def next_take_id(existing: list[str] | set[str] | tuple[str, ...]) -> str:
    """Return the next chronological take id. Never reuses numbers."""
    numbers: list[int] = []
    for item in existing:
        match = TAKE_RE.match(str(item))
        if match:
            numbers.append(int(match.group(1)))
    return f"take-{max(numbers, default=0) + 1:03d}"


def format_duration(seconds: float) -> str:
    """Format seconds as M:SS, or H:MM:SS when needed."""
    total = max(0, int(round(float(seconds or 0))))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


MONTHS_ES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


MONTHS_ES_SHORT = (
    "ene",
    "feb",
    "mar",
    "abr",
    "may",
    "jun",
    "jul",
    "ago",
    "sep",
    "oct",
    "nov",
    "dic",
)


def _parse_date(iso: str) -> date | None:
    try:
        return date.fromisoformat(str(iso)[:10])
    except ValueError:
        return None


def format_date(iso: str) -> str:
    """Format an ISO timestamp as a long Spanish date."""
    value = _parse_date(iso)
    if value is None:
        return str(iso)[:10]
    return f"{value.day} de {MONTHS_ES[value.month - 1]} de {value.year}"


def format_short_date(iso: str) -> str:
    """Format an ISO timestamp as a short Spanish date."""
    value = _parse_date(iso)
    if value is None:
        return str(iso)[:10]
    return f"{value.day} {MONTHS_ES_SHORT[value.month - 1]} {value.year}"


def format_db(value: float | None) -> str:
    """Format a dB value, tolerating silence and missing data."""
    if value is None or not math.isfinite(value):
        return "—"
    return f"{value:.1f} dB"


@dataclass
class Song:
    slug: str
    title: str
    created: str = field(default_factory=now_iso)
    notes: str = ""
    schema: int = SCHEMA

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "slug": self.slug,
            "title": self.title,
            "created": self.created,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Song":
        return cls(
            slug=str(data["slug"]),
            title=str(data.get("title") or data["slug"]),
            created=str(data.get("created") or now_iso()),
            notes=str(data.get("notes") or ""),
            schema=int(data.get("schema", SCHEMA)),
        )


@dataclass
class Take:
    id: str
    file: str
    created: str = field(default_factory=now_iso)
    duration: float = 0.0
    samplerate: int = 44100
    channels: int = 2
    bit_depth: int = 24
    peak_db: float | None = None
    mean_db: float | None = None
    device: str = ""
    label: str = ""
    loop_of: str | None = None
    offset_ms: int = 0
    flags: dict[str, float] = field(default_factory=dict)
    regions: dict[str, str] = field(default_factory=dict)
    error: str | None = None
    schema: int = SCHEMA

    def to_dict(self) -> dict:
        return {
            "schema": self.schema,
            "id": self.id,
            "label": self.label,
            "file": self.file,
            "created": self.created,
            "duration": self.duration,
            "samplerate": self.samplerate,
            "channels": self.channels,
            "bit_depth": self.bit_depth,
            "peak_db": self.peak_db,
            "mean_db": self.mean_db,
            "device": self.device,
            "loop_of": self.loop_of,
            "offset_ms": self.offset_ms,
            "flags": {key: round(float(value), 3) for key, value in self.flags.items()},
            "regions": {
                str(key): str(value)
                for key, value in self.regions.items()
                if str(value).strip()
            },
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Take":
        return cls(
            id=str(data["id"]),
            file=str(data.get("file") or f"{data['id']}.wav"),
            created=str(data.get("created") or now_iso()),
            duration=float(data.get("duration") or 0.0),
            samplerate=int(data.get("samplerate") or 44100),
            channels=int(data.get("channels") or 2),
            bit_depth=int(data.get("bit_depth") or 24),
            peak_db=_optional_float(data.get("peak_db")),
            mean_db=_optional_float(data.get("mean_db")),
            device=str(data.get("device") or ""),
            label=str(data.get("label") or ""),
            loop_of=data.get("loop_of"),
            offset_ms=int(data.get("offset_ms") or 0),
            flags={
                str(key): float(value)
                for key, value in (data.get("flags") or {}).items()
                if isinstance(value, (int, float))
            },
            regions={
                str(key): str(value).strip()
                for key, value in (data.get("regions") or {}).items()
                if str(value).strip()
            },
            error=data.get("error"),
            schema=int(data.get("schema", SCHEMA)),
        )


def _optional_float(value) -> float | None:
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None
