"""Manual bucket sync: upload takes, diff remote indexes, import selections."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from .bucket import Bucket, BucketError, make_bucket
from .config import Config, config_path
from .models import Take, now_iso
from .storage import Storage
from .transfer import TransferError, export_take, import_bundle


class SyncError(Exception):
    """Sync operation failed."""


@dataclass(frozen=True)
class SyncEntry:
    key: str
    device: str
    song_slug: str
    song_title: str
    take_id: str
    label: str
    duration: float
    size: int
    status: str
    etag: str = ""


@dataclass
class ImportReport:
    added: int = 0
    skipped: int = 0
    renumbered: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        parts = [f"+{self.added} takes"]
        if self.skipped:
            parts.append(f"{self.skipped} ya existían")
        if self.renumbered:
            parts.append(f"{self.renumbered} renumeradas")
        if self.errors:
            parts.append(f"{len(self.errors)} errores")
        return " · ".join(parts)


class SyncService:
    def __init__(
        self,
        storage: Storage,
        config: Config,
        bucket: Bucket | None = None,
        state_path: Path | None = None,
        device_id: str | None = None,
    ):
        self.storage = storage
        self.config = config
        self.bucket_error = ""
        if bucket is not None:
            self.bucket = bucket
        else:
            try:
                self.bucket = make_bucket(config)
            except BucketError as exc:
                self.bucket = None
                self.bucket_error = str(exc)
        self.prefix = (config.bucket_prefix or "tape/v1").strip("/")
        state_dir = config_path().parent
        self.state_path = state_path or state_dir / "sync-state.json"
        self.device = device_id or self._load_device_id()
        self.state = self._load_state()
        self.last_diff: list[SyncEntry] = []
        self._entries: dict[str, SyncEntry] = {}

    # ------------------------------------------------------------ public API
    @property
    def available(self) -> bool:
        return self.bucket is not None

    def status_for(self, slug: str, take: Take) -> str:
        entry = self.state["uploads"].get(f"{slug}/{take.id}")
        if not entry:
            return "local"
        status = str(entry.get("status") or "local")
        if status == "uploaded" and entry.get("snapshot") != snapshot(take):
            return "modified"
        return status

    def share_take(self, slug: str, take_id: str) -> str:
        if self.bucket is None:
            raise SyncError(self.bucket_error or "Bucket no configurado")
        take = self.storage.get_take(slug, take_id)
        song = self.storage.get_song(slug)
        if take is None or song is None:
            raise SyncError(f"No existe {slug}/{take_id}")
        cache_key = f"{slug}/{take_id}"
        key = self._take_key(slug, take_id)
        entry = self.state["uploads"].setdefault(cache_key, {})
        entry.update(
            {"status": "uploading", "key": key, "error": ""},
        )
        self._save_state()
        try:
            with tempfile.TemporaryDirectory(prefix="tape-share-") as tmp:
                bundle = Path(tmp) / f"{take_id}.zip"
                export_take(self.storage, slug, take_id, bundle)
                self.bucket.put(key, bundle)
                size = bundle.stat().st_size
                index = self._read_own_index()
                index["device"] = self.device
                index["schema"] = 1
                index["updated"] = now_iso()
                item = {
                    "key": key,
                    "song": slug,
                    "song_title": song.title,
                    "take_id": take_id,
                    "label": take.label,
                    "duration": take.duration,
                    "size": size,
                    "snapshot": snapshot(take),
                    "uploaded": now_iso(),
                }
                takes = [
                    existing
                    for existing in index.get("takes", [])
                    if existing.get("key") != key
                ]
                takes.append(item)
                index["takes"] = takes
                index_path = Path(tmp) / "index.json"
                index_path.write_text(
                    json.dumps(index, indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )
                self.bucket.put(self._index_key(), index_path)
                entry.update(
                    {
                        "status": "uploaded",
                        "key": key,
                        "snapshot": snapshot(take),
                        "uploaded_at": now_iso(),
                        "size": size,
                        "error": "",
                    }
                )
                self._save_state()
                return "uploaded"
        except (BucketError, TransferError, OSError, ValueError) as exc:
            entry.update({"status": "failed", "error": str(exc)})
            self._save_state()
            raise SyncError(str(exc)) from exc

    def refresh(self) -> list[SyncEntry]:
        if self.bucket is None:
            raise SyncError(self.bucket_error or "Bucket no configurado")
        try:
            objects = {
                item.key: item for item in self.bucket.list(self.prefix)
            }
        except (BucketError, OSError) as exc:
            raise SyncError(str(exc)) from exc
        entries: list[SyncEntry] = []
        referenced: set[str] = set()
        for key in objects:
            if not key.endswith("/index.json"):
                continue
            if key == self._index_key():
                continue
            data = self._read_index(key)
            if data is None:
                continue
            device = str(data.get("device") or "?")
            for item in data.get("takes") or []:
                if not isinstance(item, dict):
                    continue
                take_key = str(item.get("key") or "")
                if not take_key or take_key in referenced:
                    continue
                obj = objects.get(take_key)
                if obj is None:
                    continue
                referenced.add(take_key)
                previous = self.state["remote"].get(take_key)
                if (
                    previous
                    and previous.get("etag") == obj.etag
                    and previous.get("size") == obj.size
                ):
                    continue
                entries.append(
                    SyncEntry(
                        key=take_key,
                        device=device,
                        song_slug=str(item.get("song") or ""),
                        song_title=str(item.get("song_title") or ""),
                        take_id=str(item.get("take_id") or ""),
                        label=str(item.get("label") or ""),
                        duration=float(item.get("duration") or 0.0),
                        size=int(item.get("size") or obj.size),
                        status="updated" if previous else "new",
                        etag=obj.etag,
                    )
                )
        entries.extend(self._orphans(objects, referenced))
        entries.sort(key=lambda item: (item.song_title, item.take_id, item.device))
        self.last_diff = entries
        self._entries = {entry.key: entry for entry in entries}
        self.state["last_refresh"] = now_iso()
        self._save_state()
        return entries

    def import_keys(self, keys: list[str]) -> ImportReport:
        if self.bucket is None:
            raise SyncError(self.bucket_error or "Bucket no configurado")
        if not keys:
            return ImportReport()
        if not self._entries:
            self.refresh()
        report = ImportReport()
        for key in keys:
            entry = self._entries.get(key)
            if entry is None:
                report.errors.append(f"{key}: no está en el diff")
                continue
            try:
                with tempfile.TemporaryDirectory(prefix="tape-import-") as tmp:
                    bundle = Path(tmp) / "bundle.zip"
                    self.bucket.get(key, bundle)
                    result = import_bundle(self.storage, bundle)
                report.added += len(result.added)
                report.skipped += len(result.skipped)
                report.renumbered += len(result.renumbered)
                self.state["remote"][key] = {
                    "etag": entry.etag,
                    "size": entry.size,
                    "imported_at": now_iso(),
                }
                self._save_state()
            except (BucketError, TransferError, OSError, ValueError) as exc:
                report.errors.append(f"{entry.take_id}: {exc}")
        self.last_diff = [item for item in self.last_diff if item.key not in keys]
        self._entries = {entry.key: entry for entry in self.last_diff}
        return report

    # ---------------------------------------------------------------- keys
    def _take_key(self, slug: str, take_id: str) -> str:
        return (
            f"{self.prefix}/devices/{self.device}/takes/{slug}/{take_id}.zip"
        )

    def _index_key(self) -> str:
        return f"{self.prefix}/devices/{self.device}/index.json"

    def _read_own_index(self) -> dict:
        data = self._read_index(self._index_key())
        return data or {"schema": 1, "device": self.device, "takes": []}

    def _read_index(self, key: str) -> dict | None:
        assert self.bucket is not None
        try:
            with tempfile.TemporaryDirectory(prefix="tape-index-") as tmp:
                path = Path(tmp) / "index.json"
                self.bucket.get(key, path)
                data = json.loads(path.read_text(encoding="utf-8"))
        except BucketError:
            return None
        except (OSError, json.JSONDecodeError) as exc:
            raise SyncError(f"Índice inválido {key}: {exc}") from exc
        if not isinstance(data, dict):
            raise SyncError(f"Índice inválido {key}")
        return data

    def _orphans(
        self, objects: dict, referenced: set[str]
    ) -> list[SyncEntry]:
        entries: list[SyncEntry] = []
        marker = f"{self.prefix}/devices/"
        own = f"{marker}{self.device}/"
        for key, obj in objects.items():
            if not key.startswith(marker) or key.startswith(own):
                continue
            if not key.endswith(".zip") or "/takes/" not in key:
                continue
            if key in referenced:
                continue
            parts = key.split("/")
            take_file = parts[-1]
            take_id = take_file.removesuffix(".zip")
            device = parts[3] if len(parts) > 4 else "?"
            song = parts[5] if len(parts) > 5 else ""
            previous = self.state["remote"].get(key)
            if (
                previous
                and previous.get("etag") == obj.etag
                and previous.get("size") == obj.size
            ):
                continue
            entries.append(
                SyncEntry(
                    key=key,
                    device=device,
                    song_slug=song,
                    song_title=song,
                    take_id=take_id,
                    label="",
                    duration=0.0,
                    size=obj.size,
                    status="updated" if previous else "new",
                    etag=obj.etag,
                )
            )
        return entries

    # ---------------------------------------------------------------- state
    def _load_device_id(self) -> str:
        env = os.environ.get("TAPE_DEVICE_ID")
        if env:
            return env
        path = config_path().parent / "device-id"
        if path.exists():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        value = uuid.uuid4().hex[:12]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value + "\n", encoding="utf-8")
        return value

    def _load_state(self) -> dict:
        state = {"version": 1, "device": self.device, "uploads": {}, "remote": {}}
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                data = {}
            if isinstance(data, dict):
                state.update(data)
        state["device"] = self.device
        state.setdefault("uploads", {})
        state.setdefault("remote", {})
        changed = False
        for entry in state["uploads"].values():
            if isinstance(entry, dict) and entry.get("status") == "uploading":
                entry["status"] = "failed"
                entry["error"] = "subida interrumpida"
                changed = True
        if changed:
            self._save_state(state)
        return state

    def _save_state(self, state: dict | None = None) -> None:
        data = state if state is not None else self.state
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, self.state_path)


def snapshot(take: Take) -> str:
    payload = json.dumps(
        take.to_dict(), sort_keys=True, ensure_ascii=False, separators=(",", ":")
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
