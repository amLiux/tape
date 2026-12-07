"""Modal screens: record, config, confirm, text input."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, OptionList, Select, Static
from textual.widgets.option_list import Option

from ..audio.base import Device
from ..models import Song, format_duration


NEW_SONG = "__new__"
NEW_SONG_LABEL = "＋ Nueva canción"
SIGNATURES = ("4/4", "3/4", "2/4", "6/8", "4/8", "12/8")


@dataclass
class RecordChoice:
    slug: str
    label: str = ""
    new_title: str = ""
    click: bool = False
    bpm: float = 120.0
    beats: int = 4
    beat_unit: int = 4
    count_in: int = 1


class ConfirmModal(ModalScreen[bool]):
    BINDINGS = [
        Binding("y", "yes", "Sí", show=False),
        Binding("n", "no", "No", show=False),
        Binding("escape", "no", "Cancelar", show=False),
    ]

    def __init__(self, message: str):
        super().__init__()
        self.message = message

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal confirm"):
            yield Static(self.message, classes="modal-title")
            with Horizontal(classes="buttons"):
                yield Button("No", id="no", flat=True)
                yield Button("Sí", id="yes", variant="error", flat=True)

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "yes")


class InputModal(ModalScreen[str | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancelar", show=False)]

    def __init__(self, title: str, value: str = "", placeholder: str = ""):
        super().__init__()
        self.title_text = title
        self.value = value
        self.placeholder = placeholder

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal"):
            yield Static(self.title_text, classes="modal-title")
            yield Input(value=self.value, placeholder=self.placeholder, id="value")
            with Horizontal(classes="buttons"):
                yield Button("Guardar", id="ok", variant="success")
                yield Button("Cancelar", id="cancel")

    def on_mount(self) -> None:
        field = self.query_one("#value", Input)
        field.focus()
        field.cursor_position = len(field.value)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_submit(self) -> None:
        self.dismiss(self.query_one("#value", Input).value)

    def on_input_submitted(self) -> None:
        self.action_submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.action_submit()
        else:
            self.dismiss(None)


class FilePickerModal(ModalScreen[Path | None]):
    """Pick a .zip file with a small keyboard-driven browser."""

    BINDINGS = [Binding("escape", "cancel", "Cancelar", show=False)]

    def __init__(
        self,
        start: Path | str | None = None,
        suffix: str = ".zip",
        title: str = "Importar",
    ):
        super().__init__()
        folder = Path(start).expanduser() if start else Path.home()
        if folder.is_file():
            folder = folder.parent
        self.current = folder
        self.suffix = suffix.lower()
        self.title_text = title

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal wide"):
            yield Static(self.title_text, classes="modal-title")
            yield Static("", id="path", classes="label")
            yield OptionList(id="files", classes="regions")
            yield Static(
                "↑↓ elegir · enter abrir carpeta / importar · esc cerrar",
                classes="hint",
            )

    def on_mount(self) -> None:
        self._load(self.current)

    def _load(self, folder: Path) -> None:
        self.current = folder
        self.query_one("#path", Static).update(str(folder))
        try:
            items = sorted(
                folder.iterdir(),
                key=lambda item: (not item.is_dir(), item.name.lower()),
            )
        except OSError:
            items = []

        entries: list[tuple[str, Path, bool]] = []
        if folder.parent != folder:
            entries.append(("..", folder.parent, True))
        files: list[tuple[str, Path, bool]] = []
        for item in items:
            if item.name.startswith("."):
                continue
            try:
                if item.is_dir():
                    entries.append((f"{item.name}/", item, True))
                elif item.suffix.lower() == self.suffix:
                    files.append((item.name, item, False))
            except OSError:
                continue
        entries.extend(files)

        options = self.query_one("#files", OptionList)
        options.clear_options()
        if not entries:
            options.add_option(
                Option(f"(sin archivos {self.suffix})", id="__empty__", disabled=True)
            )
        else:
            options.add_options(
                [Option(label, id=str(path)) for label, path, _ in entries]
            )
            first_file = next(
                (index for index, (_, _, is_dir) in enumerate(entries) if not is_dir),
                0,
            )
            options.highlighted = first_file
        options.focus()

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        if event.option.id is None or event.option.id == "__empty__":
            return
        path = Path(event.option.id)
        if path.is_dir():
            self._load(path)
        elif path.suffix.lower() == self.suffix:
            self.dismiss(path)

    def action_cancel(self) -> None:
        self.dismiss(None)


class RecordModal(ModalScreen[RecordChoice | None]):
    BINDINGS = [Binding("escape", "cancel", "Cancelar", show=False)]

    def __init__(
        self,
        songs: list[Song],
        default_slug: str,
        next_ids: dict[str, str],
        click: bool = False,
        bpm: float = 120.0,
        beats: int = 4,
        beat_unit: int = 4,
        count_in: int = 1,
    ):
        super().__init__()
        self.songs = songs
        self.default_slug = default_slug
        self.next_ids = next_ids
        self.click = click
        self.bpm = float(bpm)
        self.beats = int(beats)
        self.beat_unit = int(beat_unit)
        self.count_in = int(count_in)
        self._click_on = bool(click)

    def compose(self) -> ComposeResult:
        options = [(NEW_SONG_LABEL, NEW_SONG)]
        options += [(song.title, song.slug) for song in self.songs]
        signature = f"{self.beats}/{self.beat_unit}"
        if signature not in SIGNATURES:
            signature = "4/4"
        with Vertical(classes="modal"):
            yield Static("Nueva grabación", classes="modal-title")
            with Horizontal(classes="row"):
                with Vertical(classes="col song-col"):
                    yield Static("Canción", classes="label")
                    yield Select(
                        options, value=self.default_slug, id="song", allow_blank=False
                    )
                    yield Input(placeholder="Título de la canción nueva", id="new-title")
                with Vertical(classes="col"):
                    yield Static("Etiqueta", classes="label")
                    yield Input(placeholder="opcional", id="label")
            yield Static(
                f"Take  {self.next_ids.get(self.default_slug, 'auto')}",
                id="take-preview",
                classes="label",
            )
            yield Button(
                self._click_label(),
                id="click",
                flat=True,
                compact=True,
                tooltip="Click: prender / apagar",
            )
            with Horizontal(id="click-fields", classes="row"):
                with Vertical(classes="col bpm-col"):
                    yield Static("BPM (negra)", classes="label")
                    yield Input(f"{self.bpm:g}", id="bpm", type="number")
                with Vertical(classes="col sig-col"):
                    yield Static("Compás", classes="label")
                    yield Select(
                        [(item, item) for item in SIGNATURES],
                        value=signature,
                        id="signature",
                        allow_blank=False,
                    )
                with Vertical(classes="col countin-col"):
                    yield Static("Count-in", classes="label")
                    yield Select(
                        [
                            ("sin entrada", "0"),
                            ("1 compás", "1"),
                            ("2 compases", "2"),
                            ("3 compases", "3"),
                        ],
                        value=str(min(3, max(0, self.count_in))),
                        id="countin",
                        allow_blank=False,
                    )
            yield Static("44.1 kHz · 24-bit · estéreo", classes="label")
            with Horizontal(classes="buttons"):
                yield Button("Grabar", id="ok", variant="success", flat=True)
                yield Button("Cancelar", id="cancel", flat=True)

    def _click_label(self) -> str:
        return "Click: on" if self._click_on else "Click: off"

    def on_mount(self) -> None:
        self.query_one("#new-title", Input).display = False
        self._set_click(self._click_on)
        self.query_one("#label", Input).focus()

    def _set_click(self, value: bool) -> None:
        self._click_on = bool(value)
        button = self.query_one("#click", Button)
        button.label = self._click_label()
        button.set_class(self._click_on, "-on")
        self._toggle_click_options(self._click_on)

    def _toggle_click_options(self, show: bool) -> None:
        self.query_one("#click-fields").display = show

    def toggle_click(self) -> None:
        self._set_click(not self._click_on)

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id != "song":
            return
        slug = event.value
        if not isinstance(slug, str):
            return
        is_new = slug == NEW_SONG
        title_input = self.query_one("#new-title", Input)
        title_input.display = is_new
        if is_new:
            title_input.focus()
            self.query_one("#take-preview", Static).update("Take  take-001")
        else:
            self.query_one("#take-preview", Static).update(
                f"Take  {self.next_ids.get(slug, 'auto')}"
            )

    def action_cancel(self) -> None:
        self.dismiss(None)

    def _click_settings(self) -> tuple[bool, float, int, int, int]:
        click = self._click_on
        bpm = self.bpm
        beats = self.beats
        beat_unit = self.beat_unit
        count_in = self.count_in
        if click:
            raw = self.query_one("#bpm", Input).value.strip().replace(",", ".")
            try:
                bpm = min(300.0, max(30.0, float(raw)))
            except ValueError:
                bpm = self.bpm
            signature = self.query_one("#signature", Select).value
            if isinstance(signature, str) and "/" in signature:
                left, right = signature.split("/", 1)
                try:
                    beats, beat_unit = int(left), int(right)
                except ValueError:
                    pass
            raw_count = self.query_one("#countin", Select).value
            try:
                count_in = min(3, max(0, int(str(raw_count))))
            except ValueError:
                count_in = self.count_in
        return click, bpm, beats, beat_unit, count_in

    def action_submit(self) -> None:
        select = self.query_one("#song", Select)
        slug = select.value
        if not isinstance(slug, str):
            return
        label = self.query_one("#label", Input).value.strip()
        click, bpm, beats, beat_unit, count_in = self._click_settings()
        if slug == NEW_SONG:
            title = self.query_one("#new-title", Input).value.strip()
            if not title:
                return
            self.dismiss(
                RecordChoice(
                    slug="",
                    label=label,
                    new_title=title,
                    click=click,
                    bpm=bpm,
                    beats=beats,
                    beat_unit=beat_unit,
                    count_in=count_in,
                )
            )
            return
        self.dismiss(
            RecordChoice(
                slug=slug,
                label=label,
                click=click,
                bpm=bpm,
                beats=beats,
                beat_unit=beat_unit,
                count_in=count_in,
            )
        )

    def on_input_submitted(self) -> None:
        self.action_submit()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "click":
            self.toggle_click()
        elif event.button.id == "ok":
            self.action_submit()
        else:
            self.dismiss(None)


class ConfigModal(ModalScreen[str | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cancelar", show=False),
        Binding("enter", "select", "Seleccionar", show=False),
    ]

    def __init__(self, devices: list[Device], current: str = ""):
        super().__init__()
        self.devices = devices
        self.current = current

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal wide"):
            yield Static("Interfaz de audio", classes="modal-title")
            if self.devices:
                yield OptionList(
                    *[Option(device.name, id=str(device.index)) for device in self.devices],
                    id="devices",
                )
            else:
                yield Static("No hay dispositivos de entrada.", classes="label")
            yield Static(
                f"Actual: {self.current or 'sistema'}", id="current-device", classes="label"
            )
            with Horizontal(classes="buttons"):
                yield Button("Seleccionar", id="ok", variant="success")
                yield Button("Cancelar", id="cancel")

    def on_mount(self) -> None:
        options = next(iter(self.query(OptionList)), None)
        if options is None:
            return
        options.focus()
        highlighted = 0
        needle = self.current.lower()
        for index, device in enumerate(self.devices):
            if needle and needle in device.name.lower():
                highlighted = index
                break
        options.highlighted = highlighted

    def _selected(self) -> Device | None:
        if not self.devices:
            return None
        options = next(iter(self.query(OptionList)), None)
        if options is None:
            return None
        index = options.highlighted
        if index is None or index < 0 or index >= len(self.devices):
            return None
        return self.devices[index]

    def action_select(self) -> None:
        device = self._selected()
        if device is not None:
            self.dismiss(device.name)

    def action_cancel(self) -> None:
        self.dismiss(None)

    def on_option_list_option_selected(self) -> None:
        self.action_select()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "ok":
            self.action_select()
        else:
            self.dismiss(None)


@dataclass
class Region:
    key: str
    start: float
    end: float
    name: str = ""
    overdub: bool = False

    @property
    def label(self) -> str:
        return f"{self.name} ({self.key})" if self.name else self.key

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class RegionsModal(ModalScreen[Region | None]):
    BINDINGS = [
        Binding("n", "name", "Nombrar", show=False),
        Binding("o", "overdub", "Overdub", show=False),
        Binding("escape", "cancel", "Cancelar", show=False),
    ]

    def __init__(
        self,
        title: str,
        points: list[tuple[str, float]],
        regions: list[Region],
        on_name: Callable[[str, str], None] | None = None,
    ):
        super().__init__()
        self.title_text = title
        self.points = points
        self.regions = regions
        self.on_name = on_name

    @staticmethod
    def _prompt(region: Region) -> str:
        return f"{region.label}   {format_duration(region.duration)}"

    def compose(self) -> ComposeResult:
        points = "   ".join(
            f"{key} · {format_duration(value)}" for key, value in self.points
        )
        with Vertical(classes="modal wide"):
            yield Static(f"Regiones · {self.title_text}", classes="modal-title")
            yield Static(f"Puntos: {points}", classes="label")
            if self.regions:
                yield OptionList(
                    *[
                        Option(self._prompt(region), id=str(index))
                        for index, region in enumerate(self.regions)
                    ],
                    id="regions",
                    classes="regions",
                )
            else:
                yield Static("Marcá al menos 2 puntos con 1–9.", classes="label")
            yield Static(
                "↑↓ elegir · enter loop · o overdub · n nombrar · esc cerrar",
                classes="hint",
            )

    def on_mount(self) -> None:
        options = next(iter(self.query(OptionList)), None)
        if options is not None:
            options.focus()

    def action_name(self) -> None:
        if not self.regions:
            return
        options = self.query_one("#regions", OptionList)
        index = options.highlighted
        if index is None or not 0 <= index < len(self.regions):
            return
        region = self.regions[index]
        self.app.push_screen(
            InputModal(f"Nombre · {region.key}", region.name, "ej. Intro"),
            lambda value: self._apply_name(index, value),
        )

    def action_overdub(self) -> None:
        if not self.regions:
            return
        options = self.query_one("#regions", OptionList)
        index = options.highlighted
        if index is None or not 0 <= index < len(self.regions):
            return
        region = self.regions[index]
        self.dismiss(
            Region(
                key=region.key,
                start=region.start,
                end=region.end,
                name=region.name,
                overdub=True,
            )
        )

    def _apply_name(self, index: int, value: str | None) -> None:
        if value is None:
            return
        region = self.regions[index]
        region.name = value.strip()
        options = self.query_one("#regions", OptionList)
        options.replace_option_prompt_at_index(index, self._prompt(region))
        options.highlighted = index
        options.focus()
        if self.on_name is not None:
            self.on_name(region.key, region.name)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        option = event.option
        if option.id is None:
            return
        try:
            index = int(option.id)
        except ValueError:
            return
        if 0 <= index < len(self.regions):
            self.dismiss(self.regions[index])

    def action_cancel(self) -> None:
        self.dismiss(None)
