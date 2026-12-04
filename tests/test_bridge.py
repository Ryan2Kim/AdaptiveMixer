"""Bridge tests use fake MQTT clients and temporary simulated feedback/model files."""

import csv
import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from server import bridge
from server.feedback import build_label_row
from server.model import FEATURES, GainModel, preset_gains
from server.presets import GAIN_KEYS
from server.training import CSV_COLUMNS, load_rows


@pytest.fixture
def client():
    """Provide successful MQTT requests without a network connection."""
    fake = Mock()
    fake.subscribe.return_value = (bridge.mqtt.MQTT_ERR_SUCCESS, 1)
    fake.publish.return_value = SimpleNamespace(rc=bridge.mqtt.MQTT_ERR_SUCCESS)
    return fake


@pytest.fixture
def state(tmp_path):
    """Keep file operations temporary and install one valid song feature record."""
    result = bridge.BridgeState(tmp_path / "features.json", tmp_path / "model.joblib", tmp_path / "mixes.csv")
    result.feature_cache = {"song01": dict(zip(FEATURES, [120, 0.8, 0.3, 0.4, 0.2, 0.1]))}
    return result


@pytest.mark.parametrize("mode", ["casual", "workout", "focus", "karaoke"])
def test_valid_mode_publishes_both_messages(client, state, mode):
    """A first valid context selects gains and queues the existing device command."""
    bridge.on_message(client, state, SimpleNamespace(topic="context/mode", payload=f" {mode}\n".encode()))
    assert client.publish.call_count == 2
    gains_call, command_call = client.publish.call_args_list
    assert gains_call.args[0] == "mix/gains"
    assert json.loads(gains_call.args[1]) == preset_gains(mode)
    assert gains_call.kwargs == {"qos": 1, "retain": False}
    assert command_call == call("device/cmd", f"mode:{mode}", qos=1, retain=False)
    assert state.context == mode


@pytest.mark.parametrize("payload", [b"", b"sleep", b'{"mode":"focus"}', b"\xff", b"focus\nworkout", b"WORKOUT"])
def test_bad_modes_preserve_last_context(client, state, caplog, payload):
    """An invalid mode must neither publish nor erase the last valid context."""
    state.context = "workout"
    bridge.on_message(client, state, SimpleNamespace(topic="context/mode", payload=payload))
    client.publish.assert_not_called()
    assert state.context == "workout"
    assert "Ignored" in caplog.text


def test_other_topics_are_ignored(client, state, caplog):
    """An unrelated topic must not affect selections or training data."""
    bridge.on_message(client, state, SimpleNamespace(topic="other/topic", payload=b"focus"))
    client.publish.assert_not_called()
    assert "unexpected topic" in caplog.text


def test_prediction_failure_uses_preset(client, state, caplog, monkeypatch):
    """An invalid learned gain set must fall back to the valid context preset."""
    monkeypatch.setattr(bridge, "choose_gains", Mock(return_value={"bass_db": "bad"}))
    bridge.on_message(client, state, SimpleNamespace(topic="context/mode", payload=b"focus"))
    assert json.loads(client.publish.call_args_list[0].args[1]) == preset_gains("focus")
    assert "Prediction failed" in caplog.text


def test_subscribe_after_each_connection(client, state, caplog):
    """All four subscriptions belong in on_connect so reconnects restore them."""
    caplog.set_level(logging.INFO)
    for connection in range(2):
        bridge.on_connect(client, state, None, SimpleNamespace(is_failure=False), None)
    assert client.subscribe.call_args_list == [call(topic, qos=1) for topic in bridge.TOPICS] * 2
    assert "Connected to MQTT broker" in caplog.text


def test_reconnect_republishes_active_selection(client, state):
    """After a disconnect, send the remembered selection again even without a new song."""
    state.context = "workout"
    bridge.on_connect(client, state, None, SimpleNamespace(is_failure=False), None)
    assert json.loads(client.publish.call_args_list[0].args[1]) == preset_gains("workout")


def test_rejected_connection_and_subscription_error(client, state, caplog):
    """Log rejected connections and failed requests without claiming success."""
    bridge.on_connect(client, state, None, SimpleNamespace(is_failure=True), None)
    client.subscribe.assert_not_called()
    assert "rejected" in caplog.text
    client.subscribe.return_value = (bridge.mqtt.MQTT_ERR_NO_CONN, 1)
    bridge.on_connect(client, state, None, SimpleNamespace(is_failure=False), None)
    assert "Subscription request failed" in caplog.text


@pytest.mark.parametrize("failure", [False, True])
def test_disconnect_logging(client, state, caplog, failure):
    """Preserve callback API v2 disconnection logging."""
    caplog.set_level(logging.INFO)
    bridge.on_disconnect(client, state, None, SimpleNamespace(is_failure=failure), None)
    assert "MQTT disconnected" in caplog.text
    assert ("automatic reconnect" in caplog.text) == failure


def test_client_uses_v2_state_and_reconnect(client, state, monkeypatch):
    """Pass persistent bridge state through Paho userdata rather than a global singleton."""
    constructor = Mock(return_value=client)
    monkeypatch.setattr(bridge.mqtt, "Client", constructor)
    assert bridge.create_client(state) is client
    constructor.assert_called_once_with(
        callback_api_version=bridge.mqtt.CallbackAPIVersion.VERSION2,
        reconnect_on_failure=True, userdata=state,
    )
    assert client.on_connect is bridge.on_connect
    assert client.on_connect_fail is bridge.on_connect_fail
    assert client.on_disconnect is bridge.on_disconnect
    assert client.on_message is bridge.on_message
    client.reconnect_delay_set.assert_called_once_with(min_delay=1, max_delay=30)
    client.enable_logger.assert_called_once_with(bridge.LOGGER)


def test_publish_error_is_logged(client, state, caplog):
    """A failed publish request should remain visible in the logs."""
    client.publish.return_value = SimpleNamespace(rc=bridge.mqtt.MQTT_ERR_NO_CONN)
    bridge.on_message(client, state, SimpleNamespace(topic="context/mode", payload=b"casual"))
    assert "returned error code" in caplog.text


@pytest.mark.parametrize("outcome", [None, KeyboardInterrupt(), OSError("test failure")])
def test_main_loads_before_connect_and_cleans_up(client, state, monkeypatch, outcome):
    """Startup loads files before constructing a reconnecting client, and always disconnects."""
    state.reload_files = Mock()
    monkeypatch.setattr(bridge, "BridgeState", Mock(return_value=state))
    factory = Mock(return_value=client)
    monkeypatch.setattr(bridge, "create_client", factory)
    client.loop_forever.side_effect = outcome
    assert bridge.main(["--broker", "test-broker"]) == (1 if isinstance(outcome, OSError) else 0)
    state.reload_files.assert_called_once()
    factory.assert_called_once_with(state)
    client.connect_async.assert_called_once_with("test-broker", port=1883, keepalive=60)
    client.loop_forever.assert_called_once_with(retry_first_connection=True)
    client.disconnect.assert_called_once()


def test_failed_connection_attempt_is_logged(client, state, caplog):
    """Keep failed TCP connection attempts visible while retries continue."""
    bridge.on_connect_fail(client, state)
    assert "connection attempt failed" in caplog.text


def test_song_change_selects_model_and_heartbeats_do_not_reset_gains(client, state, caplog):
    """Only a changed song/context should publish, so status cannot undo manual gains."""
    state.context = "workout"
    state.model = Mock(spec=GainModel)
    state.model.predict.return_value = dict(zip(GAIN_KEYS, [1, 2, -3, 0]))
    message = SimpleNamespace(topic="player/status", payload=b'{"song":"song01","underruns":0}')
    bridge.on_message(client, state, message)
    state.model.predict.assert_called_once_with("workout", state.feature_cache["song01"])
    assert state.song == "song01"
    assert json.loads(client.publish.call_args_list[0].args[1])["bass_db"] == 2
    client.publish.reset_mock()
    message.payload = b'{"song":"song01","underruns":99,"playing":false}'
    bridge.on_message(client, state, message)
    bridge.on_message(client, state, SimpleNamespace(topic="context/mode", payload=b"workout"))
    client.publish.assert_not_called()
    # Changing between prepared songs must use the new song's own features.
    state.feature_cache["song02"] = {**state.feature_cache["song01"], "tempo_bpm": 90}
    state.model.predict.return_value = dict(zip(GAIN_KEYS, [3, 4, -5, 1]))
    message.payload = b'{"song":"song02"}'
    bridge.on_message(client, state, message)
    state.model.predict.assert_called_with("workout", state.feature_cache["song02"])
    assert state.song == "song02"
    assert json.loads(client.publish.call_args_list[0].args[1])["bass_db"] == 4
    client.publish.reset_mock()
    state.model.predict.reset_mock()
    message.payload = b'{"song":"unknown"}'
    bridge.on_message(client, state, message)
    assert json.loads(client.publish.call_args_list[0].args[1]) == preset_gains("workout")
    state.model.predict.assert_not_called()
    assert "missing" in caplog.text and "unknown" in caplog.text and "workout preset" in caplog.text


@pytest.mark.parametrize("payload", [b"{", b"null", b"[]", b"{}", b'{"song":42}', b"\xff"])
def test_bad_status_is_ignored(client, state, caplog, payload):
    """Malformed status must preserve the song and avoid republishing gains."""
    state.song = "song01"
    bridge.on_message(client, state, SimpleNamespace(topic="player/status", payload=payload))
    assert state.song == "song01"
    client.publish.assert_not_called()
    assert "Ignored player/status" in caplog.text


def test_reload_files_and_reply_without_training(client, state, monkeypatch):
    """The retrain topic reloads existing artifacts and republishes; it never calls fit."""
    cache = state.feature_cache
    state.features_path.write_text(json.dumps(cache))
    rows = [{"context": "casual", **cache["song01"], **dict.fromkeys(GAIN_KEYS, 1), "source": "synthetic"}] * 10
    fitted = GainModel().fit(rows)
    fitted.save(state.model_path)
    original_bytes = state.model_path.read_bytes()
    state.context, state.song = "focus", "song01"
    fit = Mock(side_effect=AssertionError("reload must not fit a model"))
    monkeypatch.setattr(GainModel, "fit", fit)
    bridge.on_message(client, state, SimpleNamespace(topic="model/retrain", payload=b""))
    fit.assert_not_called()
    assert state.model_path.read_bytes() == original_bytes
    assert state.model_status() == {"trained": True, "n_rows": 10}
    messages = {item.args[0]: item.args[1] for item in client.publish.call_args_list}
    assert json.loads(messages["model/status"]) == {"trained": True, "n_rows": 10}
    assert json.loads(messages["mix/gains"]) == state.model.predict("focus", cache["song01"])
    assert state.context == "focus" and state.song == "song01"


def test_missing_and_corrupt_files_use_fallback(state, caplog):
    """Unavailable artifacts must leave a usable preset-only bridge with clear logs."""
    state.reload_files()
    assert state.feature_cache == {}
    assert state.model_status() == {"trained": False, "n_rows": 0}
    assert "Cannot load saved features" in caplog.text
    state.features_path.write_text(json.dumps({"bad_song": {"tempo_bpm": 120}}))
    state.model_path.write_text("not a joblib model")
    state.reload_files()
    assert state.feature_cache == {}
    assert state.model_status() == {"trained": False, "n_rows": 0}
    assert "Skipped feature record" in caplog.text
    assert "Cannot load saved model" in caplog.text


def test_small_model_status_is_not_ready(state):
    """A fitted nine-row pipeline still reports learned predictions disabled."""
    features = state.feature_cache["song01"]
    state.model.fit([{"context": "casual", **features, **dict.fromkeys(GAIN_KEYS, 0)}] * 9)
    assert state.model_status() == {"trained": False, "n_rows": 9}


def test_approved_labels_append_real_rows_with_one_header(client, state):
    """Two simulated approvals append rows compatible with the real-only CSV loader."""
    state.context = "workout"
    state.song = "different_status_song"
    payload = {"song": "song01", "gains": dict(zip(GAIN_KEYS, [1, 2, -3, 4]))}
    message = SimpleNamespace(topic="feedback/label", payload=json.dumps(payload).encode(), retain=False)
    bridge.on_message(client, state, message)
    bridge.on_message(client, state, message)
    with state.training_path.open(newline="") as file:
        reader = csv.DictReader(file)
        assert tuple(reader.fieldnames) == CSV_COLUMNS
        rows = list(reader)
    assert len(rows) == 2
    assert all(row["source"] == "real" and row["context"] == "workout" for row in rows)
    assert all(row["song_id"] == "song01" for row in rows)
    assert all(row["timestamp"].endswith("+00:00") for row in rows)
    loaded, skipped = load_rows(state.training_path)
    assert len(loaded) == 2 and skipped == {"synthetic": 0, "karaoke": 0}
    client.publish.assert_not_called()  # Approval must not reset the chosen gains.


@pytest.mark.parametrize("problem,reason", [
    ("karaoke", "karaoke"), ("no_context", "no valid"), ("missing_features", "missing"),
    ("out_of_range", "outside"), ("retained", "retained"), ("bad_json", "Ignored"),
])
def test_rejected_feedback_never_creates_csv(client, state, caplog, problem, reason):
    """Explain rejection and avoid writing partially validated real feedback."""
    state.context = "casual"
    payload = {"song": "song01", "gains": dict.fromkeys(GAIN_KEYS, 0)}
    if problem == "karaoke":
        state.context = "karaoke"
    elif problem == "no_context":
        state.context = None
    elif problem == "missing_features":
        state.feature_cache = {}
    elif problem == "out_of_range":
        payload["gains"]["bass_db"] = 13
    message = SimpleNamespace(topic="feedback/label", payload=json.dumps(payload).encode(), retain=problem == "retained")
    if problem == "bad_json":
        message.payload = b"{"
    bridge.on_message(client, state, message)
    assert not state.training_path.exists()
    assert reason in caplog.text


def test_csv_header_error_is_logged_without_changing_file(client, state, caplog):
    """Do not append to an incompatible CSV header and corrupt column alignment."""
    state.context = "focus"
    state.training_path.write_text("wrong,header\n")
    payload = {"song": "song01", "gains": dict.fromkeys(GAIN_KEYS, 0)}
    bridge.on_message(client, state, SimpleNamespace(topic="feedback/label", payload=json.dumps(payload).encode()))
    assert state.training_path.read_text() == "wrong,header\n"
    assert "header does not match" in caplog.text


def test_append_handles_empty_file_and_missing_final_newline(state):
    """Write a header into an empty file and separate a hand-edited last row safely."""
    state.training_path.touch()
    payload = {"song": "song01", "gains": dict.fromkeys(GAIN_KEYS, 0)}
    row = build_label_row("focus", payload, state.feature_cache, "timestamp")
    bridge.append_label_row(row, state.training_path)
    state.training_path.write_text(state.training_path.read_text().rstrip("\r\n"))
    bridge.append_label_row(row, state.training_path)
    with state.training_path.open(newline="") as file:
        rows = list(csv.DictReader(file))
    assert len(rows) == 2
    assert all(row["context"] == "focus" for row in rows)


def test_same_song_player_restart_receives_gains_once(client, state):
    """A stopped-to-playing transition refreshes gains, but steady heartbeats do not."""
    state.context, state.song, state.playing = "focus", "song01", False
    message = SimpleNamespace(topic="player/status", payload=b'{"song":"song01","playing":true}')
    bridge.on_message(client, state, message)
    assert client.publish.call_count == 2
    client.publish.reset_mock()
    bridge.on_message(client, state, message)
    client.publish.assert_not_called()


@pytest.mark.parametrize("playing", [False, True])
def test_null_song_clears_tracking_without_selecting_or_publishing(client, state, monkeypatch, playing):
    """Idle status clears the remembered song without a lookup, even with playing=true."""
    state.context, state.song, state.playing = "workout", "song01", False
    choose = Mock(side_effect=AssertionError("idle status must not select gains"))
    monkeypatch.setattr(bridge, "choose_gains", choose)
    message = SimpleNamespace(topic="player/status", payload=json.dumps({"song": None, "playing": playing}).encode())
    bridge.on_message(client, state, message)
    bridge.on_message(client, state, message)
    assert state.song is None
    assert state.playing is playing
    choose.assert_not_called()
    client.publish.assert_not_called()


def test_song_is_remembered_until_context_arrives(client, state):
    """An early song update waits for a known context, which then uses the remembered song."""
    state.model = Mock(spec=GainModel)
    state.model.predict.return_value = dict(zip(GAIN_KEYS, [1, 2, -3, 0]))
    bridge.on_message(client, state, SimpleNamespace(topic="player/status", payload=b'{"song":"song01","playing":true}'))
    assert state.song == "song01" and state.context is None
    state.model.predict.assert_not_called()
    client.publish.assert_not_called()
    bridge.on_message(client, state, SimpleNamespace(topic="context/mode", payload=b"focus"))
    state.model.predict.assert_called_once_with("focus", state.feature_cache["song01"])
    assert json.loads(client.publish.call_args_list[0].args[1]) == dict(zip(GAIN_KEYS, [1, 2, -3, 0]))


@pytest.mark.parametrize("song", ["song01", "unknown"])
def test_song_change_keeps_karaoke_fixed_without_feature_lookup(client, state, monkeypatch, caplog, song):
    """Karaoke uses its fixed rule even when the new song has no cached features."""
    state.context = "karaoke"
    state.model = Mock(spec=GainModel)
    lookup = Mock(side_effect=AssertionError("karaoke must not look up features"))
    monkeypatch.setattr("server.feedback.features_for_song", lookup)
    message = SimpleNamespace(topic="player/status", payload=json.dumps({"song": song, "playing": True}).encode())
    bridge.on_message(client, state, message)
    assert state.song == song
    assert json.loads(client.publish.call_args_list[0].args[1]) == preset_gains("karaoke")
    state.model.predict.assert_not_called()
    lookup.assert_not_called()
    assert not caplog.records
