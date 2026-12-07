"""Main Textual application."""

from __future__ import annotations

import asyncio
import math
import os
import subprocess
import sys
import time
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Footer, Header, Input, Static, Tree

from ..analysis import analyze_wav, envelope_from_file, sparkline
from ..config import Config, load_config, save_config
from ..models import (
    Song,
    Take,
    format_date,
    format_db,
    format_duration,
    format_short_date,
)
from ..storage import Storage
from ..sync import SyncError, SyncService
from ..transfer import (
    TransferError,
    bundle_path,
    export_song,
    export_take,
    import_bundle,
)
from .modals import (
    ConfigModal,
    ConfirmModal,
    FilePickerModal,
    InputModal,
    RecordChoice,
    RecordModal,
    Region,
    RegionsModal,
)
from .overdub import OverdubPreviewScreen, OverdubResult
from .recording import RecordRequest, RecordingResult, RecordingScreen
from .sync_modal import SyncDiffModal


SYNC_BADGES = {
    "local": "local",
    "uploading": "↑",
    "uploaded": "✓",
    "modified": "✎",
    "failed": "!",
}

SYNC_LABELS = {
    "local": "solo local",
    "uploading": "subiendo",
    "uploaded": "subido",
    "modified": "modificado · re-subir con u",
    "failed": "error de subida",
}


class TapeTree(Tree, inherit_bindings=False):
    """Tree with the default bindings we need, freeing Shift+arrows for seek."""

    BINDINGS = [
        Binding("up", "cursor_up", "Arriba", show=False),
        Binding("down", "cursor_down", "Abajo", show=False),
        Binding("enter", "select_cursor", "Play", show=False),
        Binding("space", "toggle_node", "Expandir", show=False),
        Binding("shift+up", "cursor_previous_sibling", "", show=False),
        Binding("shift+down", "cursor_next_sibling", "", show=False),
    ]


class TapeApp(App):
    TITLE = "tape"
    CSS = """
    Screen { layout: vertical; }
    #device { height: 1; padding: 0 1; background: $panel; }
    #main { height: 1fr; }
    #left { width: 40%; border-right: solid $panel-lighten-2; }
    #right { width: 1fr; padding: 0 2; }
    #filter { display: none; height: 3; margin: 0 0 1 0; }
    #tree { height: 1fr; padding-left: 1; }
    #detail { height: auto; padding: 1 0; }
    #wave { height: auto; padding: 0; color: $success; }
    #transport { height: auto; padding: 1 0; color: $text-muted; }
    #status { height: 1; padding: 0 1; background: $panel; color: $text-muted; }
    ModalScreen { align: center middle; }
    .modal {
        width: 64; height: auto;
        border: round $panel-lighten-3; background: $surface;
        padding: 1 2;
    }
    .modal.wide { width: 72; }
    .modal.confirm { width: 52; }
    .row { height: auto; }
    .col { height: auto; width: 1fr; }
    .song-col { margin-right: 2; }
    #click-fields { height: auto; }
    .bpm-col { width: 12; margin-right: 2; }
    .sig-col { width: 12; margin-right: 2; }
    .countin-col { width: 18; }
    .modal.recording { width: 80; }
    .modal-title { text-style: bold; padding-bottom: 1; }
    .label { color: $text-muted; padding-top: 1; }
    .hint { color: $text-muted; padding-top: 1; }
    Input { border: round $panel-lighten-2; background: $surface; }
    Input:focus { border: round $panel-lighten-3; background: $surface; background-tint: transparent; }
    .modal Select { border: round $panel-lighten-2; }
    .modal Select > SelectCurrent {
        border: none !important; height: 1; padding: 0 1; background: transparent;
    }
    .modal Select:focus { border: round $panel-lighten-3; }
    .modal Select:focus > SelectCurrent {
        border: none !important; background-tint: transparent;
    }
    .modal Select > SelectOverlay { border: round $panel-lighten-2; }
    .buttons { height: auto; align-horizontal: right; padding-top: 1; }
    .modal Button {
        height: auto; min-width: 0; padding: 0 2;
        border: round $panel-lighten-2; background: transparent;
    }
    .modal Button:hover { background: transparent; border: round $panel-lighten-3; }
    .modal Button:focus { background: transparent; border: round $panel-lighten-3; text-style: bold; }
    .modal Button.-success { color: $text-success; }
    .buttons Button { margin-left: 1; }
    #click {
        width: auto; min-width: 0; padding: 0 2;
        content-align: left middle; text-align: left;
        background: transparent; border: round $panel-lighten-2; color: $text-muted;
    }
    #click:hover { background: transparent; border: round $panel-lighten-3; color: $text; }
    #click:focus { background: transparent; border: round $panel-lighten-3; color: $text; }
    #click.-on { color: $text-success; border: round $panel-lighten-3; }
    .regions, #devices {
        border: round $panel-lighten-2; background: transparent;
    }
    .regions:focus, #devices:focus { border: round $panel-lighten-3; }
    .regions > .option-list--option-highlighted,
    #devices > .option-list--option-highlighted {
        background: $panel-lighten-2; color: $text;
    }
    .regions:focus > .option-list--option-highlighted,
    #devices:focus > .option-list--option-highlighted {
        background: $panel-lighten-3; color: $text;
    }
    OptionList { height: auto; max-height: 12; }
    """

    BINDINGS = [
        Binding("enter", "toggle_play", "Play/Stop"),
        Binding("r", "record", "Grabar"),
        Binding("a", "analyze", "Analizar"),
        Binding("n", "rename", "Etiqueta"),
        Binding("d", "delete", "Borrar"),
        Binding("o", "open_folder", "Carpeta"),
        Binding("e", "export", "Exportar"),
        Binding("i", "import", "Importar"),
        Binding("u", "share", "Compartir"),
        Binding("g", "refresh_remote", "Remoto"),
        Binding("c", "config", "Config"),
        Binding("s", "filter", "Filtro"),
        Binding("f", "regions", "Regiones"),
        Binding("0", "clear_flags", "", show=False),
        Binding("1", "set_flag(1)", "", show=False),
        Binding("2", "set_flag(2)", "", show=False),
        Binding("3", "set_flag(3)", "", show=False),
        Binding("4", "set_flag(4)", "", show=False),
        Binding("5", "set_flag(5)", "", show=False),
        Binding("6", "set_flag(6)", "", show=False),
        Binding("7", "set_flag(7)", "", show=False),
        Binding("8", "set_flag(8)", "", show=False),
        Binding("9", "set_flag(9)", "", show=False),
        Binding("left", "seek_back", "−5 s"),
        Binding("right", "seek_fwd", "+5 s"),
        Binding("shift+left", "seek_back_30", "−30 s", show=False),
        Binding("shift+right", "seek_fwd_30", "+30 s", show=False),
        Binding("escape", "escape", "", show=False),
        Binding("q", "quit", "Salir"),
    ]

    def __init__(
        self,
        config: Config | None = None,
        storage: Storage | None = None,
        engine=None,
    ):
        super().__init__()
        self.config = config or load_config()
        self.storage = storage or Storage(self.config.storage_dir)
        if engine is None:
            from ..audio import make_engine

            engine = make_engine(self.config)
        self.engine = engine
        self._theme_ready = False
        self._apply_theme(self.config.theme)
        self._theme_ready = True
        self.filter_text = ""
        self._current_song: Song | None = None
        self._current_take: Take | None = None
        self._current_spark = ""
        self._spark_cache: dict[str, str] = {}
        self._loaded_key: tuple[str, str] | None = None
        self._last_key: tuple | None = None
        self._was_playing = False
        self._loop_label = ""
        self._device_polled = 0.0
        self._transfer_dir: Path | None = None
        self.sync = SyncService(self.storage, self.config)
        self.device = None

    # ------------------------------------------------------------- lifecycle
    def _apply_theme(self, name: str) -> None:
        try:
            self.theme = name
        except Exception:
            pass

    def watch_theme(self, theme: str) -> None:
        if not self._theme_ready or theme == self.config.theme:
            return
        self.config.theme = theme
        try:
            save_config(self.config)
        except OSError as exc:
            try:
                self._set_status(f"No se pudo guardar el tema: {exc}")
            except Exception:
                pass

    def compose(self) -> ComposeResult:
        yield Header(show_clock=False)
        with Horizontal(id="main"):
            with Vertical(id="left"):
                yield Static("", id="device")
                yield Input(placeholder="filtrar…", id="filter")
                yield TapeTree("Canciones", id="tree")
            with Vertical(id="right"):
                yield Static("", id="detail")
                yield Static("", id="wave")
                yield Static("", id="transport")
        yield Static("", id="status")
        yield Footer()

    def on_mount(self) -> None:
        self.storage.ensure()
        self.storage.clean_tmp()
        tree = self.query_one("#tree", TapeTree)
        tree.show_root = False
        tree.auto_expand = False
        self.refresh_tree()
        tree.focus()
        self._update_device()
        reason = getattr(self.engine, "fallback_reason", "")
        if self.device is None:
            self._set_status("Interfaz no disponible · c para configurar")
        elif reason and self.config.backend != "fake":
            self._set_status(f"Audio real no disponible: {reason} · c para configurar")
        else:
            self._set_status(
                "↑↓ mover · enter play · r grabar · c config · s filtro · q salir"
            )
        self.set_interval(0.25, self._tick)

    def on_unmount(self) -> None:
        try:
            self.engine.close()
        except Exception:
            pass

    # ------------------------------------------------------------- bindings
    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # Gray out "record" in the Footer while there is no usable interface.
        if action == "record":
            return self.device is not None
        return True

    # ------------------------------------------------------------- tree
    def _set_status(self, text: str) -> None:
        self.query_one("#status", Static).update(text)

    def _update_device(self) -> None:
        try:
            device = self.engine.find_device(self.config.device)
        except Exception:
            device = None
        self.device = device
        widget = self.query_one("#device", Static)
        fallback = bool(getattr(self.engine, "fallback_reason", ""))
        if device is not None and fallback:
            widget.update(f"[yellow]●[/yellow] {device.name} (sin audio real)")
        elif device is not None:
            widget.update(f"[green]●[/green] {device.name}")
        else:
            widget.update("[red]●[/red] sin dispositivo")

    def _matches(self, text: str) -> bool:
        return self.filter_text.lower() in text.lower()

    def refresh_tree(self, select_key: tuple | None = None) -> None:
        tree = self.query_one("#tree", TapeTree)
        previous = select_key or self._last_key
        tree.clear()
        first_song = None
        first_take = None
        for song in self.storage.list_songs():
            takes = self.storage.list_takes(song.slug)
            song_match = self._matches(f"{song.title} {song.slug}")
            if self.filter_text:
                visible = takes if song_match else [
                    take
                    for take in takes
                    if self._matches(f"{take.id} {take.label}")
                ]
                if not song_match and not visible:
                    continue
            else:
                visible = takes
            node = tree.root.add(
                f"{song.title}  ({len(takes)})",
                data=("song", song.slug),
                expand=True,
            )
            if first_song is None:
                first_song = node
            for take in visible:
                label = f"{take.id}  {format_duration(take.duration)}"
                if take.label:
                    label = f"{take.id}  {take.label}  {format_duration(take.duration)}"
                badge = SYNC_BADGES.get(
                    self.sync.status_for(song.slug, take), "local"
                )
                child = node.add(
                    f"{label}  · {badge}",
                    data=("take", song.slug, take.id),
                    allow_expand=False,
                )
                if first_take is None:
                    first_take = child
        tree.root.expand()
        for song_node in tree.root.children:
            song_node.expand()
        target = self._find_node(previous) or first_take or first_song
        if target is not None:
            self._show_node(target)
            self.call_after_refresh(self._focus_node, target)
        else:
            self._current_song = None
            self._current_take = None
            self._current_spark = ""
            self.query_one("#detail", Static).update("")
            self.query_one("#wave", Static).update("")
            self.query_one("#transport", Static).update("")

    def _focus_node(self, node) -> None:
        try:
            self.query_one("#tree", TapeTree).move_cursor(node)
        except Exception:
            pass

    def _find_node(self, key: tuple | None):
        if key is None:
            return None
        tree = self.query_one("#tree", TapeTree)
        for song_node in tree.root.children:
            if song_node.data == key:
                return song_node
            for take_node in song_node.children:
                if take_node.data == key:
                    return take_node
        return None

    def _node_key(self, node) -> tuple | None:
        return node.data if node is not None else None

    def _current_key(self) -> tuple | None:
        node = self.query_one("#tree", TapeTree).cursor_node
        return self._node_key(node)

    def _selected_song(self) -> Song | None:
        key = self._current_key()
        if not key:
            return None
        return self.storage.get_song(key[1])

    def _selected_take(self) -> Take | None:
        key = self._current_key()
        if not key or key[0] != "take":
            return None
        return self.storage.get_take(key[1], key[2])

    def on_tree_node_highlighted(self, event: Tree.NodeHighlighted) -> None:
        key = self._node_key(event.node)
        if key != self._last_key:
            if self.engine.player.playing:
                self.engine.player.stop()
                self.engine.player.seek(0)
            try:
                self.engine.player.clear_loop()
            except Exception:
                pass
            self._loop_label = ""
            self._loaded_key = None
            self._was_playing = False
            self._last_key = key
        self._show_node(event.node)

    def on_tree_node_selected(self, event: Tree.NodeSelected) -> None:
        self.action_toggle_play()

    # ------------------------------------------------------------- detail
    def _show_node(self, node) -> None:
        key = self._node_key(node)
        if not key:
            return
        if key[0] == "song":
            song = self.storage.get_song(key[1])
            if song is None:
                return
            takes = self.storage.list_takes(song.slug)
            self._current_song = song
            self._current_take = None
            self._current_spark = ""
            lines = [
                f"[b]{song.title}[/b]",
                f"{len(takes)} takes · {format_date(song.created)}",
            ]
            for take in takes:
                parts = [take.id]
                if take.label:
                    parts.append(take.label)
                parts.append(format_duration(take.duration))
                parts.append(format_short_date(take.created))
                lines.append(" · ".join(parts))
            self.query_one("#detail", Static).update("\n".join(lines))
            self.query_one("#wave", Static).update("")
            self.query_one("#transport", Static).update("")
        else:
            slug, take_id = key[1], key[2]
            song = self.storage.get_song(slug)
            take = self.storage.get_take(slug, take_id)
            if take is None:
                return
            self._current_song = song
            self._current_take = take
            self._current_spark = self._spark_for(take)
            title = song.title if song else slug
            lines = [
                f"[b]{title}[/b] / {take.id}",
                f"{format_duration(take.duration)} · {format_db(take.peak_db)}",
                f"{take.samplerate / 1000:.1f}k · {take.bit_depth}-bit · {take.channels}ch",
                f"{take.created[:10]}" + (f" · {take.device}" if take.device else ""),
            ]
            if take.label:
                lines.insert(1, f"[i]{take.label}[/i]")
            if take.flags:
                points = "   ".join(
                    f"{key} · {format_duration(value)}"
                    for key, value in sorted(take.flags.items())
                )
                lines.append(f"[dim]Puntos {points}[/dim]")
            if take.loop_of:
                lines.append(
                    f"[dim]overdub de {take.loop_of} · "
                    f"offset {format_duration(take.offset_ms / 1000)}[/dim]"
                )
            status = self.sync.status_for(slug, take)
            lines.append(f"[dim]remoto: {SYNC_LABELS.get(status, status)}[/dim]")
            if take.error:
                lines.append(f"[red]{take.error}[/red]")
            self.query_one("#detail", Static).update("\n".join(lines))
            self._render_wave()
            self._render_transport()

    def _spark_for(self, take: Take) -> str:
        path = self.storage.wav_path(self._current_song.slug if self._current_song else "", take.id)
        key = str(path)
        if key not in self._spark_cache:
            try:
                self._spark_cache[key] = sparkline(
                    envelope_from_file(path, buckets=48)
                )
            except Exception:
                self._spark_cache[key] = ""
        return self._spark_cache[key]

    def _take_key(self, take: Take | None) -> tuple[str, str] | None:
        if take is None or self._current_song is None:
            return None
        return (self._current_song.slug, take.id)

    def _render_wave(self) -> None:
        take = self._current_take
        wave = self.query_one("#wave", Static)
        if take is None or not self._current_spark:
            wave.update("")
            return
        position = 0.0
        if self._loaded_key == self._take_key(take):
            position = self.engine.player.position()
        width = len(self._current_spark)
        ratio = position / take.duration if take.duration else 0.0
        index = int(max(0.0, min(1.0, ratio)) * (width - 1))
        markers = [" "] * width
        for key, value in take.flags.items():
            flag_ratio = value / take.duration if take.duration else 0.0
            flag_index = int(max(0.0, min(1.0, flag_ratio)) * (width - 1))
            markers[flag_index] = key
        wave.update(
            self._current_spark
            + "\n"
            + "".join(markers).rstrip()
            + "\n"
            + " " * index
            + "▲"
        )

    def _render_transport(self) -> None:
        take = self._current_take
        transport = self.query_one("#transport", Static)
        if take is None:
            transport.update("")
            return
        loaded = self._loaded_key == self._take_key(take)
        position = self.engine.player.position() if loaded else 0.0
        duration = self.engine.player.duration if loaded else take.duration
        duration = duration or take.duration
        playing = bool(loaded and self.engine.player.playing)
        if self._loop_label:
            symbol = "⟲"
        else:
            symbol = "▶" if playing else "■"
        width = 24
        ratio = position / duration if duration else 0.0
        filled = int(max(0.0, min(1.0, ratio)) * width)
        bar = "█" * filled + "░" * (width - filled)
        line = f"{symbol} {format_duration(position)} / {format_duration(duration)}"
        if self._loop_label:
            line += f"   loop {self._loop_label}"
        transport.update(f"{line}\n{bar}")

    def _tick(self) -> None:
        # A timer that raises would take the whole app down with it.
        try:
            self._tick_playback()
        except Exception:
            pass
        try:
            self._tick_device()
        except Exception:
            pass

    def _tick_device(self) -> None:
        now = time.monotonic()
        if now - self._device_polled < 2.0:
            return
        self._device_polled = now
        rescan = getattr(self.engine, "rescan", None)
        if rescan is not None:
            try:
                rescan()
            except Exception:
                pass
        was_available = self.device is not None
        self._update_device()
        if (self.device is not None) != was_available:
            self.refresh_bindings()
            if self.device is None:
                self._set_status("Interfaz no disponible · c para configurar")

    def _tick_playback(self) -> None:
        if self._current_take is None:
            return
        player = self.engine.player
        if player.playing:
            self._was_playing = True
            self._render_transport()
            self._render_wave()
        elif self._was_playing:
            # Playback reached the end: close the stream and reset the playhead.
            self._was_playing = False
            player.stop()
            player.clear_loop()
            player.seek(0)
            self._loop_label = ""
            self._render_transport()
            self._render_wave()

    # ------------------------------------------------------------- playback
    def action_toggle_play(self) -> None:
        take = self._selected_take()
        if take is None or self._current_song is None:
            return
        key = (self._current_song.slug, take.id)
        player = self.engine.player
        if player.playing and self._loaded_key == key:
            player.stop()
            player.clear_loop()
            player.seek(0)
            self._loop_label = ""
            self._was_playing = False
            self._set_status(f"Detenido {take.id}")
        else:
            path = self.storage.wav_path(key[0], key[1])
            if not path.exists():
                self._set_status(f"Falta {path.name}")
                return
            try:
                player.load(path)
                player.play()
            except Exception as exc:
                self._set_status(f"No se pudo reproducir: {exc}")
                return
            self._loaded_key = key
            self._was_playing = True
            self._set_status(f"Reproduciendo {key[0]} / {take.id}")
        self._render_transport()
        self._render_wave()

    def _seek(self, delta: float) -> None:
        take = self._current_take
        if take is None or self._current_song is None:
            return
        key = (self._current_song.slug, take.id)
        path = self.storage.wav_path(*key)
        if not path.exists():
            return
        player = self.engine.player
        if self._loaded_key != key:
            try:
                player.load(path)
            except Exception as exc:
                self._set_status(f"No se pudo abrir: {exc}")
                return
            self._loaded_key = key
        player.seek(player.position() + delta)
        if player.playing:
            self._was_playing = True
        self._render_transport()
        self._render_wave()
        self._set_status(
            f"{take.id} · {format_duration(player.position())}"
        )

    def action_seek_back(self) -> None:
        self._seek(-5)

    def action_seek_fwd(self) -> None:
        self._seek(5)

    def action_seek_back_30(self) -> None:
        self._seek(-30)

    def action_seek_fwd_30(self) -> None:
        self._seek(30)

    # ------------------------------------------------------------- flags
    def _modals_open(self) -> bool:
        return len(self.screen_stack) > 1

    def _load_for_flags(self, key: tuple[str, str]):
        path = self.storage.wav_path(*key)
        if not path.exists():
            self._set_status(f"Falta {path.name}")
            return None
        player = self.engine.player
        if self._loaded_key != key:
            try:
                player.load(path)
            except Exception as exc:
                self._set_status(f"No se pudo abrir: {exc}")
                return None
            self._loaded_key = key
            self._was_playing = False
        return player

    def action_set_flag(self, number: int) -> None:
        if self._modals_open():
            return
        take = self._selected_take()
        key = self._take_key(take)
        if take is None or key is None:
            self._set_status("Seleccioná un take para marcar puntos")
            return
        player = self._load_for_flags(key)
        if player is None:
            return
        position = player.position()
        take.flags[str(int(number))] = round(position, 3)
        try:
            self.storage.update_take(key[0], take)
        except OSError as exc:
            self._set_status(f"No se pudo guardar el punto: {exc}")
            return
        self._current_take = take
        node = self.query_one("#tree", TapeTree).cursor_node
        if node is not None:
            self._show_node(node)
        self._set_status(f"Punto {number} · {format_duration(position)}")

    def action_clear_flags(self) -> None:
        if self._modals_open():
            return
        take = self._selected_take()
        key = self._take_key(take)
        if take is None or key is None:
            return
        take.flags = {}
        try:
            self.storage.update_take(key[0], take)
        except OSError as exc:
            self._set_status(f"No se pudieron borrar los puntos: {exc}")
            return
        self._current_take = take
        node = self.query_one("#tree", TapeTree).cursor_node
        if node is not None:
            self._show_node(node)
        self._set_status("Puntos borrados")

    def action_regions(self) -> None:
        if self._modals_open():
            return
        take = self._selected_take()
        if take is None:
            self._set_status("Seleccioná un take")
            return
        points = sorted(
            ((str(key), float(value)) for key, value in take.flags.items()),
            key=lambda item: item[1],
        )
        if len(points) < 2:
            self._set_status("Marcá al menos 2 puntos con 1–9")
            return
        regions: list[Region] = []
        for first in range(len(points)):
            for second in range(first + 1, len(points)):
                start_key, start = points[first]
                end_key, end = points[second]
                if end - start <= 0:
                    continue
                key = f"{start_key}→{end_key}"
                regions.append(
                    Region(
                        key=key,
                        start=start,
                        end=end,
                        name=take.regions.get(key, ""),
                    )
                )
        if not regions:
            self._set_status("Los puntos no forman regiones válidas")
            return
        song = self._current_song
        title = f"{song.title if song else ''} / {take.id}"
        self.push_screen(
            RegionsModal(title, points, regions, self._name_region),
            self._on_region,
        )

    def _name_region(self, key: str, name: str) -> None:
        take = self._selected_take()
        if take is None or self._current_song is None:
            return
        if name:
            take.regions[key] = name
        else:
            take.regions.pop(key, None)
        self.storage.update_take(self._current_song.slug, take)
        self._set_status(f"Región {key} · {name or 'sin nombre'}")

    def _on_region(self, region: Region | None) -> None:
        if region is None:
            return
        if region.overdub:
            self._start_overdub(region)
            return
        take = self._selected_take()
        key = self._take_key(take)
        if take is None or key is None:
            return
        player = self.engine.player
        try:
            if self._loaded_key != key:
                player.load(self.storage.wav_path(*key))
                self._loaded_key = key
            player.set_loop(region.start, region.end)
            player.seek(region.start)
            player.play()
        except Exception as exc:
            self._set_status(f"No se pudo loopear: {exc}")
            return
        self._loop_label = region.label
        self._was_playing = True
        self._set_status(
            f"Loop {region.label} · {format_duration(region.duration)}"
        )
        self._render_transport()
        self._render_wave()

    def _start_overdub(self, region: Region) -> None:
        if self.device is None:
            self._set_status("Interfaz no disponible · c para configurar")
            return
        take = self._selected_take()
        key = self._take_key(take)
        if take is None or key is None or self._current_song is None:
            return
        base_path = self.storage.wav_path(*key)
        if not base_path.exists():
            self._set_status(f"Falta {base_path.name}")
            return
        try:
            self.engine.player.stop()
            self.engine.player.clear_loop()
        except Exception:
            pass
        self._loop_label = ""
        self._was_playing = False
        take_id = self.storage.next_id(key[0])
        label = f"overdub {region.name}" if region.name else "overdub"
        request = RecordRequest(
            song_slug=key[0],
            song_title=self._current_song.title,
            take_id=take_id,
            label=label,
            path=self.storage.tmp_wav_path(key[0], take_id),
            samplerate=self.config.samplerate,
            channels=self.config.channels,
            bit_depth=self.config.bit_depth,
            device=self.device.name if self.device is not None else "",
            click=False,
            count_in=0,
            loop_path=base_path,
            loop_start=region.start,
            loop_end=region.end,
            loop_of=take.id,
            loop_label=region.label,
        )
        self.push_screen(
            RecordingScreen(self.engine, request, self.config.max_seconds),
            self._on_recording_done,
        )

    # ------------------------------------------------------------- recording
    def action_record(self) -> None:
        if self.device is None:
            self._set_status("Interfaz no disponible · c para configurar")
            return
        song = self._selected_song()
        if song is None:
            songs = self.storage.list_songs()
            if songs:
                song = songs[0]
            else:
                self.push_screen(
                    InputModal(
                        "Nueva canción",
                        placeholder="Título de la canción",
                    ),
                    self._create_song_and_record,
                )
                return
        self._open_record(song)

    def _create_song_and_record(self, title: str | None) -> None:
        if not title:
            return
        song = self.storage.create_song(title)
        self.refresh_tree(select_key=("song", song.slug))
        self._open_record(song)

    def _open_record(self, song: Song) -> None:
        songs = self.storage.list_songs()
        if song.slug not in {item.slug for item in songs}:
            songs.append(song)
        next_ids = {item.slug: self.storage.next_id(item.slug) for item in songs}
        self.push_screen(
            RecordModal(
                songs,
                song.slug,
                next_ids,
                click=self.config.metronome,
                bpm=self.config.bpm,
                beats=self.config.beats,
                beat_unit=self.config.beat_unit,
                count_in=self.config.count_in,
            ),
            self._on_record_choice,
        )

    def _on_record_choice(self, choice: RecordChoice | None) -> None:
        if choice is None:
            return
        # The interface may have been unplugged/replugged while the modal was
        # open: re-scan before opening the input stream.
        if hasattr(self.engine, "refresh"):
            try:
                self.engine.refresh()
            except Exception:
                pass
        self._update_device()
        if self.device is None:
            self._set_status("Interfaz no disponible · c para configurar")
            return
        if choice.new_title:
            song = self.storage.create_song(choice.new_title)
            self.refresh_tree(select_key=("song", song.slug))
        else:
            song = self.storage.get_song(choice.slug)
            if song is None:
                self._set_status("Canción no encontrada")
                return
        take_id = self.storage.next_id(choice.slug)
        device_name = self.device.name if self.device is not None else ""
        request = RecordRequest(
            song_slug=song.slug,
            song_title=song.title,
            take_id=take_id,
            label=choice.label,
            path=self.storage.tmp_wav_path(song.slug, take_id),
            samplerate=self.config.samplerate,
            channels=self.config.channels,
            bit_depth=self.config.bit_depth,
            device=device_name,
            bpm=choice.bpm,
            beats=choice.beats,
            beat_unit=choice.beat_unit,
            count_in=choice.count_in,
            click=choice.click,
        )
        click_settings = (
            choice.click,
            choice.bpm,
            choice.beats,
            choice.beat_unit,
            choice.count_in,
        )
        current_settings = (
            self.config.metronome,
            self.config.bpm,
            self.config.beats,
            self.config.beat_unit,
            self.config.count_in,
        )
        if click_settings != current_settings:
            self.config.metronome = choice.click
            self.config.bpm = choice.bpm
            self.config.beats = choice.beats
            self.config.beat_unit = choice.beat_unit
            self.config.count_in = choice.count_in
            try:
                save_config(self.config)
            except OSError:
                pass
        self.push_screen(
            RecordingScreen(self.engine, request, self.config.max_seconds),
            self._on_recording_done,
        )

    def _on_recording_done(self, result: RecordingResult | None) -> None:
        if result is None:
            self._set_status("Grabación descartada")
            self.refresh_tree()
            return
        request = result.request
        if request.loop_of:
            self.push_screen(
                OverdubPreviewScreen(self.engine, request, result.take),
                lambda choice: self._finish_overdub(result, choice),
            )
            return
        self._save_recording(request, result.take, request.path)

    def _finish_overdub(
        self, result: RecordingResult, choice: OverdubResult | None
    ) -> None:
        request = result.request
        if choice is None:
            try:
                request.path.unlink(missing_ok=True)
            except OSError:
                pass
            self._set_status("Overdub descartado")
            self.refresh_tree()
            return
        self._save_recording(request, choice.take, choice.mix_path)
        try:
            request.path.unlink(missing_ok=True)
        except OSError:
            pass

    def _save_recording(
        self, request: RecordRequest, take: Take, source: Path
    ) -> bool:
        final = self.storage.wav_path(request.song_slug, request.take_id)
        if final.exists():
            self._set_status(f"Error: {final.name} ya existe")
            return False
        try:
            os.replace(source, final)
        except OSError as exc:
            self._set_status(f"Error al guardar: {exc}")
            return False
        try:
            self.storage.save_take(request.song_slug, take)
        except OSError as exc:
            self._set_status(f"Error al guardar metadata: {exc}")
            return False
        self._spark_cache.pop(str(final), None)
        self.refresh_tree(
            select_key=("take", request.song_slug, request.take_id)
        )
        self._set_status(
            f"Guardado {request.song_title} / {request.take_id} · "
            f"{format_duration(take.duration)} · {format_db(take.peak_db)}"
        )
        return True

    # ------------------------------------------------------------- actions
    def action_analyze(self) -> None:
        take = self._selected_take()
        if take is None or self._current_song is None:
            self._set_status("Seleccioná un take")
            return
        path = self.storage.wav_path(self._current_song.slug, take.id)
        if not path.exists():
            self._set_status(f"Falta {path.name}")
            return
        try:
            analysis = analyze_wav(path)
        except Exception as exc:
            self._set_status(f"Error al analizar: {exc}")
            return
        take.duration = analysis.duration
        take.samplerate = analysis.samplerate
        take.channels = analysis.channels
        take.bit_depth = analysis.bit_depth
        take.peak_db = analysis.peak_db if math.isfinite(analysis.peak_db) else None
        take.mean_db = analysis.mean_db if math.isfinite(analysis.mean_db) else None
        self.storage.update_take(self._current_song.slug, take)
        self._spark_cache.pop(str(path), None)
        node = self.query_one("#tree", TapeTree).cursor_node
        if node is not None:
            self._show_node(node)
        self._set_status(
            f"{take.id} · {format_duration(take.duration)} · "
            f"peak {format_db(take.peak_db)} · mean {format_db(take.mean_db)}"
        )

    def action_rename(self) -> None:
        key = self._current_key()
        if not key:
            return
        if key[0] == "take":
            take = self.storage.get_take(key[1], key[2])
            if take is None:
                return
            self.push_screen(
                InputModal(f"Etiqueta · {take.id}", take.label, "opcional"),
                lambda value: self._set_label(key[1], key[2], value),
            )
        else:
            song = self.storage.get_song(key[1])
            if song is None:
                return
            self.push_screen(
                InputModal(f"Título · {song.slug}", song.title),
                lambda value: self._set_title(key[1], value),
            )

    def _set_label(self, slug: str, take_id: str, value: str | None) -> None:
        if value is None:
            return
        self.storage.update_take_label(slug, take_id, value)
        self.refresh_tree(select_key=("take", slug, take_id))
        self._set_status(f"Etiqueta actualizada · {take_id}")

    def _set_title(self, slug: str, value: str | None) -> None:
        if value is None or not value.strip():
            return
        self.storage.update_song_title(slug, value)
        self.refresh_tree(select_key=("song", slug))
        self._set_status(f"Título actualizado · {value.strip()}")

    def action_delete(self) -> None:
        key = self._current_key()
        if not key:
            return
        if key[0] == "take":
            take = self.storage.get_take(key[1], key[2])
            if take is None:
                return
            self.push_screen(
                ConfirmModal(f"¿Borrar {key[1]} / {take.id}?"),
                lambda confirmed: self._delete_take(key[1], key[2], confirmed),
            )
        else:
            song = self.storage.get_song(key[1])
            if song is None:
                return
            count = len(self.storage.list_takes(key[1]))
            self.push_screen(
                ConfirmModal(
                    f"¿Borrar «{song.title}» y sus {count} takes?"
                ),
                lambda confirmed: self._delete_song(key[1], confirmed),
            )

    def _stop_if_loaded(self, slug: str, take_id: str | None = None) -> None:
        if not self.engine.player.playing or self._loaded_key is None:
            return
        loaded_slug, loaded_take = self._loaded_key
        if loaded_slug != slug:
            return
        if take_id is not None and loaded_take != take_id:
            return
        self.engine.player.stop()
        self.engine.player.seek(0)
        self._loaded_key = None
        self._was_playing = False

    def _delete_take(self, slug: str, take_id: str, confirmed: bool | None) -> None:
        if not confirmed:
            return
        self._stop_if_loaded(slug, take_id)
        self.storage.delete_take(slug, take_id)
        self.refresh_tree()
        self._set_status(f"Borrado {slug} / {take_id}")

    def _delete_song(self, slug: str, confirmed: bool | None) -> None:
        if not confirmed:
            return
        self._stop_if_loaded(slug)
        self.storage.delete_song(slug)
        self.refresh_tree()
        self._set_status(f"Borrada la canción {slug}")

    def action_export(self) -> None:
        key = self._current_key()
        if not key:
            return
        slug = key[1]
        take_id = key[2] if key[0] == "take" else None
        name = f"{slug}-{take_id}" if take_id else slug
        name = f"{name}-{time.strftime('%Y%m%d')}"
        default = self.storage.root / "exports" / f"{name}.zip"
        self.push_screen(
            InputModal(
                "Exportar",
                str(default),
                "ruta del .zip (una canción o un take según la selección)",
            ),
            lambda value: self._export(slug, take_id, value),
        )

    def _export(self, slug: str, take_id: str | None, value: str | None) -> None:
        if value is None or not value.strip():
            return
        target = bundle_path(value.strip())
        if target.exists():
            self.push_screen(
                ConfirmModal(f"¿Sobrescribir {target.name}?"),
                lambda confirmed: self._write_bundle(slug, take_id, target)
                if confirmed
                else None,
            )
            return
        self._write_bundle(slug, take_id, target)

    def _write_bundle(self, slug: str, take_id: str | None, target: Path) -> None:
        try:
            if take_id is None:
                path = export_song(self.storage, slug, target)
            else:
                path = export_take(self.storage, slug, take_id, target)
        except (TransferError, OSError) as exc:
            self._set_status(f"No se pudo exportar: {exc}")
            return
        self._transfer_dir = path.parent
        self._set_status(f"Exportado {path}")

    def action_import(self) -> None:
        start = self._transfer_dir or (Path.home() / "Downloads")
        if not start.exists():
            start = self.storage.root / "exports"
        if not start.exists():
            start = Path.home()
        self.push_screen(
            FilePickerModal(start, title="Importar .zip"),
            self._import,
        )

    def _import(self, value: Path | str | None) -> None:
        if value is None:
            return
        source = str(value).strip()
        if not source:
            return
        try:
            result = import_bundle(self.storage, source)
        except (TransferError, OSError) as exc:
            self._set_status(f"No se pudo importar: {exc}")
            return
        self._transfer_dir = Path(source).expanduser().parent
        if result.added:
            self.refresh_tree(select_key=("take", result.song.slug, result.added[0]))
        else:
            self.refresh_tree(select_key=("song", result.song.slug))
        self._set_status(f"Importado · {result.summary}")

    async def action_share(self) -> None:
        key = self._current_key()
        if not key or key[0] != "take":
            self._set_status("Seleccioná un take para compartir")
            return
        if not self.sync.available:
            self._set_status(
                self.sync.bucket_error
                or "Bucket no configurado · revisá [bucket]"
            )
            return
        slug, take_id = key[1], key[2]
        self._set_status(f"Subiendo {take_id}…")
        try:
            await asyncio.to_thread(self.sync.share_take, slug, take_id)
        except SyncError as exc:
            self._set_status(f"No se pudo compartir: {exc}")
            self.refresh_tree(select_key=key)
            return
        self.refresh_tree(select_key=key)
        self._set_status(f"Compartido {take_id}")

    async def action_refresh_remote(self) -> None:
        if not self.sync.available:
            self._set_status(
                self.sync.bucket_error
                or "Bucket no configurado · revisá [bucket]"
            )
            return
        self._set_status("Consultando bucket…")
        try:
            entries = await asyncio.to_thread(self.sync.refresh)
        except SyncError as exc:
            self._set_status(f"No se pudo consultar el bucket: {exc}")
            return
        if not entries:
            self._set_status("Sin takes nuevos en el bucket")
            return
        count = len(entries)
        suffix = "s" if count != 1 else ""
        self._set_status(f"{count} take{suffix} remoto{suffix}")
        self.push_screen(SyncDiffModal(entries), self._on_remote_import)

    async def _on_remote_import(self, keys: list[str] | None) -> None:
        if not keys:
            return
        self._set_status(f"Importando {len(keys)} take(s)…")
        try:
            report = await asyncio.to_thread(self.sync.import_keys, keys)
        except SyncError as exc:
            self._set_status(f"No se pudo importar: {exc}")
            return
        self.refresh_tree()
        message = f"Remoto · {report.summary}"
        if report.errors:
            message += f" · {report.errors[0]}"
        self._set_status(message)
    def action_open_folder(self) -> None:
        key = self._current_key()
        if not key:
            return
        folder = self.storage.song_dir(key[1])
        if not folder.exists():
            return
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["open", str(folder)])
            elif os.name == "nt":
                os.startfile(str(folder))  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", str(folder)])
            self._set_status(f"Abriendo {folder}")
        except Exception as exc:
            self._set_status(f"No se pudo abrir la carpeta: {exc}")

    def action_config(self) -> None:
        if hasattr(self.engine, "refresh"):
            try:
                self.engine.refresh()
            except Exception:
                pass
        try:
            devices = self.engine.list_devices()
        except Exception as exc:
            devices = []
            self._set_status(f"No se pudieron listar las interfaces: {exc}")
        self.push_screen(
            ConfigModal(devices, self.config.device),
            self._on_config,
        )

    def _on_config(self, device_name: str | None) -> None:
        if device_name is None:
            return
        self.config.device = device_name
        save_config(self.config)
        if hasattr(self.engine, "set_device"):
            try:
                self.engine.set_device(device_name)
            except Exception:
                pass
        self._update_device()
        self._set_status(f"Interfaz: {device_name}")

    def action_filter(self) -> None:
        field = self.query_one("#filter", Input)
        if field.display:
            field.value = ""
            self.filter_text = ""
            field.display = False
            self.query_one("#tree", TapeTree).focus()
            self.refresh_tree()
        else:
            field.display = True
            field.focus()

    def on_input_changed(self, event: Input.Changed) -> None:
        if event.input.id != "filter":
            return
        self.filter_text = event.value.strip()
        self.refresh_tree()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id != "filter":
            return
        event.input.display = False
        self.query_one("#tree", TapeTree).focus()

    def action_escape(self) -> None:
        field = self.query_one("#filter", Input)
        if field.display:
            field.value = ""
            self.filter_text = ""
            field.display = False
            self.query_one("#tree", TapeTree).focus()
            self.refresh_tree()

    def action_quit(self) -> None:
        self.exit()
