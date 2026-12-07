"""Full-screen recording view with live level meter."""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass
from pathlib import Path

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Static

from ..analysis import analyze_wav, db_to_unit, sparkline
from ..mix import mix_overdub
from ..models import Take, format_duration, now_iso
from .modals import ConfirmModal


@dataclass
class RecordRequest:
    song_slug: str
    song_title: str
    take_id: str
    label: str
    path: Path
    samplerate: int
    channels: int
    bit_depth: int
    device: str
    bpm: float = 120.0
    beats: int = 4
    beat_unit: int = 4
    count_in: int = 1
    click: bool = False
    loop_path: Path | None = None
    loop_start: float = 0.0
    loop_end: float = 0.0
    loop_of: str | None = None
    loop_label: str = ""


@dataclass
class RecordingResult:
    request: RecordRequest
    take: Take


class RecordingScreen(ModalScreen[RecordingResult | None]):
    BINDINGS = [
        Binding("space", "stop", "Detener", show=False),
        Binding("escape", "cancel", "Cancelar", show=False),
        Binding("m", "toggle_click", "Click", show=False),
        Binding("left_square_bracket", "bpm_down", "−BPM", show=False),
        Binding("right_square_bracket", "bpm_up", "+BPM", show=False),
    ]

    def __init__(self, engine, request: RecordRequest, max_seconds: float = 0.0):
        super().__init__()
        self.engine = engine
        self.request = request
        self.max_seconds = max_seconds
        self._timer = None
        self._levels: list[float] = []
        self._peak = -120.0
        self._done = False
        self._bpm = float(request.bpm)
        self._beats = max(1, int(request.beats))
        self._beat_unit = max(1, int(request.beat_unit))
        self._count_in = max(0, int(request.count_in))
        self._recording_started = False
        self._count_timer = None
        self._countdown_end = 0.0
        self._click_error = ""
        self._loop_error = ""

    def compose(self) -> ComposeResult:
        with Vertical(classes="modal recording"):
            yield Static("", id="rec-header", classes="modal-title")
            yield Static("", id="rec-meter")
            yield Static("", id="rec-stats", classes="label")
            yield Static(
                "space detener · m click · [ ] BPM · esc cancelar",
                classes="hint",
            )

    def on_mount(self) -> None:
        if self.request.click:
            self._start_click()
        if self.request.click and self._count_in > 0:
            self._start_count_in()
        elif not self._begin_recording():
            return
        self._render_header()
        self._timer = self.set_interval(0.1, self._tick)

    def _begin_recording(self) -> bool:
        if self._done or self._recording_started:
            return False
        try:
            self.engine.recorder.start(
                self.request.path,
                samplerate=self.request.samplerate,
                channels=self.request.channels,
                bit_depth=self.request.bit_depth,
            )
        except Exception as exc:
            self._done = True
            notify = getattr(self.app, "_set_status", None)
            if notify is not None:
                notify(f"No se pudo iniciar la grabación: {exc}")
            self.dismiss(None)
            return False
        self._recording_started = True
        if self.request.loop_path is not None and not self._start_loop():
            self._done = True
            self._recording_started = False
            try:
                self.engine.recorder.stop()
            except Exception:
                pass
            try:
                self.request.path.unlink(missing_ok=True)
            except OSError:
                pass
            notify = getattr(self.app, "_set_status", None)
            if notify is not None:
                notify(self._loop_error or "No se pudo reproducir el loop")
            self.dismiss(None)
            return False
        return True

    def _start_loop(self) -> bool:
        if self.request.loop_path is None:
            return True
        try:
            player = self.engine.player
            player.load(self.request.loop_path)
            player.set_loop(self.request.loop_start, self.request.loop_end)
            player.seek(self.request.loop_start)
            player.play()
        except Exception as exc:
            self._loop_error = f"No se pudo reproducir el loop: {exc}"
            return False
        self._loop_error = ""
        return True

    def _stop_loop(self) -> None:
        if self.request.loop_path is None:
            return
        try:
            self.engine.player.stop()
            self.engine.player.clear_loop()
        except Exception:
            pass

    # ------------------------------------------------------------- count-in
    def _beat_seconds(self) -> float:
        return (60.0 / max(20.0, self._bpm)) * 4.0 / max(1, self._beat_unit)

    def _start_count_in(self) -> None:
        total = self._beat_seconds() * self._beats * self._count_in
        self._countdown_end = time.monotonic() + total
        self._count_timer = self.set_timer(total, self._finish_count_in)

    def _finish_count_in(self) -> None:
        self._count_timer = None
        if self._done:
            return
        if self._begin_recording():
            self._render_header()

    def _countdown_left(self) -> float:
        if not self._countdown_end:
            return 0.0
        return max(0.0, self._countdown_end - time.monotonic())

    def _count_in_beats_left(self) -> int:
        return max(0, math.ceil(self._countdown_left() / self._beat_seconds()))

    # ------------------------------------------------------------- metronome
    def _start_click(self) -> None:
        try:
            self.engine.click.start(self._bpm, self._beats, self._beat_unit)
            self._click_error = ""
        except Exception as exc:
            self._click_error = f"click no disponible: {exc}"

    def _stop_click(self) -> None:
        try:
            self.engine.click.stop()
        except Exception:
            pass

    def _click_running(self) -> bool:
        try:
            return bool(self.engine.click.running)
        except Exception:
            return False

    def action_toggle_click(self) -> None:
        if self._done or not self._recording_started:
            return
        if self._click_running():
            self._stop_click()
        else:
            self._start_click()
        self._render_header()

    def _change_bpm(self, delta: float) -> None:
        if not self._recording_started:
            return
        self._bpm = min(300.0, max(30.0, self._bpm + delta))
        if self._click_running():
            self._start_click()
        self._render_header()

    def action_bpm_down(self) -> None:
        self._change_bpm(-1)

    def action_bpm_up(self) -> None:
        self._change_bpm(1)

    def _render_header(self) -> None:
        click = (
            f"   [cyan]click {self._bpm:.0f} BPM {self._beats}/{self._beat_unit}[/cyan]"
            if self._click_running()
            else ""
        )
        extra = f"   [yellow]{self._click_error}[/yellow]" if self._click_error else ""
        overdub = (
            f"[magenta]⟲ OVERDUB {self.request.loop_label}[/magenta]   "
            if self.request.loop_of
            else ""
        )
        if not self._recording_started:
            left = self._countdown_left()
            self.query_one("#rec-header", Static).update(
                f"[yellow]◷ ENTRADA[/yellow]   {left:.1f}s"
                f"   {overdub}{self.request.song_title} / {self.request.take_id}{click}{extra}"
            )
            return
        elapsed = self.engine.recorder.elapsed()
        self.query_one("#rec-header", Static).update(
            f"[red]● REC[/red]   {overdub}{self.request.song_title} / "
            f"{self.request.take_id}   {format_duration(elapsed)}{click}{extra}"
        )

    def _tick(self) -> None:
        try:
            self._tick_body()
        except Exception:
            # Never let a transient audio error kill the app mid-recording.
            pass

    def _tick_body(self) -> None:
        if self._done:
            return
        if not self._recording_started:
            left = self._countdown_left()
            beats_left = self._count_in_beats_left()
            dots = " ".join(
                "[yellow]▮[/yellow]" if index < beats_left else "▯"
                for index in range(self._beats)
            )
            self.query_one("#rec-meter", Static).update(dots)
            self.query_one("#rec-stats", Static).update(
                f"entrada · {left:.1f}s"
                f"   click {self._bpm:.0f} BPM {self._beats}/{self._beat_unit}"
            )
            self._render_header()
            return
        elapsed = self.engine.recorder.elapsed()
        level = self.engine.recorder.level_db()
        self._peak = max(self._peak, level)
        self._levels.append(level)
        self._levels = self._levels[-60:]
        units = [db_to_unit(value) for value in self._levels]
        meter = sparkline(units, width=60)
        if level > -1.0:
            meter_text = f"[red]{meter}[/red]"
            level_text = f"[red]clipping  {level:.1f} dB[/red]"
        else:
            meter_text = f"[green]{meter}[/green]"
            level_text = f"nivel {level:.1f} dB"
        self.query_one("#rec-meter", Static).update(meter_text)
        self.query_one("#rec-stats", Static).update(
            f"{level_text}   peak {self._peak:.1f} dB   {format_duration(elapsed)}"
        )
        self._render_header()
        if self.max_seconds and elapsed >= self.max_seconds:
            self.action_stop()

    def action_stop(self) -> None:
        if self._done:
            return
        if not self._recording_started:
            # Nothing captured yet: stop the count-in without saving anything.
            self._discard()
            return
        self._done = True
        self._stop_click()
        self._stop_loop()
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        try:
            elapsed = self.engine.recorder.elapsed()
        except Exception:
            elapsed = 0.0
        stop_error = False
        try:
            path = self.engine.recorder.stop()
        except Exception:
            # Device unplugged: keep whatever reached the temp file.
            path = self.request.path
            stop_error = True
        if not path.exists():
            self.dismiss(None)
            return
        take_error = "device_disconnected" if stop_error else None
        if self.request.loop_path is not None:
            mixed = path.with_name(f"{path.stem}.overdub.wav")
            try:
                mix_overdub(
                    path,
                    self.request.loop_path,
                    self.request.loop_start,
                    self.request.loop_end,
                    mixed,
                )
                os.replace(mixed, path)
            except Exception as exc:
                take_error = f"overdub_mix_failed: {exc}"
                try:
                    mixed.unlink(missing_ok=True)
                except OSError:
                    pass
        try:
            analysis = analyze_wav(path)
            duration = analysis.duration
            samplerate = analysis.samplerate
            channels = analysis.channels
            bit_depth = analysis.bit_depth
            peak = analysis.peak_db if math.isfinite(analysis.peak_db) else None
            mean = analysis.mean_db if math.isfinite(analysis.mean_db) else None
        except Exception:
            duration = elapsed
            samplerate = self.request.samplerate
            channels = self.request.channels
            bit_depth = self.request.bit_depth
            peak = None
            mean = None
        take = Take(
            id=self.request.take_id,
            file=f"{self.request.take_id}.wav",
            created=now_iso(),
            duration=duration,
            samplerate=samplerate,
            channels=channels,
            bit_depth=bit_depth,
            peak_db=peak,
            mean_db=mean,
            device=self.request.device,
            label=self.request.label,
            loop_of=self.request.loop_of,
            offset_ms=round(self.request.loop_start * 1000),
            error=take_error,
        )
        self.dismiss(RecordingResult(request=self.request, take=take))

    def action_cancel(self) -> None:
        if self._done:
            return
        if not self._recording_started:
            self._discard()
            return
        try:
            elapsed = self.engine.recorder.elapsed()
        except Exception:
            elapsed = 0.0
        if elapsed > 5:
            self.app.push_screen(
                ConfirmModal(f"¿Descartar {format_duration(elapsed)} de grabación?"),
                self._on_confirm_discard,
            )
        else:
            self._discard()

    def _on_confirm_discard(self, confirmed: bool | None) -> None:
        if confirmed:
            self._discard()

    def _discard(self) -> None:
        if self._done:
            return
        self._done = True
        self._stop_click()
        self._stop_loop()
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        try:
            if self.engine.recorder.recording:
                self.engine.recorder.stop()
        except Exception:
            pass
        path = self.request.path
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
        self.dismiss(None)

    def on_unmount(self) -> None:
        # Safety net: never leave a dangling input stream or temp file.
        if self._count_timer is not None:
            try:
                self._count_timer.stop()
            except Exception:
                pass
            self._count_timer = None
        self._stop_click()
        self._stop_loop()
        if not self._done:
            self._done = True
            if self._timer is not None:
                self._timer.stop()
                self._timer = None
            try:
                if self.engine.recorder.recording:
                    self.engine.recorder.stop()
            except Exception:
                pass
            try:
                if self.request.path.exists():
                    self.request.path.unlink()
            except OSError:
                pass
