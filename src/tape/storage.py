"""Filesystem storage for songs and takes."""

from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path

from send2trash import send2trash

from .models import Song, Take, next_take_id, now_iso, slugify

TAKE_FILE_RE = re.compile(r"^(take-\d+)\.(wav|json)$")


class Storage:
    def __init__(self, root: Path | str):
        self.root = Path(root).expanduser()
        self.takes_dir = self.root / "takes"

    # ------------------------------------------------------------------ paths
    def ensure(self) -> None:
        self.takes_dir.mkdir(parents=True, exist_ok=True)

    def song_dir(self, slug: str) -> Path:
        return self.takes_dir / slug

    def song_json(self, slug: str) -> Path:
        return self.song_dir(slug) / "song.json"

    def wav_path(self, slug: str, take_id: str) -> Path:
        return self.song_dir(slug) / f"{take_id}.wav"

    def take_json(self, slug: str, take_id: str) -> Path:
        return self.song_dir(slug) / f"{take_id}.json"

    def tmp_wav_path(self, slug: str, take_id: str) -> Path:
        return self.song_dir(slug) / f"{take_id}.tmp.wav"

    # ------------------------------------------------------------------ songs
    def list_songs(self) -> list[Song]:
        songs: list[Song] = []
        if not self.takes_dir.exists():
            return songs
        for folder in self.takes_dir.iterdir():
            if not folder.is_dir():
                continue
            data = self.song_json(folder.name)
            if not data.exists():
                continue
            try:
                songs.append(Song.from_dict(self._read_json(data)))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        songs.sort(key=lambda song: song.created, reverse=True)
        return songs

    def get_song(self, slug: str) -> Song | None:
        path = self.song_json(slug)
        if not path.exists():
            return None
        try:
            return Song.from_dict(self._read_json(path))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def create_song(self, title: str, slug: str | None = None) -> Song:
        self.ensure()
        base = slug or slugify(title)
        candidate = base
        index = 2
        while self.song_dir(candidate).exists():
            candidate = f"{base}-{index}"
            index += 1
        song = Song(slug=candidate, title=title.strip() or candidate, created=now_iso())
        self.song_dir(candidate).mkdir(parents=True, exist_ok=True)
        self.save_song(song)
        return song

    def save_song(self, song: Song) -> None:
        self.song_dir(song.slug).mkdir(parents=True, exist_ok=True)
        self._write_json(self.song_json(song.slug), song.to_dict())

    def update_song_title(self, slug: str, title: str) -> Song:
        song = self.get_song(slug)
        if song is None:
            raise FileNotFoundError(slug)
        song.title = title.strip() or song.title
        self.save_song(song)
        return song

    def delete_song(self, slug: str) -> None:
        folder = self.song_dir(slug)
        if folder.exists():
            self._trash_or_remove(folder)

    # ------------------------------------------------------------------ takes
    def take_ids(self, slug: str) -> list[str]:
        folder = self.song_dir(slug)
        if not folder.exists():
            return []
        ids: set[str] = set()
        for entry in folder.iterdir():
            match = TAKE_FILE_RE.match(entry.name)
            if match:
                ids.add(match.group(1))
        return sorted(ids)

    def next_id(self, slug: str) -> str:
        return next_take_id(self.take_ids(slug))

    def list_takes(self, slug: str) -> list[Take]:
        takes: list[Take] = []
        for take_id in self.take_ids(slug):
            take = self.get_take(slug, take_id)
            if take is not None:
                takes.append(take)
        takes.sort(key=lambda take: take.id)
        return takes

    def get_take(self, slug: str, take_id: str) -> Take | None:
        path = self.take_json(slug, take_id)
        if not path.exists():
            return None
        try:
            return Take.from_dict(self._read_json(path))
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def save_take(self, slug: str, take: Take, overwrite: bool = False) -> None:
        path = self.take_json(slug, take.id)
        if path.exists() and not overwrite:
            raise FileExistsError(path)
        self.song_dir(slug).mkdir(parents=True, exist_ok=True)
        self._write_json(path, take.to_dict())

    def update_take(self, slug: str, take: Take) -> None:
        self.save_take(slug, take, overwrite=True)

    def update_take_label(self, slug: str, take_id: str, label: str) -> Take:
        take = self.get_take(slug, take_id)
        if take is None:
            raise FileNotFoundError(f"{slug}/{take_id}")
        take.label = label.strip()
        self.update_take(slug, take)
        return take

    def delete_take(self, slug: str, take_id: str) -> None:
        paths = [self.wav_path(slug, take_id), self.take_json(slug, take_id)]
        self._trash_or_remove(*paths)

    def all_takes(self) -> list[tuple[Song, Take]]:
        result: list[tuple[Song, Take]] = []
        for song in self.list_songs():
            for take in self.list_takes(song.slug):
                result.append((song, take))
        return result

    # ------------------------------------------------------------------ misc
    def clean_tmp(self) -> int:
        """Remove orphan temporary files from interrupted recordings."""
        removed = 0
        if not self.takes_dir.exists():
            return removed
        for path in self.takes_dir.rglob("*"):
            if not path.is_file() or ".tmp" not in path.name:
                continue
            try:
                path.unlink()
                removed += 1
            except OSError:
                pass
        return removed

    def total_duration(self, slug: str) -> float:
        return sum(take.duration for take in self.list_takes(slug))

    # ------------------------------------------------------------------ json
    @staticmethod
    def _read_json(path: Path) -> dict:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    @staticmethod
    def _write_json(path: Path, data: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        os.replace(tmp, path)

    @staticmethod
    def _trash_or_remove(*paths: Path) -> None:
        for path in paths:
            if not path.exists():
                continue
            try:
                send2trash(str(path))
            except Exception:
                if path.is_dir():
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    try:
                        path.unlink()
                    except OSError:
                        pass
