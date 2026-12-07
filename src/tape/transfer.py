"""Export and import of portable tape bundles (.zip)."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .models import TAKE_RE, Song, Take, next_take_id, now_iso, slugify
from .storage import Storage

FORMAT = "tape-bundle"
VERSION = 1
TAKE_MEMBER_RE = re.compile(r"^takes/(take-\d+)\.(json|wav)$")


class TransferError(Exception):
    """Bundle could not be exported or imported."""


@dataclass
class ImportResult:
    song: Song
    added: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    renumbered: dict[str, str] = field(default_factory=dict)

    @property
    def summary(self) -> str:
        parts = [f"{self.song.title}: +{len(self.added)} toma(s)"]
        if self.skipped:
            parts.append(f"{len(self.skipped)} ya existían")
        if self.renumbered:
            parts.append(f"{len(self.renumbered)} renumeradas")
        return " · ".join(parts)


def export_song(storage: Storage, slug: str, destination: Path | str) -> Path:
    """Write every take of a song to a .zip bundle."""
    song = storage.get_song(slug)
    if song is None:
        raise TransferError(f"No existe la canción {slug}")
    entries = [
        (take, storage.wav_path(slug, take.id))
        for take in storage.list_takes(slug)
    ]
    return _write_bundle(destination, song, entries, kind="song")


def export_take(
    storage: Storage, slug: str, take_id: str, destination: Path | str
) -> Path:
    """Write a single take (plus its song metadata) to a .zip bundle."""
    song = storage.get_song(slug)
    take = storage.get_take(slug, take_id)
    if song is None or take is None:
        raise TransferError(f"No existe el take {slug}/{take_id}")
    entries = [(take, storage.wav_path(slug, take_id))]
    return _write_bundle(destination, song, entries, kind="take")


def import_bundle(storage: Storage, source: Path | str) -> ImportResult:
    """Import a bundle, merging takes into an existing song when the slug matches."""
    path = Path(source).expanduser()
    if not path.exists():
        raise TransferError(f"No existe {path}")
    if not zipfile.is_zipfile(path):
        raise TransferError("El archivo no es un .zip de tape")

    with tempfile.TemporaryDirectory(prefix="tape-import-") as tmp:
        root = Path(tmp)
        try:
            with zipfile.ZipFile(path) as bundle:
                _validate_members(bundle)
                bundle.extractall(root)
        except zipfile.BadZipFile as exc:
            raise TransferError("El .zip está dañado") from exc

        song_data = _read_json(root / "song.json")
        try:
            incoming_song = Song.from_dict(song_data)
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise TransferError("song.json inválido") from exc
        takes = _read_takes(root)

        slug = _resolve_slug(storage, incoming_song.slug or incoming_song.title)
        existing_song = storage.get_song(slug)
        if existing_song is None:
            incoming_song.slug = slug
            storage.save_song(incoming_song)
            song = incoming_song
        else:
            song = existing_song

        return _merge_takes(storage, song, takes)


# --------------------------------------------------------------------- export
def _write_bundle(
    destination: Path | str,
    song: Song,
    entries: list[tuple[Take, Path]],
    kind: str,
) -> Path:
    target = bundle_path(destination)
    for take, wav in entries:
        if not wav.exists():
            raise TransferError(f"Falta el audio de {take.id}: {wav.name}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")

    manifest = {
        "format": FORMAT,
        "version": VERSION,
        "kind": kind,
        "exported": now_iso(),
        "song": song.slug,
    }
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as bundle:
            bundle.writestr(
                "manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False)
            )
            bundle.writestr(
                "song.json",
                json.dumps(song.to_dict(), indent=2, ensure_ascii=False),
            )
            for take, wav in entries:
                bundle.writestr(
                    f"takes/{take.id}.json",
                    json.dumps(take.to_dict(), indent=2, ensure_ascii=False),
                )
                bundle.write(wav, f"takes/{take.id}.wav")
        os.replace(tmp, target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return target


def bundle_path(destination: Path | str) -> Path:
    """Return the destination with a .zip suffix."""
    target = Path(destination).expanduser()
    if target.suffix.lower() != ".zip":
        target = target.with_name(target.name + ".zip")
    return target


# --------------------------------------------------------------------- import
def _validate_members(bundle: zipfile.ZipFile) -> None:
    names = [info.filename for info in bundle.infolist() if not info.is_dir()]
    if len(names) > 5000:
        raise TransferError("El bundle tiene demasiados archivos")
    for name in names:
        if name in ("manifest.json", "song.json"):
            continue
        if not TAKE_MEMBER_RE.match(name):
            raise TransferError(f"Archivo inesperado en el bundle: {name}")
    try:
        manifest = json.loads(bundle.read("manifest.json"))
    except KeyError as exc:
        raise TransferError("Falta manifest.json en el bundle") from exc
    except json.JSONDecodeError as exc:
        raise TransferError("manifest.json inválido") from exc
    if manifest.get("format") != FORMAT:
        raise TransferError("El archivo no es un bundle de tape")
    try:
        version = int(manifest.get("version") or 0)
    except (TypeError, ValueError) as exc:
        raise TransferError("manifest.json inválido") from exc
    if version > VERSION:
        raise TransferError("El bundle usa una versión más nueva de tape")
    if "song.json" not in names:
        raise TransferError("Falta song.json en el bundle")


def _read_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise TransferError(f"Falta {path.name} en el bundle") from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise TransferError(f"{path.name} inválido") from exc


def _read_takes(root: Path) -> list[tuple[Take, Path]]:
    takes: list[tuple[Take, Path]] = []
    folder = root / "takes"
    if not folder.exists():
        return takes
    for json_path in sorted(folder.glob("*.json")):
        try:
            take = Take.from_dict(_read_json(json_path))
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise TransferError(f"{json_path.name} inválido") from exc
        if not TAKE_RE.match(take.id):
            raise TransferError(f"ID de take inválido: {take.id}")
        wav = folder / f"{take.id}.wav"
        if not wav.exists():
            raise TransferError(f"Falta el audio de {take.id}")
        takes.append((take, wav))
    return takes


def _merge_takes(
    storage: Storage, song: Song, incoming: list[tuple[Take, Path]]
) -> ImportResult:
    existing_ids = set(storage.take_ids(song.slug))
    allocated = set(existing_ids)
    hashes: dict[str, str] = {}
    for take_id in existing_ids:
        wav = storage.wav_path(song.slug, take_id)
        if wav.exists():
            hashes[_sha256(wav)] = take_id
    mapping: dict[str, str] = {}
    plan: list[tuple[Take, str, Path]] = []
    result = ImportResult(song=song)

    for take, wav in incoming:
        digest = _sha256(wav)
        if digest in hashes:
            # Same audio already here: re-imports are idempotent.
            existing_id = hashes[digest]
            result.skipped.append(existing_id)
            mapping[take.id] = existing_id
            continue
        target_id = take.id
        if target_id in allocated:
            target_id = next_take_id(allocated)
            result.renumbered[take.id] = target_id
        allocated.add(target_id)
        hashes[digest] = target_id
        mapping[take.id] = target_id
        plan.append((take, target_id, wav))

    for take, target_id, wav in plan:
        imported = Take.from_dict(take.to_dict())
        imported.id = target_id
        imported.file = f"{target_id}.wav"
        if imported.loop_of:
            imported.loop_of = mapping.get(imported.loop_of, imported.loop_of)
        shutil.copyfile(wav, storage.wav_path(song.slug, target_id))
        storage.save_take(song.slug, imported, overwrite=True)
        result.added.append(target_id)

    return result


def _resolve_slug(storage: Storage, base: str) -> str:
    slug = slugify(base)
    if storage.get_song(slug) is not None:
        return slug
    candidate = slug
    index = 2
    while storage.song_dir(candidate).exists():
        candidate = f"{slug}-{index}"
        index += 1
    return candidate


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
