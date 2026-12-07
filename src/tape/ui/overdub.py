"""Overdub preview: solo stems, adjust gains, then save the mix."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from ..analysis import BARS, analyze_wav, envelope_from_data
from ..mix import (
    BACKGROUND_GAIN,
    TAKE_GAIN,
    MixError,
    build_background,
    load_audio,
    match_channels,
    mix_arrays,
    resample,
    write_wav,
)
from ..models import Take, format_duration
from .modals import ConfirmModal
from .recording import RecordRequest


@dataclass
class OverdubResult:
    take: Take
    mix_path: Path
    background_gain: float
    take_gain: float


class OverdubPreviewScreen(ModalScreen[OverdubResult | None]):
    BINDINGS = [
        Binding("space", "toggle_play", "Play/Stop", show=False),
        Binding("up", "track_up", "", show=False),
        Binding("down", "track_down", "", show=False),
        Binding("left", "gain_down", "", show=False),
        Binding("right", "gain_up", "", show=False),
        Binding("1", "solo_base", "", show=False),
        Binding("2", "solo_take", "", show=False),
        Binding("3", "solo_mix", "", show=False),
        Binding("enter", "apply", "Guardar"),
        Binding("escape", "cancel", "Descartar", show=False),
    ]

    GAIN_STEP = 0.05
    MAX_GAIN = 1.5
    ROLLING = 48

    def __init__(self, engine, request: RecordRequest, take: Take):
        super().__init__()
        self.engine = engine
        self.request = request
        self.take = take
        self.dry_path = Path(request.path)
        stem = self.dry_path.name.removesuffix(".wav")
        self.base_path = self.dry_path.with_name(f"{stem}.base.wav")
        self.take_path = self.dry_path.with_name(f"{stem}.take.wav")
        self.mix_path = self.dry_path.with_name(f"{stem}.mix.wav")
        self.background_gain = BACKGROUND_GAIN
        self.take_gain = TAKE_GAIN
        self.selected = 0
        self.mode = "mix"
        self._dry: np.ndarray | None = None
        self._background: np.ndarray | None = None
        self._mixed: np.ndarray | None = None
        self._rate = 44100
        self._duration = 0.0
        self._peak = 0.0
        self._timer = None
        self._applied = False
        self._error = ""

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal wide"):
            yield Static("Overdub preview", classes="modal-title")
            yield Static("", id="overdub-info", classes="label")
            yield Static("", id="overdub-rows")
            yield Static("", id="overdub-peak", classes="label")
            yield Static("", id="overdub-transport")
            yield Static(
                "↑↓ track · ←→ gain ±5% · space play · 1 base · 2 take · 3 mix · "
                "enter save · esc discard",
                classes="hint",
            )

    def on_mount(self) -> None:
        if not self._load():
            notify = getattr(self.app, "_set_status", None)
            if notify is not None:
                notify(self._error or "No se pudo preparar el overdub")
            self.dismiss(None)
            return
        self._render_audio()
        self._render_rows()
        self._play_mode("mix", restart=True)
        self._timer = self.set_interval(0.1, self._tick)

    def _load(self) -> bool:
        if self.request.loop_path is None:
            self._error = "Falta el take base del overdub"
            return False
        try:
            dry, rate = load_audio(self.dry_path)
            if len(dry) == 0:
                raise MixError("La grabación está vacía")
            base, base_rate = load_audio(self.request.loop_path)
            if base_rate != rate:
                base = resample(base, base_rate, rate)
            background = build_background(
                base,
                self.request.loop_start,
                self.request.loop_end,
                len(dry),
                rate,
            )
            self._dry = dry
            self._background = match_channels(background, dry.shape[1])
            self._rate = rate
            self._duration = len(dry) / rate if rate else 0.0
        except (MixError, OSError, ValueError) as exc:
            self._error = f"No se pudo preparar el overdub: {exc}"
            return False
        return True

    def _render_audio(self) -> None:
        assert self._dry is not None and self._background is not None
        mixed, peak = mix_arrays(
            self._dry,
            self._background,
            self.background_gain,
            self.take_gain,
        )
        base_play, _ = mix_arrays(
            np.zeros_like(self._dry),
            self._background,
            self.background_gain,
            0.0,
        )
        take_play, _ = mix_arrays(
            self._dry,
            np.zeros_like(self._background),
            0.0,
            self.take_gain,
        )
        write_wav(self.mix_path, mixed, self._rate)
        write_wav(self.base_path, base_play, self._rate)
        write_wav(self.take_path, take_play, self._rate)
        self._mixed = mixed
        self._peak = peak

    def _render_rows(self) -> None:
        name = self.request.loop_label or "region"
        self.query_one("#overdub-info", Static).update(
            f"{self.request.song_title} / {self.request.take_id}   "
            f"region {name}   {format_duration(self._duration)}"
        )
        if self._dry is None or self._background is None or self._mixed is None:
            return
        base_env = envelope_from_data(self._background, self.ROLLING)
        take_env = envelope_from_data(self._dry, self.ROLLING)
        mix_env = envelope_from_data(self._mixed, self.ROLLING)
        reference = max(
            max(base_env, default=0.0), max(take_env, default=0.0), 1e-9
        )
        rows = [
            self._row(
                "Base",
                base_env,
                self.background_gain,
                reference,
                self.selected == 0,
            ),
            self._row(
                "Take",
                take_env,
                self.take_gain,
                reference,
                self.selected == 1,
            ),
            self._row("Mix", mix_env, 1.0, reference, False),
        ]
        self.query_one("#overdub-rows", Static).update("\n".join(rows))
        peak_db = 20 * math.log10(self._peak) if self._peak > 0 else float("-inf")
        if self._peak > 0.999:
            peak = (
                f"[red]peak {peak_db:+.1f} dB · limiter aplicado[/red]"
            )
        else:
            peak = f"peak {peak_db:+.1f} dB"
        self.query_one("#overdub-peak", Static).update(peak)

    @staticmethod
    def _row(
        label: str,
        values: list[float],
        gain: float,
        reference: float,
        selected: bool,
    ) -> str:
        bars = "".join(
            BARS[
                min(
                    len(BARS) - 1,
                    int(min(1.0, value * gain / reference) * (len(BARS) - 1)),
                )
            ]
            for value in values
        )
        if label == "Mix":
            prefix = "Mix         "
        else:
            prefix = f"{label:<5} {gain * 100:3.0f}%  "
        marker = "▶" if selected else " "
        line = f"{marker} {prefix}{bars}"
        return line

    def _tick(self) -> None:
        try:
            player = self.engine.player
            position = player.position() if player.playing else 0.0
            symbol = "▶" if player.playing else "■"
            self.query_one("#overdub-transport", Static).update(
                f"{symbol} {format_duration(position)} / "
                f"{format_duration(self._duration)}   [{self.mode}]"
            )
        except Exception:
            pass

    # ------------------------------------------------------------- playback
    def _play_mode(self, mode: str, restart: bool = True) -> None:
        path = {
            "base": self.base_path,
            "take": self.take_path,
            "mix": self.mix_path,
        }[mode]
        player = self.engine.player
        position = player.position() if player.playing else 0.0
        if restart:
            position = 0.0
        try:
            player.stop()
            player.load(path)
            player.set_loop(0.0, self._duration)
            player.seek(position)
            player.play()
        except Exception as exc:
            notify = getattr(self.app, "_set_status", None)
            if notify is not None:
                notify(f"No se pudo reproducir: {exc}")
            return
        self.mode = mode
        self._render_rows()

    def action_toggle_play(self) -> None:
        player = self.engine.player
        if player.playing:
            player.stop()
            player.seek(0.0)
        else:
            self._play_mode(self.mode, restart=False)

    def action_solo_base(self) -> None:
        self._play_mode("base", restart=True)

    def action_solo_take(self) -> None:
        self._play_mode("take", restart=True)

    def action_solo_mix(self) -> None:
        self._play_mode("mix", restart=True)

    # ------------------------------------------------------------- controls
    def action_track_up(self) -> None:
        if self.selected > 0:
            self.selected -= 1
            self._render_rows()

    def action_track_down(self) -> None:
        if self.selected < 1:
            self.selected += 1
            self._render_rows()

    def _change_gain(self, delta: float) -> None:
        if self.selected == 0:
            self.background_gain = max(
                0.0, min(self.MAX_GAIN, round(self.background_gain + delta, 2))
            )
        else:
            self.take_gain = max(
                0.0, min(self.MAX_GAIN, round(self.take_gain + delta, 2))
            )
        position = (
            self.engine.player.position()
            if self.engine.player.playing
            else 0.0
        )
        self._render_audio()
        self._render_rows()
        if self.engine.player.playing:
            self._play_mode(self.mode, restart=False)
            try:
                self.engine.player.seek(position)
            except Exception:
                pass

    def action_gain_down(self) -> None:
        self._change_gain(-self.GAIN_STEP)

    def action_gain_up(self) -> None:
        self._change_gain(self.GAIN_STEP)

    # ------------------------------------------------------------- lifecycle
    def action_apply(self) -> None:
        if self._dry is None:
            self.dismiss(None)
            return
        try:
            analysis = analyze_wav(self.mix_path)
        except Exception as exc:
            notify = getattr(self.app, "_set_status", None)
            if notify is not None:
                notify(f"No se pudo analizar la mezcla: {exc}")
            return
        take = Take.from_dict(self.take.to_dict())
        take.duration = analysis.duration
        take.samplerate = analysis.samplerate
        take.channels = analysis.channels
        take.bit_depth = analysis.bit_depth
        take.peak_db = (
            analysis.peak_db if math.isfinite(analysis.peak_db) else None
        )
        take.mean_db = (
            analysis.mean_db if math.isfinite(analysis.mean_db) else None
        )
        self._applied = True
        self._stop()
        self._cleanup(keep_mix=True)
        self.dismiss(
            OverdubResult(
                take=take,
                mix_path=self.mix_path,
                background_gain=self.background_gain,
                take_gain=self.take_gain,
            )
        )

    def action_cancel(self) -> None:
        if self._duration > 5:
            self.app.push_screen(
                ConfirmModal("¿Descartar este overdub?"),
                self._on_confirm_cancel,
            )
            return
        self._discard()

    def _on_confirm_cancel(self, confirmed: bool | None) -> None:
        if confirmed:
            self._discard()

    def _discard(self) -> None:
        self._stop()
        self._cleanup()
        self.dismiss(None)

    def _stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        try:
            self.engine.player.stop()
            self.engine.player.clear_loop()
        except Exception:
            pass

    def _cleanup(self, keep_mix: bool = False) -> None:
        paths = [self.base_path, self.take_path]
        if not keep_mix:
            paths.append(self.mix_path)
        for path in paths:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def on_unmount(self) -> None:
        self._stop()
        if not self._applied:
            self._cleanup()
