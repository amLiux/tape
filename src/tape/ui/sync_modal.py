"""Remote diff modal: inspect new takes before importing."""

from __future__ import annotations

from itertools import groupby

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from ..models import format_duration
from ..sync import SyncEntry


def _human_size(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{size} B"


class SyncDiffModal(ModalScreen[list[str] | None]):
    BINDINGS = [
        Binding("escape", "cancel", "Cerrar", show=False, priority=True),
        Binding("space", "toggle", "Marcar", show=False, priority=True),
        Binding("a", "toggle_all", "Todos", show=False, priority=True),
        Binding("enter", "import_selected", "Importar", priority=True),
    ]

    def __init__(self, entries: list[SyncEntry]):
        super().__init__()
        self.entries = sorted(
            entries, key=lambda entry: (entry.song_title, entry.take_id)
        )
        self.selected: set[str] = set()

    def compose(self) -> ComposeResult:
        nuevos = sum(1 for entry in self.entries if entry.status == "new")
        updated = len(self.entries) - nuevos
        with Vertical(classes="modal wide"):
            yield Static("Remoto", classes="modal-title")
            yield Static(
                f"{nuevos} nuevo{'s' if nuevos != 1 else ''} · "
                f"{updated} actualizado{'s' if updated != 1 else ''}",
                classes="label",
            )
            if self.entries:
                yield OptionList(
                    *self._options(), id="remote", classes="regions"
                )
            else:
                yield Static("No hay takes nuevos en el bucket.", classes="label")
            yield Static(
                "↑↓ mover · space marcar · a todos · enter importar · esc cerrar",
                classes="hint",
            )

    def _options(self) -> list[Option]:
        options: list[Option] = []
        ordered = sorted(
            self.entries, key=lambda entry: (entry.song_title, entry.take_id)
        )
        for index, (title, group) in enumerate(
            groupby(ordered, key=lambda entry: entry.song_title or entry.song_slug)
        ):
            options.append(
                Option(
                    f"  {title or 'Sin canción'}",
                    id=f"__header_{index}",
                    disabled=True,
                )
            )
            for entry in group:
                options.append(Option(self._prompt(entry), id=entry.key))
        return options

    def _prompt(self, entry: SyncEntry) -> str:
        mark = "[x]" if entry.key in self.selected else "[ ]"
        sign = "+" if entry.status == "new" else "~"
        label = f" {entry.label}" if entry.label else ""
        return (
            f"{mark} {sign} {entry.take_id}{label}  "
            f"{format_duration(entry.duration)}  "
            f"{_human_size(entry.size)}  {entry.device}"
        )

    def on_mount(self) -> None:
        if self.entries:
            options = self.query_one("#remote", OptionList)
            options.focus()
            options.highlighted = 1 if len(options.options) > 1 else 0

    def _highlighted_entry(self) -> SyncEntry | None:
        if not self.entries:
            return None
        options = self.query_one("#remote", OptionList)
        index = options.highlighted
        if index is None or not 0 <= index < len(options.options):
            return None
        option = options.get_option_at_index(index)
        if option.id is None or str(option.id).startswith("__header_"):
            return None
        return next(
            (entry for entry in self.entries if entry.key == option.id), None
        )

    def action_toggle(self) -> None:
        entry = self._highlighted_entry()
        if entry is None:
            return
        if entry.key in self.selected:
            self.selected.remove(entry.key)
        else:
            self.selected.add(entry.key)
        options = self.query_one("#remote", OptionList)
        options.replace_option_prompt_at_index(
            options.highlighted, self._prompt(entry)
        )

    def action_toggle_all(self) -> None:
        keys = {entry.key for entry in self.entries}
        if keys and keys.issubset(self.selected):
            self.selected.clear()
        else:
            self.selected = keys
        options = self.query_one("#remote", OptionList)
        for index in range(len(options.options)):
            option = options.get_option_at_index(index)
            if option.id is None or str(option.id).startswith("__header_"):
                continue
            entry = next(
                (item for item in self.entries if item.key == option.id), None
            )
            if entry is not None:
                options.replace_option_prompt_at_index(index, self._prompt(entry))

    def action_import_selected(self) -> None:
        self.dismiss(sorted(self.selected) if self.selected else None)

    def action_cancel(self) -> None:
        self.dismiss(None)
