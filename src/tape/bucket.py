"""Provider-agnostic bucket abstraction for sharing takes."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


class BucketError(Exception):
    """The bucket is not configured or an operation failed."""


@dataclass(frozen=True)
class RemoteObject:
    key: str
    size: int
    etag: str = ""
    modified: str = ""


@runtime_checkable
class Bucket(Protocol):
    def list(self, prefix: str = "") -> list[RemoteObject]: ...

    def get(self, key: str, destination: Path) -> None: ...

    def put(self, key: str, source: Path) -> None: ...


class FolderBucket:
    """A bucket backed by a folder (Dropbox, iCloud, USB, NFS, ...)."""

    def __init__(self, root: Path | str):
        self.root = Path(root).expanduser()

    def list(self, prefix: str = "") -> list[RemoteObject]:
        base = self._resolve(prefix or ".")
        if not base.exists():
            return []
        objects: list[RemoteObject] = []
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(self.root).as_posix()
            if prefix and not relative.startswith(prefix.rstrip("/") + "/"):
                continue
            stat = path.stat()
            objects.append(
                RemoteObject(
                    key=relative,
                    size=stat.st_size,
                    etag=f"{stat.st_mtime_ns}-{stat.st_size}",
                    modified=str(int(stat.st_mtime)),
                )
            )
        objects.sort(key=lambda item: item.key)
        return objects

    def get(self, key: str, destination: Path) -> None:
        source = self._resolve(key)
        if not source.exists():
            raise BucketError(f"No existe {key}")
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)

    def put(self, key: str, source: Path) -> None:
        target = self._resolve(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        shutil.copyfile(source, tmp)
        tmp.replace(target)

    def _resolve(self, key: str) -> Path:
        target = (self.root / key).resolve()
        root = self.root.resolve()
        if root != target and root not in target.parents:
            raise BucketError(f"Ruta inválida: {key}")
        return target


def make_bucket(config) -> Bucket | None:
    backend = (config.bucket_backend or "").strip().lower()
    if not backend:
        return None
    if backend == "folder":
        if not config.bucket_name:
            raise BucketError("Falta TAPE_BUCKET_NAME para el backend folder")
        return FolderBucket(config.bucket_name)
    raise BucketError(
        f"Backend de bucket no disponible todavía: {config.bucket_backend}"
    )
