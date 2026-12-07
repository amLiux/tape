from __future__ import annotations

import asyncio
from pathlib import Path

from textual.widgets import Button, Input, OptionList, Select, Static

from tape.config import Config, load_config
from tape.models import Take
from tape.storage import Storage
from tape.sync import SyncService
from tape.ui.app import TapeApp, TapeTree
from tape.ui.modals import (
    NEW_SONG,
    ConfigModal,
    ConfirmModal,
    FilePickerModal,
    InputModal,
    RecordModal,
    RegionsModal,
)
from tape.ui.overdub import OverdubPreviewScreen
from tape.ui.recording import RecordingScreen
from tape.ui.sync_modal import SyncDiffModal


def _app(config, storage, engine):
    return TapeApp(config=config, storage=storage, engine=engine)


async def _wait_for(pilot, predicate, attempts=40):
    for _ in range(attempts):
        await pilot.pause()
        if predicate():
            return True
    return False


async def test_library_renders_song_and_take(config, storage, song, engine):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav", duration=42.3))
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        assert len(tree.root.children) == 1
        song_node = tree.root.children[0]
        assert song_node.data == ("song", song.slug)
        assert len(song_node.children) == 1
        assert song_node.children[0].data == ("take", song.slug, "take-001")
        assert "Fake Input" in str(app.query_one("#device", Static).content)


async def test_play_and_stop_with_enter(config, storage, song, engine):
    path = storage.wav_path(song.slug, "take-001")
    engine.recorder.start(path)
    engine.recorder.stop()
    storage.save_take(
        song.slug, Take(id="take-001", file="take-001.wav", duration=1.0)
    )
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()

        await pilot.press("enter")
        await pilot.pause()
        assert engine.player.playing

        await pilot.press("enter")
        await pilot.pause()
        assert not engine.player.playing
        assert engine.player.position() == 0


async def test_seek_with_arrows(config, storage, song, engine):
    import numpy as np
    import soundfile as sf

    path = storage.wav_path(song.slug, "take-001")
    sf.write(
        str(path),
        np.zeros((44100 * 60, 2), dtype="float32"),
        44100,
        subtype="PCM_24",
    )
    storage.save_take(
        song.slug, Take(id="take-001", file="take-001.wav", duration=60.0)
    )
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()

        await pilot.press("right")
        await pilot.pause()
        assert abs(engine.player.position() - 5.0) < 0.1

        await pilot.press("shift+right")
        await pilot.pause()
        assert abs(engine.player.position() - 35.0) < 0.1

        await pilot.press("shift+left")
        await pilot.pause()
        assert abs(engine.player.position() - 5.0) < 0.1

        await pilot.press("left")
        await pilot.pause()
        assert abs(engine.player.position() - 0.0) < 0.1


async def test_record_flow_creates_next_take(config, storage, song, engine):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, RecordModal)

        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)

        await pilot.press("space")
        created = await _wait_for(pilot, lambda: bool(storage.list_takes(song.slug)))
        assert created

        takes = storage.list_takes(song.slug)
        assert [take.id for take in takes] == ["take-001"]
        assert takes[0].label == ""
        assert storage.wav_path(song.slug, "take-001").exists()
        assert storage.take_json(song.slug, "take-001").exists()
        assert app._current_take is not None
        assert app._current_take.id == "take-001"


async def test_create_new_song_from_record_modal(config, storage, song, engine):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        assert isinstance(app.screen, RecordModal)

        select = app.screen.query_one("#song", Select)
        select.value = NEW_SONG
        await pilot.pause()
        await pilot.press(*"Tronos", "enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)

        await pilot.press("space")
        created = await _wait_for(pilot, lambda: storage.get_song("tronos") is not None)
        assert created
        assert storage.get_song("tronos").title == "Tronos"
        assert [take.id for take in storage.list_takes("tronos")] == ["take-001"]


async def test_record_flow_never_overwrites(config, storage, song, engine):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav", duration=1.0))
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        assert "take-002" in str(app.screen.query_one("#take-preview", Static).content)
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        await pilot.press("space")
        await _wait_for(pilot, lambda: len(storage.list_takes(song.slug)) == 2)
        assert [take.id for take in storage.list_takes(song.slug)] == [
            "take-001",
            "take-002",
        ]


async def test_cancel_recording_leaves_nothing(config, storage, song, engine):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)

        await pilot.press("escape")
        await _wait_for(pilot, lambda: not isinstance(app.screen, RecordingScreen))
        assert storage.list_takes(song.slug) == []
        assert not storage.tmp_wav_path(song.slug, "take-001").exists()


async def test_delete_take_with_confirmation(config, storage, song, engine):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav", duration=1.0))
    storage.wav_path(song.slug, "take-001").write_bytes(b"x")
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmModal)
        await pilot.press("y")
        await _wait_for(pilot, lambda: storage.get_take(song.slug, "take-001") is None)
        assert storage.get_take(song.slug, "take-001") is None
        assert not storage.wav_path(song.slug, "take-001").exists()


async def test_delete_song_with_confirmation(config, storage, song, engine):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav"))
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0])
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmModal)
        await pilot.press("y")
        await _wait_for(pilot, lambda: storage.get_song(song.slug) is None)
        assert storage.get_song(song.slug) is None


async def test_filter(config, storage, song, engine):
    storage.create_song("Oxido")
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("s")
        await pilot.pause()
        await pilot.press("o", "x")
        await pilot.pause()
        assert app.filter_text == "ox"
        tree = app.query_one("#tree", TapeTree)
        assert [node.data[1] for node in tree.root.children] == ["oxido"]
        await pilot.press("escape")
        await pilot.pause()
        assert app.filter_text == ""


async def test_rename_label_keeps_filename(config, storage, song, engine):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav"))
    storage.wav_path(song.slug, "take-001").write_bytes(b"x")
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()
        await pilot.press("n")
        await pilot.pause()
        assert isinstance(app.screen, InputModal)
        await pilot.press("r", "i", "f", "f")
        await pilot.press("enter")
        await pilot.pause()
        updated = storage.get_take(song.slug, "take-001")
        assert updated.label == "riff"
        assert updated.file == "take-001.wav"
        assert storage.wav_path(song.slug, "take-001").exists()


async def test_config_modal_persists_device(
    monkeypatch, tmp_path, config, storage, engine
):
    target = tmp_path / "config.toml"
    monkeypatch.setenv("TAPE_CONFIG", str(target))
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, ConfigModal)
        await pilot.press("enter")
        await _wait_for(pilot, lambda: not isinstance(app.screen, ConfigModal))
        assert app.config.device == "Fake Input"
        assert target.exists()
        assert "Fake Input" in target.read_text()


async def test_theme_loads_and_persists(monkeypatch, tmp_path, storage, engine):
    target = tmp_path / "config.toml"
    monkeypatch.setenv("TAPE_CONFIG", str(target))
    app = TapeApp(
        config=Config(backend="fake", storage_dir=storage.root, theme="nord"),
        storage=storage,
        engine=engine,
    )
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert app.theme == "nord"

        app.theme = "dracula"
        await pilot.pause()
        assert app.config.theme == "dracula"
        assert load_config(target).theme == "dracula"


async def test_metronome_toggle_and_bpm(config, storage, song, engine):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)
        assert engine.click.running is False

        await pilot.press("m")
        await pilot.pause()
        assert engine.click.running is True
        assert engine.click.bpm == 120.0

        await pilot.press("]")
        await pilot.pause()
        assert engine.click.bpm == 121.0
        assert engine.click.starts == 2

        await pilot.press("[")
        await pilot.pause()
        assert engine.click.bpm == 120.0

        await pilot.press("space")
        await _wait_for(pilot, lambda: not engine.click.running)
        assert engine.click.running is False


async def test_record_form_click_settings(config, storage, song, engine):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, RecordModal)
        assert modal.query_one("#click-fields").display is False

        modal.toggle_click()
        await pilot.pause()
        assert modal.query_one("#click-fields").display is True

        modal.query_one("#bpm", Input).value = "90"
        modal.query_one("#signature", Select).value = "4/8"
        modal.query_one("#countin", Select).value = "0"
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)
        assert engine.click.running is True
        assert engine.click.bpm == 90.0
        assert engine.click.beats == 4
        assert engine.click.beat_unit == 8
        assert app.config.metronome is True
        assert app.config.bpm == 90.0
        assert app.config.beats == 4
        assert app.config.beat_unit == 8

        await pilot.press("space")
        await _wait_for(pilot, lambda: not engine.click.running)


async def test_recording_start_failure_does_not_crash(
    monkeypatch, config, storage, song, engine
):
    def boom(*args, **kwargs):
        raise RuntimeError("device_disconnected")

    monkeypatch.setattr(engine.recorder, "start", boom)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await _wait_for(pilot, lambda: not isinstance(app.screen, RecordingScreen))
        assert not isinstance(app.screen, RecordingScreen)
        assert storage.list_takes(song.slug) == []


async def test_recording_stop_failure_does_not_crash(
    monkeypatch, config, storage, song, engine
):
    def boom(*args, **kwargs):
        raise RuntimeError("device_disconnected")

    monkeypatch.setattr(engine.recorder, "stop", boom)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)
        await pilot.press("space")
        await _wait_for(pilot, lambda: not isinstance(app.screen, RecordingScreen))
        assert not isinstance(app.screen, RecordingScreen)
        assert storage.list_takes(song.slug) == []


async def test_config_modal_without_devices(config, storage, engine):
    engine._devices = []
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause()
        assert isinstance(app.screen, ConfigModal)
        assert len(app.screen.query(OptionList)) == 0
        await pilot.press("escape")
        await _wait_for(pilot, lambda: not isinstance(app.screen, ConfigModal))
        assert not isinstance(app.screen, ConfigModal)


async def test_record_does_not_rewrite_config_needlessly(
    monkeypatch, tmp_path, config, storage, song, engine
):
    target = tmp_path / "untouched.toml"
    monkeypatch.setenv("TAPE_CONFIG", str(target))
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        await pilot.pause()
        await pilot.press("space")
        await _wait_for(pilot, lambda: len(storage.list_takes(song.slug)) == 1)
        assert not target.exists()


async def test_count_in_delays_recording(config, storage, song, engine):
    fast = Config(
        backend="fake",
        storage_dir=storage.root,
        metronome=True,
        bpm=300.0,
        beats=4,
        beat_unit=4,
        count_in=1,
    )
    app = TapeApp(config=fast, storage=storage, engine=engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)
        assert engine.click.running is True
        assert engine.recorder.recording is False

        await asyncio.sleep(0.9)
        await pilot.pause()
        assert engine.recorder.recording is True

        await pilot.press("space")
        await _wait_for(pilot, lambda: len(storage.list_takes(song.slug)) == 1)
        assert len(storage.list_takes(song.slug)) == 1


async def test_space_during_count_in_discards(config, storage, song, engine):
    slow = Config(
        backend="fake",
        storage_dir=storage.root,
        metronome=True,
        bpm=60.0,
        beats=4,
        beat_unit=4,
        count_in=1,
    )
    app = TapeApp(config=slow, storage=storage, engine=engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, RecordingScreen)
        await pilot.press("space")
        await _wait_for(pilot, lambda: not isinstance(app.screen, RecordingScreen))
        assert not isinstance(app.screen, RecordingScreen)
        assert storage.list_takes(song.slug) == []
        assert engine.click.running is False


async def test_record_disabled_without_interface(config, storage, engine):
    engine._devices = []
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert app.device is None
        assert app.check_action("record", ()) is False

        await pilot.press("r")
        await pilot.pause()
        assert type(app.screen).__name__ == "Screen"


async def test_record_enabled_with_interface(config, storage, engine):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        assert app.device is not None
        assert app.check_action("record", ()) is True


async def test_click_button_toggles_without_closing_modal(
    config, storage, song, engine
):
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        await pilot.press("r")
        await pilot.pause()
        modal = app.screen
        assert isinstance(modal, RecordModal)

        modal.query_one("#click", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, RecordModal)
        assert modal._click_on is True
        assert modal.query_one("#click-fields").display is True

        modal.query_one("#click", Button).press()
        await pilot.pause()
        assert isinstance(app.screen, RecordModal)
        assert modal._click_on is False
        assert modal.query_one("#click-fields").display is False


async def test_delete_with_buttons(config, storage, song, engine):
    storage.save_take(song.slug, Take(id="take-001", file="take-001.wav"))
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()
        await pilot.press("d")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmModal)
        app.screen.query_one("#yes", Button).press()
        deleted = await _wait_for(
            pilot, lambda: storage.get_take(song.slug, "take-001") is None
        )
        assert deleted


async def _take_with_audio(storage, song, seconds=30.0):
    import numpy as np
    import soundfile as sf

    path = storage.wav_path(song.slug, "take-001")
    sf.write(
        str(path),
        np.zeros((int(44100 * seconds), 2), dtype="float32"),
        44100,
        subtype="PCM_24",
    )
    storage.save_take(
        song.slug,
        Take(id="take-001", file="take-001.wav", duration=seconds),
    )
    return path


async def test_flags_set_persist_and_loop(config, storage, song, engine):
    await _take_with_audio(storage, song)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()

        await pilot.press("1")
        await pilot.pause()
        engine.player.seek(10.0)
        await pilot.press("2")
        await pilot.pause()
        engine.player.seek(20.0)
        await pilot.press("3")
        await pilot.pause()

        take = storage.get_take(song.slug, "take-001")
        assert take.flags == {"1": 0.0, "2": 10.0, "3": 20.0}

        await pilot.press("f")
        await pilot.pause()
        assert isinstance(app.screen, RegionsModal)
        options = app.screen.query_one("#regions", OptionList)
        assert options.option_count == 3
        assert "1→2" in str(options.get_option_at_index(0).prompt)

        await pilot.press("enter")
        await pilot.pause()
        assert not isinstance(app.screen, RegionsModal)
        assert app._loop_label == "1→2"
        assert engine.player.playing is True
        assert engine.player._loop == (0.0, 10.0)

        await pilot.press("enter")
        await pilot.pause()
        assert engine.player.playing is False
        assert app._loop_label == ""

        await pilot.press("0")
        await pilot.pause()
        assert storage.get_take(song.slug, "take-001").flags == {}


async def test_regions_can_be_named(config, storage, song, engine):
    await _take_with_audio(storage, song)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()

        await pilot.press("1")
        await pilot.pause()
        engine.player.seek(10.0)
        await pilot.press("2")
        await pilot.pause()

        await pilot.press("f")
        await pilot.pause()
        assert isinstance(app.screen, RegionsModal)

        await pilot.press("n")
        await pilot.pause()
        assert isinstance(app.screen, InputModal)
        await pilot.press("i", "n", "t", "r", "o")
        await pilot.press("enter")
        await pilot.pause()

        assert isinstance(app.screen, RegionsModal)
        assert storage.get_take(song.slug, "take-001").regions == {
            "1→2": "intro"
        }
        options = app.screen.query_one("#regions", OptionList)
        assert "intro (1→2)" in str(options.get_option_at_index(0).prompt)

        await pilot.press("enter")
        await pilot.pause()
        assert app._loop_label == "intro (1→2)"
        assert engine.player._loop == (0.0, 10.0)

        await pilot.press("enter")
        await pilot.pause()
        assert engine.player.playing is False
        assert app._loop_label == ""


async def test_export_and_import_from_ui(config, storage, song, engine, tmp_path):
    await _take_with_audio(storage, song)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()

        await pilot.press("e")
        await pilot.pause()
        assert isinstance(app.screen, InputModal)
        target = app.screen.query_one("#value", Input).value
        assert target.endswith(".zip")
        await pilot.press("enter")
        await pilot.pause()

        assert Path(target).exists()
        assert "Exportado" in str(app.query_one("#status", Static).content)

    other = Storage(tmp_path / "imported")
    other.ensure()
    app = _app(config, other, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        app._transfer_dir = Path(target).parent
        await pilot.press("i")
        await pilot.pause()
        assert isinstance(app.screen, FilePickerModal)
        await pilot.press("enter")
        await pilot.pause()

        assert other.get_song(song.slug) is not None
        assert other.get_take(song.slug, "take-001") is not None
        assert "Importado" in str(app.query_one("#status", Static).content)


async def test_share_badges_and_remote_diff(
    tmp_path, storage, song, engine
):
    config = Config(
        device="",
        backend="fake",
        storage_dir=tmp_path / "tape",
        bucket_backend="folder",
        bucket_name=str(tmp_path / "bucket"),
    )
    await _take_with_audio(storage, song)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        node = tree.root.children[0].children[0]
        tree.move_cursor(node)
        await pilot.pause()
        assert "· local" in str(node.label)

        await pilot.press("u")
        await _wait_for(
            pilot,
            lambda: app.sync.status_for(
                song.slug, storage.get_take(song.slug, "take-001")
            )
            == "uploaded",
        )
        app.refresh_tree()
        node = app.query_one("#tree", TapeTree).root.children[0].children[0]
        assert "· ✓" in str(node.label)

        other = Storage(tmp_path / "other")
        other.ensure()
        other_song = other.create_song("Tronos")
        await _take_with_audio(other, other_song)
        other_sync = SyncService(
            other,
            config,
            state_path=tmp_path / "state-b.json",
            device_id="dev-b",
        )
        other_sync.share_take(other_song.slug, "take-001")

        await pilot.press("g")
        await _wait_for(
            pilot, lambda: isinstance(app.screen, SyncDiffModal)
        )
        assert isinstance(app.screen, SyncDiffModal)
        assert len(app.screen.entries) == 1

        await pilot.press("a")
        await pilot.press("enter")
        await _wait_for(
            pilot,
            lambda: storage.get_take(other_song.slug, "take-001") is not None,
        )
        assert storage.get_take(other_song.slug, "take-001") is not None


async def test_overdub_records_over_region(config, storage, song, engine):
    await _take_with_audio(storage, song)
    app = _app(config, storage, engine)
    async with app.run_test(size=(120, 40)) as pilot:
        await pilot.pause()
        tree = app.query_one("#tree", TapeTree)
        tree.move_cursor(tree.root.children[0].children[0])
        await pilot.pause()

        await pilot.press("1")
        await pilot.pause()
        engine.player.seek(10.0)
        await pilot.press("2")
        await pilot.pause()

        await pilot.press("f")
        await pilot.pause()
        assert isinstance(app.screen, RegionsModal)
        await pilot.press("o")
        await _wait_for(
            pilot, lambda: isinstance(app.screen, RecordingScreen)
        )
        assert isinstance(app.screen, RecordingScreen)
        assert engine.player.playing is True
        assert engine.player._loop == (0.0, 10.0)

        await pilot.press("space")
        await _wait_for(
            pilot, lambda: isinstance(app.screen, OverdubPreviewScreen)
        )
        assert isinstance(app.screen, OverdubPreviewScreen)
        rows = str(app.screen.query_one("#overdub-rows", Static).content)
        assert "Base" in rows and "Take" in rows and "Mix" in rows
        assert engine.player.playing is True

        await pilot.press("1")
        await pilot.pause()
        assert app.screen.mode == "base"
        await pilot.press("2")
        await pilot.pause()
        assert app.screen.mode == "take"
        await pilot.press("3")
        await pilot.pause()
        assert app.screen.mode == "mix"

        await pilot.press("down")
        await pilot.press("left")
        await pilot.pause()
        assert app.screen.take_gain == 0.95
        await pilot.press("enter")
        await _wait_for(
            pilot, lambda: not isinstance(app.screen, OverdubPreviewScreen)
        )
        await _wait_for(
            pilot,
            lambda: storage.get_take(song.slug, "take-002") is not None,
        )

        take = storage.get_take(song.slug, "take-002")
        assert take is not None
        assert take.loop_of == "take-001"
        assert take.offset_ms == 0
        assert take.label == "overdub"
        assert take.error is None
        assert storage.wav_path(song.slug, "take-002").exists()
        assert engine.player.playing is False
