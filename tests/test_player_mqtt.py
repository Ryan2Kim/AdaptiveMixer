"""Test player MQTT input, atomic gain snapshots, and status without real hardware."""

import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock, call

import numpy as np
import pytest

from player import mqtt_control, stem_player
from server import bridge


@pytest.fixture
def control(monkeypatch):
    """Create a real controller around a fake Paho client and simple player state."""
    client = Mock()
    client.subscribe.return_value = (mqtt_control.mqtt.MQTT_ERR_SUCCESS, 1)
    client.loop_start.return_value = mqtt_control.mqtt.MQTT_ERR_SUCCESS
    client.is_connected.return_value = True
    client.publish.return_value = Mock(rc=mqtt_control.mqtt.MQTT_ERR_SUCCESS)
    monkeypatch.setattr(mqtt_control.mqtt, "Client", Mock(return_value=client))
    player = SimpleNamespace(gains=stem_player.GainState(), underruns=3, finished=threading.Event())
    player.song = "song01"
    player.status_version = 0
    player.request_command = Mock()
    player.report_error = Mock()
    player.status_snapshot = lambda: {
        "song": player.song, "playing": not player.finished.is_set(),
        "position_s": 0.0, "underruns": player.underruns,
    }
    return mqtt_control.PlayerMQTT(player)


def test_v2_configuration_and_background_start(control):
    """Use Paho API v2 and loop_start rather than blocking terminal input."""
    mqtt_control.mqtt.Client.assert_called_once_with(
        callback_api_version=mqtt_control.mqtt.CallbackAPIVersion.VERSION2,
        reconnect_on_failure=True,
    )
    control.start("test-broker")
    control.client.connect_async.assert_called_once_with("test-broker", port=1883, keepalive=60)
    control.client.loop_start.assert_called_once()
    control.client.reconnect_delay_set.assert_called_once_with(min_delay=1, max_delay=30)
    assert control.client.on_message == control.on_message
    assert control.client.on_connect == control.on_connect
    assert control.client.on_disconnect == control.on_disconnect
    assert control.client.on_connect_fail == control.on_connect_fail


def test_background_start_error(control):
    """Report a network-thread startup failure instead of silently losing MQTT."""
    control.client.loop_start.return_value = mqtt_control.mqtt.MQTT_ERR_INVAL
    with pytest.raises(RuntimeError, match="background thread"):
        control.start("localhost")


def test_reconnect_restores_subscription(control):
    """Each successful connection must subscribe to the gain topic again."""
    for attempt in range(2):
        control.on_connect(control.client, None, None, SimpleNamespace(is_failure=False), None)
    assert control.client.subscribe.call_args_list == [call("mix/gains", qos=1), call("player/cmd", qos=1)] * 2


def test_rejected_connection_and_subscription_error(control, caplog):
    """Log failed connections and subscription requests without assuming success."""
    control.on_connect(control.client, None, None, SimpleNamespace(is_failure=True), None)
    control.client.subscribe.assert_not_called()
    assert "rejected" in caplog.text
    control.client.subscribe.return_value = (mqtt_control.mqtt.MQTT_ERR_NO_CONN, 1)
    control.on_connect(control.client, None, None, SimpleNamespace(is_failure=False), None)
    assert "subscription request failed" in caplog.text


def test_complete_gain_message_clamps_all_fields(control):
    """Replace the whole target set in stem order, clamping both range boundaries."""
    payload = {"other_db": 3.5, "vocals_db": -6, "bass_db": 100, "drums_db": -100}
    control.on_message(control.client, None, SimpleNamespace(
        topic="mix/gains", payload=json.dumps(payload).encode(),
    ))
    np.testing.assert_array_equal(control.player.gains.snapshot(), [-24, 12, -6, 3.5])


@pytest.mark.parametrize("payload", [
    b"\xff", b"{", b"[]", b"null", b'{"drums_db":0}',
    b'{"drums_db":0,"bass_db":"6","vocals_db":0,"other_db":0}',
    b'{"drums_db":0,"bass_db":true,"vocals_db":0,"other_db":0}',
    b'{"drums_db":0,"bass_db":NaN,"vocals_db":0,"other_db":0}',
    b'{"drums_db":0,"bass_db":Infinity,"vocals_db":0,"other_db":0}',
])
def test_bad_gain_messages_preserve_previous_targets(control, caplog, payload):
    """Malformed messages must produce a log line and leave the previous mix intact."""
    control.player.gains.set_gain("bass", 6)
    before = control.player.gains.snapshot()
    control.on_message(control.client, None, SimpleNamespace(topic="mix/gains", payload=payload))
    np.testing.assert_array_equal(control.player.gains.snapshot(), before)
    assert "Ignored malformed mix/gains" in caplog.text


def test_unexpected_topic_is_ignored(control, caplog):
    """Messages on other topics must not become gain updates."""
    control.on_message(control.client, None, SimpleNamespace(topic="context/mode", payload=b"workout"))
    np.testing.assert_array_equal(control.player.gains.snapshot(), np.zeros(4))
    assert "unexpected player MQTT topic" in caplog.text


def test_snapshots_do_not_wait_for_writers_lock():
    """An audio-side snapshot must finish even while another thread holds the writer lock."""
    gains = stem_player.GainState()
    copied = threading.Event()

    def read_snapshot():
        """Signal when the read completes, without trying to acquire the writer lock."""
        gains.snapshot()
        copied.set()

    with gains._lock:
        reader = threading.Thread(target=read_snapshot)
        reader.start()
        completed_while_locked = copied.wait(timeout=1)
    reader.join(timeout=1)
    assert completed_while_locked
    assert not reader.is_alive()


def test_concurrent_whole_array_updates_are_complete():
    """Concurrent readers may see either complete target set but never a partial one."""
    gains = stem_player.GainState()
    first = {"drums_db": 3, "bass_db": 6, "vocals_db": 0, "other_db": -2}
    second = {"drums_db": -2, "bass_db": -2, "vocals_db": -6, "other_db": 0}
    allowed = {(0, 0, 0, 0), tuple(first.values()), tuple(second.values())}

    def write_targets():
        """Repeatedly replace whole targets while the main test takes snapshots."""
        for index in range(500):
            gains.replace_gains(first if index % 2 == 0 else second)

    writer = threading.Thread(target=write_targets)
    writer.start()
    try:
        for index in range(500):
            assert tuple(gains.snapshot()) in allowed
    finally:
        writer.join(timeout=2)
    assert not writer.is_alive()


def test_bridge_outputs_reach_player_targets(control):
    """Route the real bridge callback into the real player handler using a fake broker."""
    publisher = Mock()

    def route(topic, payload, **options):
        """Deliver only the gain publication to the player's MQTT handler."""
        if topic == "mix/gains":
            control.on_message(control.client, None, SimpleNamespace(topic=topic, payload=payload.encode()))
        return SimpleNamespace(rc=mqtt_control.mqtt.MQTT_ERR_SUCCESS)

    publisher.publish.side_effect = route
    bridge.on_message(publisher, bridge.BridgeState(), SimpleNamespace(topic="context/mode", payload=b"workout"))
    np.testing.assert_array_equal(control.player.gains.snapshot(), [3, 6, 0, -2])


def test_status_timer_keeps_working_between_commands(control, monkeypatch):
    """Repeated console polls should publish immediately, then about once per second."""
    monkeypatch.setattr(mqtt_control.time, "monotonic", Mock(side_effect=[10, 10.5, 11, 11.9, 12.1]))
    for index in range(5):
        control.tick()
    assert control.client.publish.call_count == 3
    for publication in control.client.publish.call_args_list:
        assert publication.args[0] == "player/status"
        assert json.loads(publication.args[1]) == {"song": "song01", "playing": True, "position_s": 0.0, "underruns": 3}
        assert publication.kwargs == {"qos": 0, "retain": False}


def test_status_completion_and_offline_behavior(control):
    """Report completion accurately and avoid building an offline telemetry backlog."""
    control.player.finished.set()
    control.tick()
    assert json.loads(control.client.publish.call_args.args[1])["playing"] is False
    control.client.publish.reset_mock()
    control.client.is_connected.return_value = False
    assert control.publish_status(True) is None
    control.client.publish.assert_not_called()


@pytest.mark.parametrize("wait_error", [False, True])
def test_final_status_and_network_cleanup(control, caplog, wait_error):
    """Always disconnect and join the network thread, even if final sending fails."""
    result = control.client.publish.return_value
    if wait_error:
        result.wait_for_publish.side_effect = RuntimeError("test disconnect")
    control.stop()
    assert json.loads(control.client.publish.call_args.args[1])["playing"] is False
    result.wait_for_publish.assert_called_once_with(timeout=1.0)
    control.client.disconnect.assert_called_once()
    control.client.loop_stop.assert_called_once()
    if wait_error:
        assert "Could not send final player status" in caplog.text


def test_connection_and_publish_errors_are_logged(control, caplog):
    """Connection failures and status-publish errors should be visible outside audio."""
    control.on_connect_fail(control.client, None)
    control.on_disconnect(control.client, None, None, SimpleNamespace(is_failure=True), None)
    control.client.publish.return_value.rc = mqtt_control.mqtt.MQTT_ERR_NO_CONN
    control.publish_status(True)
    assert "connection failed" in caplog.text
    assert "disconnected" in caplog.text
    assert "publish returned error" in caplog.text


def test_publish_label_uses_song_and_target_snapshot(control):
    """Labels contain target dB gains, not intermediate smoothed gains or audio samples."""
    control.player.gains.replace_gains({"drums_db": 1, "bass_db": 6, "vocals_db": -8, "other_db": 0})
    control.player.current = np.full(4, -12.0)
    assert control.publish_label() is True
    publication = control.client.publish.call_args
    assert publication.args[0] == "feedback/label"
    assert json.loads(publication.args[1]) == {
        "song": "song01", "gains": {"drums_db": 1.0, "bass_db": 6.0, "vocals_db": -8.0, "other_db": 0.0},
    }
    assert publication.kwargs == {"qos": 1, "retain": False}


def test_offline_label_is_not_queued(control, caplog):
    """Do not save an approval for later delivery when the broker is already offline."""
    control.client.is_connected.return_value = False
    assert control.publish_label() is False
    control.client.publish.assert_not_called()
    assert "Cannot send label" in caplog.text


def test_failed_label_publish_is_reported(control, caplog):
    """A request error must not be printed as a successful save."""
    control.client.publish.return_value.rc = mqtt_control.mqtt.MQTT_ERR_NO_CONN
    assert control.publish_label() is False
    assert "Feedback label publish returned error" in caplog.text


def test_load_and_stop_only_enqueue_in_mqtt_thread(control):
    """Control messages enqueue small dictionaries instead of loading WAVs in Paho."""
    for command in ({"cmd": "load", "song": "next_song"}, {"cmd": "stop"}):
        control.on_message(control.client, None, SimpleNamespace(
            topic="player/cmd", payload=json.dumps(command).encode(),
        ))
        control.player.request_command.assert_called_with(command)
    control.player.report_error.assert_not_called()


@pytest.mark.parametrize("payload", [b"{", b'{"cmd":"load","song":"../x"}'])
def test_bad_command_queues_status_error_without_changing_song(control, payload):
    """Malformed commands become main-loop status errors and never reach the loader."""
    control.on_message(control.client, None, SimpleNamespace(topic="player/cmd", payload=payload))
    control.player.report_error.assert_called_once()
    control.player.request_command.assert_not_called()
    assert control.player.song == "song01"


def test_label_uses_replacement_song_and_rejects_idle(control):
    """Labels follow the currently installed song, including after a remote replacement."""
    control.player.song = "new_song"
    assert control.publish_label()
    assert json.loads(control.client.publish.call_args.args[1])["song"] == "new_song"
    control.player.song = None
    control.client.publish.reset_mock()
    assert not control.publish_label()
    control.client.publish.assert_not_called()


def test_error_and_idle_status_are_published_promptly(control, monkeypatch):
    """A state change sends status before the next periodic deadline, only from tick."""
    monkeypatch.setattr(mqtt_control.time, "monotonic", lambda: 10)
    control.tick()
    control.player.song = None
    control.player.status_version += 1
    control.player.status_snapshot = lambda: {
        "song": None, "playing": False, "position_s": 0.0, "underruns": 3, "error": "missing drums.wav",
    }
    control.tick()
    assert control.client.publish.call_count == 2
    assert json.loads(control.client.publish.call_args.args[1])["error"] == "missing drums.wav"


def test_remote_label_only_queues_for_the_main_thread(control):
    """The network thread validates label but never publishes feedback directly."""
    control.on_message(control.client, None, SimpleNamespace(topic="player/cmd", payload=b'{"cmd":"label"}'))
    control.player.request_command.assert_called_once_with({"cmd": "label"})
    control.client.publish.assert_not_called()
