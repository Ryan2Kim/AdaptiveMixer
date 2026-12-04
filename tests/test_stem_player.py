"""Exercise playback with tiny temporary WAV files and simulated audio streams."""

from contextlib import contextmanager
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import numpy as np
import pytest
import soundfile as sf

from player import stem_player
from player.mixer import mix_block, smooth_gains, soft_limit


@pytest.fixture(autouse=True)
def fake_player_mqtt(monkeypatch):
    """Keep existing playback tests independent of a broker or network thread."""
    connection = Mock()
    monkeypatch.setattr(stem_player, "PlayerMQTT", Mock(return_value=connection))
    return connection


@pytest.fixture
def stem_folder(tmp_path):
    """Create four small stereo files outside the repository in the expected order."""
    for index, name in enumerate(stem_player.STEM_NAMES):
        audio = np.full((16, 2), (index + 1) * 0.01, dtype=np.float32)
        sf.write(tmp_path / f"{name}.wav", audio, 44100, subtype="FLOAT")
    return tmp_path


@pytest.fixture
def player():
    """Build a ten-frame player without opening any real audio hardware."""
    stems = np.full((4, 10, 2), 0.05, dtype=np.float32)
    return stem_player.StemPlayer(stems, 44100, stem_player.GainState())


def test_load_stems(stem_folder):
    """Keep the correct stem order, float32 samples, and stereo shape."""
    stems, rate = stem_player.load_stems(stem_folder)
    assert rate == 44100
    assert stems.shape == (4, 16, 2)
    assert stems.dtype == np.float32
    np.testing.assert_allclose(stems[:, 0, 0], [0.01, 0.02, 0.03, 0.04])


@pytest.mark.parametrize("frames,channels,rate,problem", [
    (15, 2, 44100, "frame count"),
    (16, 2, 48000, "sample rate"),
    (16, 1, 44100, "stereo"),
    (0, 2, 44100, "empty"),
])
def test_reject_mismatched_stems(stem_folder, frames, channels, rate, problem):
    """Stop before opening an output stream when a stem cannot be mixed safely."""
    sf.write(stem_folder / "bass.wav", np.zeros((frames, channels)), rate, subtype="FLOAT")
    with pytest.raises(ValueError, match=problem):
        stem_player.load_stems(stem_folder)


def test_missing_stem(stem_folder):
    """A missing file must fail during loading, before playback starts."""
    (stem_folder / "vocals.wav").unlink()
    with pytest.raises(ValueError, match="missing vocals.wav"):
        stem_player.load_stems(stem_folder)


def test_gain_state_thread_updates():
    """A second thread can change gains, and returned snapshots are separate copies."""
    state = stem_player.GainState()
    worker = threading.Thread(target=state.set_gain, args=("bass", 6))
    worker.start()
    worker.join(timeout=1)
    assert not worker.is_alive()
    np.testing.assert_array_equal(state.snapshot(), [0, 6, 0, 0])
    snapshot = state.snapshot()
    snapshot[:] = 12
    assert state.snapshot()[0] == 0
    state.set_gain("drums", 100)
    state.set_gain("other", -100)
    np.testing.assert_array_equal(state.snapshot(), [12, 6, 0, -24])
    state.reset()
    np.testing.assert_array_equal(state.snapshot(), np.zeros(4))


@pytest.mark.parametrize("gain", ["nan", "inf", "not-a-number"])
def test_invalid_gain(gain):
    """Reject invalid numbers instead of passing them to the audio callback."""
    state = stem_player.GainState()
    with pytest.raises(ValueError):
        state.set_gain("bass", gain)
    np.testing.assert_array_equal(state.snapshot(), np.zeros(4))


def test_callback_final_padding_and_underruns(player, monkeypatch):
    """Render both blocks, count an underrun, and pad only the unused final frames."""
    first = np.empty((8, 2), dtype=np.float32)
    last = np.empty((8, 2), dtype=np.float32)
    printer = Mock(side_effect=AssertionError("callback must not print"))
    reader = Mock(side_effect=AssertionError("callback must not read files"))
    with monkeypatch.context() as patcher:
        patcher.setattr("builtins.print", printer)
        patcher.setattr(stem_player.sf, "read", reader)
        player.callback(first, 8, None, SimpleNamespace(output_underflow=False))
        with pytest.raises(stem_player.sd.CallbackStop):
            player.callback(last, 8, None, SimpleNamespace(output_underflow=True))
    np.testing.assert_allclose(first, 0.2)
    np.testing.assert_allclose(last[:2], 0.2)
    np.testing.assert_array_equal(last[2:], 0)
    assert player.position == 10
    assert player.underruns == 1
    assert not player.finished.is_set()  # The stream signals after buffered audio plays.
    printer.assert_not_called()
    reader.assert_not_called()


def test_callback_uses_live_gains_and_limits(player):
    """Use the mixer ramp, save its dB state, and bound loud mixed samples."""
    player.stems[:] = 0.7
    player.gains.set_gain("bass", 6)
    ramp, saved = smooth_gains(np.zeros(4), [0, 6, 0, 0], 4, 44100)
    expected = soft_limit(mix_block(player.stems[:, :4], ramp))
    output = np.empty((4, 2), dtype=np.float32)
    player.callback(output, 4, None, SimpleNamespace(output_underflow=False))
    np.testing.assert_allclose(output, expected)
    np.testing.assert_allclose(player.current, saved)
    assert np.all(np.abs(output) <= 1)


def test_callback_exact_final_block(player):
    """Finish immediately after the last complete block without requesting another."""
    with pytest.raises(stem_player.sd.CallbackStop):
        player.callback(np.empty((10, 2), dtype=np.float32), 10, None,
                        SimpleNamespace(output_underflow=False))
    assert player.position == 10


def test_commands(capsys):
    """Handle gain changes, invalid input, status, reset, and quit in the main thread."""
    state = stem_player.GainState()
    assert stem_player.handle_command("bass 6", state)
    assert state.snapshot()[1] == 6
    assert stem_player.handle_command("status", state)
    assert "bass: +6.0 dB" in capsys.readouterr().out
    assert stem_player.handle_command("bass nope", state)
    assert "Invalid gain" in capsys.readouterr().out
    assert state.snapshot()[1] == 6
    assert stem_player.handle_command("unknown", state)
    assert "Commands:" in capsys.readouterr().out
    assert stem_player.handle_command("reset", state)
    np.testing.assert_array_equal(state.snapshot(), np.zeros(4))
    assert not stem_player.handle_command("quit", state)


@pytest.mark.parametrize("failed", [False, True])
def test_main_finishes_and_closes_stream(player, stem_folder, monkeypatch, capsys, caplog, failed):
    """Drive a simulated callback through the actual worker/main-loop lifecycle."""
    settings = {}
    stream = Mock(active=True)

    def fake_stream(**kwargs):
        """Save the callback while providing start/stop/close without a device."""
        settings.update(kwargs)
        return stream

    def drive_song(finished, on_poll):
        """Allow the worker to finish, then simulate the device rendering its last block."""
        deadline = time.monotonic() + 3
        while "callback" not in settings and time.monotonic() < deadline:
            on_poll()
            time.sleep(0.001)
        assert "callback" in settings
        settings["callback"](np.empty((1024, 2), dtype=np.float32), 1024, None,
                             SimpleNamespace(output_underflow=True))
        on_poll()
        assert finished.is_set()
        return None

    monkeypatch.setattr(stem_player, "load_stems", Mock(return_value=(player.stems, 44100)))
    monkeypatch.setattr(stem_player.sd, "OutputStream", fake_stream)
    monkeypatch.setattr(stem_player, "read_command", drive_song)
    if failed:
        monkeypatch.setattr(stem_player, "mix_block", Mock(side_effect=ValueError("test failure")))
    assert stem_player.main([str(stem_folder), "--device", "3"]) == int(failed)
    assert settings["device"] == 3
    assert settings["blocksize"] == 1024
    assert settings["dtype"] == "float32"
    assert settings["channels"] == 2
    stream.stop.assert_called_once()
    stream.close.assert_called_once()
    captured = capsys.readouterr()
    assert "Underruns: 1" in captured.out
    if failed:
        assert "Audio callback failed: test failure" in caplog.text
    else:
        assert "Song finished." in captured.out


@pytest.mark.parametrize("command", ["quit", KeyboardInterrupt()])
def test_main_user_exit_closes_stream(player, stem_folder, monkeypatch, capsys, command, fake_player_mqtt):
    """Quit and Ctrl+C close an installed song and stop the MQTT background client."""
    stream = Mock(active=True)
    factory = Mock(return_value=stream)
    monkeypatch.setattr(stem_player.sd, "OutputStream", factory)
    monkeypatch.setattr(stem_player, "load_stems", Mock(return_value=(player.stems, 44100)))

    def read_after_load(finished, on_poll):
        """Wait for installation before exercising cleanup of an active stream."""
        controller = stem_player.PlayerMQTT.call_args.args[0]
        deadline = time.monotonic() + 3
        while controller._active is None and time.monotonic() < deadline:
            on_poll()
            time.sleep(0.001)
        assert controller._active is not None
        if isinstance(command, BaseException):
            raise command
        return command

    monkeypatch.setattr(stem_player, "read_command", read_after_load)
    assert stem_player.main([str(stem_folder), "--blocksize", "256"]) == 0
    stream.stop.assert_called_once()
    stream.close.assert_called_once()
    fake_player_mqtt.start.assert_called_once_with("localhost")
    fake_player_mqtt.stop.assert_called_once()
    assert factory.call_args.kwargs["blocksize"] == 256
    assert "Underruns: 0" in capsys.readouterr().out


def test_list_devices_without_stem_folder(monkeypatch, capsys):
    """Listing devices must not load files or create a playback stream."""
    monkeypatch.setattr(stem_player.sd, "query_devices", Mock(return_value="Test device"))
    loader = Mock()
    monkeypatch.setattr(stem_player, "load_stems", loader)
    assert stem_player.main(["--list-devices"]) == 0
    assert "Test device" in capsys.readouterr().out
    loader.assert_not_called()


@pytest.mark.parametrize("completed", [False, True])
def test_console_input_and_song_end(monkeypatch, completed):
    """Support backspace and return immediately when playback finishes while typing."""
    finished = Mock()
    finished.wait.return_value = completed
    keyboard = SimpleNamespace(kbhit=lambda: True, getwch=Mock(side_effect=list("basx\bs 6\r")))
    monkeypatch.setitem(sys.modules, "msvcrt", keyboard)
    monkeypatch.setattr(stem_player.sys, "platform", "win32")
    monkeypatch.setattr(stem_player.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    assert stem_player.read_command(finished) == (None if completed else "bass 6")
    if completed:
        keyboard.getwch.assert_not_called()


def test_main_broker_option_and_poll_hook(player, stem_folder, monkeypatch, fake_player_mqtt):
    """Pass the broker option through and keep status polling alive between commands."""
    monkeypatch.setattr(stem_player.sd, "OutputStream", MagicMock())
    monkeypatch.setattr(stem_player, "load_stems", Mock(return_value=(player.stems, 44100)))
    commands = iter(["bass 6", "status", "quit"])

    def read_with_poll(finished, on_poll):
        """Simulate a console poll before each typed command."""
        on_poll()
        return next(commands)

    monkeypatch.setattr(stem_player, "read_command", read_with_poll)
    assert stem_player.main([str(stem_folder), "--broker", "test-broker"]) == 0
    fake_player_mqtt.start.assert_called_once_with("test-broker")
    assert fake_player_mqtt.tick.call_count >= 3
    fake_player_mqtt.stop.assert_called_once()
    active_player = stem_player.PlayerMQTT.call_args.args[0]
    assert active_player.gains.snapshot()[1] == 6


def test_console_calls_status_poll_hook(monkeypatch):
    """Status scheduling must run while a user types, before Enter is pressed."""
    finished = Mock()
    finished.wait.return_value = False
    keyboard = SimpleNamespace(kbhit=lambda: True, getwch=Mock(side_effect=list("status\r")))
    monkeypatch.setitem(sys.modules, "msvcrt", keyboard)
    monkeypatch.setattr(stem_player.sys, "platform", "win32")
    monkeypatch.setattr(stem_player.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    poll = Mock()
    assert stem_player.read_command(finished, on_poll=poll) == "status"
    assert poll.call_count == len("status\r")


def test_mqtt_startup_error_cleans_up(player, monkeypatch, fake_player_mqtt):
    """Clean up a failed MQTT startup before an audio stream is opened."""
    stream = Mock()
    monkeypatch.setattr(stem_player.sd, "OutputStream", stream)
    monkeypatch.setattr(stem_player, "load_stems", Mock(return_value=(player.stems, 44100)))
    fake_player_mqtt.start.side_effect = RuntimeError("test startup failure")
    assert stem_player.main(["unused"]) == 1
    stream.assert_not_called()
    fake_player_mqtt.stop.assert_called_once()


@pytest.mark.parametrize("sent", [False, True])
def test_label_command_reports_queuing_without_changing_targets(capsys, sent):
    """The new command delegates publishing and distinguishes queued from saved feedback."""
    state = stem_player.GainState()
    state.set_gain("bass", 6)
    publish = Mock(return_value=sent)
    assert stem_player.handle_command("label", state, publish_label=publish)
    publish.assert_called_once_with()
    assert state.snapshot()[1] == 6
    output = capsys.readouterr().out
    assert ("Label queued" in output) == sent
    assert ("Label not sent" in output) == (not sent)


def test_main_wires_label_to_player_mqtt(player, stem_folder, monkeypatch, fake_player_mqtt):
    """A typed label in the real main command loop calls the active MQTT publisher."""
    monkeypatch.setattr(stem_player.sd, "OutputStream", MagicMock())
    monkeypatch.setattr(stem_player, "load_stems", Mock(return_value=(player.stems, 44100)))
    monkeypatch.setattr(stem_player, "read_command", Mock(side_effect=["bass 6", "label", "quit"]))
    fake_player_mqtt.publish_label.return_value = True
    assert stem_player.main([str(stem_folder)]) == 0
    fake_player_mqtt.publish_label.assert_called_once_with()
    fake_player_mqtt.stop.assert_called_once()


def test_main_starts_idle_without_loading(monkeypatch, fake_player_mqtt, capsys):
    """No positional argument opens no audio device and leaves typed commands available."""
    loader, stream = Mock(), Mock()
    monkeypatch.setattr(stem_player, "load_stems", loader)
    monkeypatch.setattr(stem_player.sd, "OutputStream", stream)
    monkeypatch.setattr(stem_player, "read_command", Mock(side_effect=["bass 6", "quit"]))
    assert stem_player.main([]) == 0
    controller = stem_player.PlayerMQTT.call_args.args[0]
    assert controller.gains.snapshot()[1] == 6
    loader.assert_not_called()
    stream.assert_not_called()
    assert "Idle:" in capsys.readouterr().out


def test_headless_console_keeps_polling(monkeypatch):
    """A player with redirected stdin remains controllable through MQTT."""
    finished = threading.Event()
    monkeypatch.setattr(stem_player.sys, "stdin", SimpleNamespace(isatty=lambda: False))
    poll = Mock(side_effect=finished.set)
    assert stem_player.read_command(finished, on_poll=poll) is None
    poll.assert_called_once()


def test_main_wires_remote_label_to_existing_command_handler(monkeypatch, fake_player_mqtt, capsys):
    """A remote label follows the same main-thread command path as typing label."""
    fake_player_mqtt.publish_label.return_value = True

    def remote_label_then_quit(finished, on_poll):
        """Simulate an MQTT event while the normal console loop is polling."""
        controller = stem_player.PlayerMQTT.call_args.args[0]
        controller.request_command({"cmd": "label"})
        on_poll()
        return "quit"

    monkeypatch.setattr(stem_player, "read_command", remote_label_then_quit)
    assert stem_player.main([]) == 0
    fake_player_mqtt.publish_label.assert_called_once_with()
    assert "Label queued" in capsys.readouterr().out
