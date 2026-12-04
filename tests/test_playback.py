"""Exercise queued loading and atomic replacement using temporary WAVs and fake hardware."""

import gc
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock
import weakref

import numpy as np
import pytest
import soundfile as sf

from player import playback, stem_player


class FakeStream:
    """Simulate a device while letting each test decide when its callback runs."""

    def __init__(self, **settings):
        """Save the real callback and stream settings without opening hardware."""
        self.settings = settings
        self.active = False
        self.closed = False

    def start(self):
        """Mark startup successful, just as PortAudio would."""
        self.active = True

    def stop(self):
        """Simulate draining buffered output in the main thread."""
        self.active = False

    def close(self):
        """Record release of the fake audio device."""
        self.closed = True

    def render(self, frames=4, underrun=False):
        """Request one block from the real controller callback."""
        output = np.empty((frames, 2), dtype=np.float32)
        self.settings["callback"](output, frames, None, SimpleNamespace(output_underflow=underrun))
        return output


def wait_for(controller, predicate):
    """Poll the main loop until a worker result arrives, with a bounded test timeout."""
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        controller.poll()
        if predicate():
            return
        time.sleep(0.001)
    pytest.fail("timed out waiting for the loader/main loop")


@pytest.fixture
def setup_player(tmp_path, monkeypatch):
    """Prepare two tiny songs and a controller whose stream creation is fully simulated."""
    for song, amplitude in (("one", 0.02), ("two", 0.04)):
        folder = tmp_path / song
        folder.mkdir()
        for stem in stem_player.STEM_NAMES:
            sf.write(folder / f"{stem}.wav", np.full((32, 2), amplitude), 8000, subtype="FLOAT")
    streams = []

    def open_stream(**settings):
        """Collect every opened fake device for replacement/cleanup assertions."""
        stream = FakeStream(**settings)
        streams.append(stream)
        return stream

    monkeypatch.setattr(playback.sd, "OutputStream", open_stream)
    controller = playback.PlaybackController(stem_player.GainState(), stem_player.load_player, stems_root=tmp_path)
    try:
        yield controller, streams, tmp_path
    finally:
        controller.close()


def load_song(controller, song):
    """Send the same validated dictionary the MQTT handler sends and wait for installation."""
    controller.request_command({"cmd": "load", "song": song})
    wait_for(controller, lambda: controller.status_snapshot()["song"] == song and not controller.pending)


def test_idle_and_load_only_read_wavs_in_worker(setup_player, monkeypatch):
    """Loading uses the stem-loader thread, while startup remains silent and hardware-free."""
    controller, streams, root = setup_player
    assert controller.status_snapshot() == {"song": None, "playing": False, "position_s": 0.0, "underruns": 0}
    assert streams == []
    read = stem_player.sf.read
    calls = []

    def recorded_read(*args, **kwargs):
        """Record which thread opens each WAV before using the real reader."""
        calls.append(threading.current_thread().name)
        return read(*args, **kwargs)

    monkeypatch.setattr(stem_player.sf, "read", recorded_read)
    load_song(controller, "one")
    assert calls == ["stem-loader"] * 4
    assert controller.status_snapshot()["playing"]
    assert len(streams) == 1


def test_replacement_is_complete_starts_at_zero_and_keeps_gains(setup_player):
    """A same-rate swap changes one complete session and reuses the audio device."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    streams[0].render()
    old = controller._active
    controller.gains.set_gain("bass", 6)
    load_song(controller, "two")
    assert controller._active is not old
    assert old.player.position == 4
    assert controller._active.player.position == 0
    np.testing.assert_array_equal(controller._active.player.current, [0, 6, 0, 0])
    np.testing.assert_allclose(controller._active.player.stems, 0.04)
    assert controller._active.slot is old.slot
    assert len(streams) == 1
    assert controller.status_snapshot()["position_s"] == 0


@pytest.mark.parametrize("problem", ["missing", "frames", "rate", "bad_wav", "bad_id"])
def test_failed_load_preserves_song_position_and_arrays(setup_player, problem):
    """Invalid IDs, missing/unreadable files, and mismatches leave existing playback alone."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    streams[0].render()
    before = controller._active
    if problem == "missing":
        (root / "two" / "vocals.wav").unlink()
    elif problem in ("frames", "rate"):
        sf.write(root / "two" / "bass.wav", np.zeros((31 if problem == "frames" else 32, 2)),
                 16000 if problem == "rate" else 8000)
    elif problem == "bad_wav":
        (root / "two" / "bass.wav").write_bytes(b"not audio")
    controller.request_command({"cmd": "load", "song": "../x" if problem == "bad_id" else "two"})
    wait_for(controller, lambda: controller.error is not None)
    assert controller._active is before
    assert before.player.position == 4
    assert controller.status_snapshot()["playing"]
    assert isinstance(controller.status_snapshot()["error"], str)
    assert len(streams) == 1


def test_stop_unloads_arrays_and_retains_total_underruns(setup_player):
    """Stop releases the audio arrays and reports a null song with the lifetime counter."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    streams[0].render(underrun=True)
    arrays = weakref.ref(controller._active.player.stems)
    controller.request_command({"cmd": "stop"})
    controller.poll()
    gc.collect()
    assert arrays() is None
    assert streams[0].closed
    assert controller.status_snapshot() == {"song": None, "playing": False, "position_s": 0.0, "underruns": 1}
    assert not controller.finished.is_set()
    np.testing.assert_array_equal(streams[0].render(), 0)
    load_song(controller, "two")
    assert controller.status_snapshot()["underruns"] == 1


@pytest.mark.parametrize("new_command", [{"cmd": "stop"}, {"cmd": "load", "song": "two"}])
def test_slow_result_cannot_undo_newer_command(setup_player, new_command):
    """A generation number discards an in-flight load after stop or a newer load request."""
    controller, streams, root = setup_player
    started, release = threading.Event(), threading.Event()
    original = controller.loader

    def slow_loader(folder, gains):
        """Hold the first load to deterministically deliver a later command first."""
        if folder.name == "one":
            started.set()
            assert release.wait(timeout=3)
        return original(folder, gains)

    controller.loader = slow_loader
    try:
        controller.request_command({"cmd": "load", "song": "one"})
        controller.poll()
        assert started.wait(timeout=2)
        controller.request_command(new_command)
        controller.poll()
        release.set()
        if new_command["cmd"] == "load":
            wait_for(controller, lambda: controller.status_snapshot()["song"] == "two")
        else:
            # The sentinel job proves the worker has passed the canceled load.
            passed = threading.Event()
            old_load = controller._load_in_worker

            def track_job(*args):
                """Signal completion of a harmless stale job after the blocked load."""
                old_load(*args)
                passed.set()

            controller._load_in_worker = track_job
            controller._jobs.put((-1, "unused", True))
            assert passed.wait(timeout=2)
            controller.poll()
            assert controller.status_snapshot()["song"] is None
            assert streams == []
    finally:
        release.set()


def test_rate_change_failure_leaves_old_device_playing(setup_player, monkeypatch):
    """Failure to open a candidate at another sample rate cannot eject the existing song."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    old = controller._active
    for stem in stem_player.STEM_NAMES:
        sf.write(root / "two" / f"{stem}.wav", np.zeros((32, 2)), 16000)
    monkeypatch.setattr(playback.sd, "OutputStream", Mock(side_effect=RuntimeError("device busy")))
    controller.request_command({"cmd": "load", "song": "two"})
    wait_for(controller, lambda: controller.error is not None)
    assert controller._active is old
    assert not streams[0].closed
    assert "device busy" in controller.status_snapshot()["error"]


@pytest.mark.parametrize("positional", [False, True])
def test_end_of_song_and_callback_restrictions(setup_player, monkeypatch, positional):
    """Callbacks render only; the main loop drains EOF and optionally exits positional mode."""
    controller, streams, root = setup_player
    if positional:
        controller.request_initial(root / "one")
        wait_for(controller, lambda: controller._active is not None)
    else:
        load_song(controller, "one")
    forbidden = Mock(side_effect=AssertionError("forbidden callback operation"))
    with monkeypatch.context() as patcher:
        patcher.setattr("builtins.print", forbidden)
        patcher.setattr(stem_player.sf, "read", forbidden)
        patcher.setattr(controller._events, "put", forbidden)
        patcher.setattr(controller._active.player.finished, "set", forbidden)
        patcher.setattr(streams[0], "stop", forbidden)
        patcher.setattr(playback.LOGGER, "warning", forbidden)
        output = streams[0].render(frames=40)
    forbidden.assert_not_called()
    np.testing.assert_allclose(output[:32], 0.08)
    np.testing.assert_array_equal(output[32:], 0)
    assert not streams[0].closed
    controller.poll()
    assert streams[0].closed
    assert not controller.status_snapshot()["playing"]
    assert controller.status_snapshot()["position_s"] == 32 / 8000
    assert controller.finished.is_set() is positional


def test_error_is_status_only_and_success_clears_it(setup_player):
    """A malformed-message error preserves audio; a later successful operation clears it."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    active = controller._active
    controller.report_error("bad JSON\nfrom controller")
    assert controller.error is None  # MQTT only enqueues; normal poll records status.
    controller.poll()
    assert controller._active is active
    assert controller.status_snapshot()["error"] == "bad JSON from controller"
    load_song(controller, "two")
    assert "error" not in controller.status_snapshot()

def test_rate_change_success_closes_old_stream(setup_player):
    """A successful sample-rate change installs the new device and closes the old one."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    streams[0].render(underrun=True)
    for stem in stem_player.STEM_NAMES:
        sf.write(root / "two" / f"{stem}.wav", np.zeros((32, 2)), 16000)
    load_song(controller, "two")
    assert len(streams) == 2
    assert streams[0].closed
    assert streams[1].active
    assert controller._active.slot.sample_rate == 16000
    assert controller.status_snapshot()["underruns"] == 1


def test_initial_missing_folder_exits_with_status_error(setup_player):
    """The positional command still fails cleanly instead of waiting forever for input."""
    controller, streams, root = setup_player
    controller.request_initial(root / "missing")
    wait_for(controller, controller.finished.is_set)
    assert "does not exist" in controller.status_snapshot()["error"]
    assert controller.status_snapshot()["song"] is None
    assert streams == []


def test_remote_label_runs_in_poll_without_changing_playback(setup_player):
    """Queued labels reach the shared handler only during main-loop polling."""
    controller, streams, root = setup_player
    load_song(controller, "one")
    controller.gains.set_gain("bass", 6)
    active = controller._active
    publish = Mock(return_value=True)
    handler = Mock(side_effect=lambda: stem_player.handle_command("label", controller.gains, publish_label=publish))
    controller.request_command({"cmd": "label"})
    handler.assert_not_called()
    controller.poll(on_label=handler)
    handler.assert_called_once_with()
    publish.assert_called_once_with()
    assert controller._active is active and active.player.position == 0
    assert controller.gains.snapshot()[1] == 6
