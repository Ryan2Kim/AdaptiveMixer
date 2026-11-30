"""Test MQTT callbacks with a fake client; no live broker is contacted."""

import json
import logging
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from server import bridge
from server.presets import gains_for_mode


@pytest.fixture
def client():
    """Provide successful subscription and publish results without using the network."""
    fake = Mock()
    fake.subscribe.return_value = (bridge.mqtt.MQTT_ERR_SUCCESS, 1)
    fake.publish.return_value = SimpleNamespace(rc=bridge.mqtt.MQTT_ERR_SUCCESS)
    return fake


@pytest.mark.parametrize("mode", ["casual", "workout", "focus"])
def test_valid_mode_publishes_both_messages(client, mode):
    """A valid text mode must queue gain JSON and the corresponding device command."""
    message = SimpleNamespace(topic="context/mode", payload=f" {mode}\n".encode())
    bridge.on_message(client, None, message)
    assert client.publish.call_count == 2
    gains_call, command_call = client.publish.call_args_list
    assert gains_call.args[0] == "mix/gains"
    assert json.loads(gains_call.args[1]) == gains_for_mode(mode)
    assert gains_call.kwargs == {"qos": 1, "retain": False}
    assert command_call == call("device/cmd", f"mode:{mode}", qos=1, retain=False)


@pytest.mark.parametrize("payload", [b"", b"sleep", b'{"mode":"focus"}', b"\xff", b"focus\nworkout", b"WORKOUT"])
def test_malformed_or_unknown_modes_are_ignored(client, caplog, payload):
    """Untrusted text must never produce gain or device messages when invalid."""
    bridge.on_message(client, None, SimpleNamespace(topic="context/mode", payload=payload))
    client.publish.assert_not_called()
    assert "Ignored" in caplog.text


def test_other_topics_are_ignored(client, caplog):
    """The bridge must not interpret messages from unrelated topics as contexts."""
    bridge.on_message(client, None, SimpleNamespace(topic="other/topic", payload=b"focus"))
    client.publish.assert_not_called()
    assert "unexpected topic" in caplog.text


def test_invalid_preset_is_not_published(client, caplog, monkeypatch):
    """Validate preset data too so an accidental table edit cannot send unsafe gains."""
    monkeypatch.setattr(bridge, "gains_for_mode", lambda mode: {"bass_db": "bad"})
    bridge.on_message(client, None, SimpleNamespace(topic="context/mode", payload=b"focus"))
    client.publish.assert_not_called()
    assert "invalid preset gains" in caplog.text


def test_subscribe_after_each_connection(client, caplog):
    """Reconnecting must restore the context subscription inside on_connect."""
    caplog.set_level(logging.INFO)
    for connection in range(2):
        bridge.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
    assert client.subscribe.call_args_list == [call("context/mode", qos=1)] * 2
    assert "Connected to MQTT broker" in caplog.text


def test_rejected_connection(client, caplog):
    """A rejected connection must be logged without trying to subscribe."""
    bridge.on_connect(client, None, None, SimpleNamespace(is_failure=True), None)
    client.subscribe.assert_not_called()
    assert "rejected" in caplog.text


def test_subscription_error(client, caplog):
    """Report failed subscription requests instead of claiming they succeeded."""
    client.subscribe.return_value = (bridge.mqtt.MQTT_ERR_NO_CONN, 1)
    bridge.on_connect(client, None, None, SimpleNamespace(is_failure=False), None)
    assert "Subscription request failed" in caplog.text


@pytest.mark.parametrize("failure", [False, True])
def test_disconnect_logging(client, caplog, failure):
    """Log disconnections with the callback API v2 argument order."""
    caplog.set_level(logging.INFO)
    bridge.on_disconnect(client, None, None, SimpleNamespace(is_failure=failure), None)
    assert "MQTT disconnected" in caplog.text
    assert ("automatic reconnect" in caplog.text) == failure


def test_client_uses_v2_and_reconnect_settings(client, monkeypatch):
    """Keep the Paho callback API and retry settings explicit and testable."""
    constructor = Mock(return_value=client)
    monkeypatch.setattr(bridge.mqtt, "Client", constructor)
    assert bridge.create_client() is client
    constructor.assert_called_once_with(
        callback_api_version=bridge.mqtt.CallbackAPIVersion.VERSION2,
        reconnect_on_failure=True,
    )
    assert client.on_connect is bridge.on_connect
    assert client.on_connect_fail is bridge.on_connect_fail
    assert client.on_disconnect is bridge.on_disconnect
    assert client.on_message is bridge.on_message
    client.reconnect_delay_set.assert_called_once_with(min_delay=1, max_delay=30)
    client.enable_logger.assert_called_once_with(bridge.LOGGER)


def test_publish_error_is_logged(client, caplog):
    """A failed publish request must appear in the log."""
    client.publish.return_value = SimpleNamespace(rc=bridge.mqtt.MQTT_ERR_NO_CONN)
    bridge.on_message(client, None, SimpleNamespace(topic="context/mode", payload=b"casual"))
    assert "returned error code" in caplog.text


@pytest.mark.parametrize("outcome", [None, KeyboardInterrupt(), OSError("test failure")])
def test_main_retry_loop_and_shutdown(client, monkeypatch, caplog, outcome):
    """Retry initial connections and disconnect on normal exit, Ctrl+C, or an error."""
    monkeypatch.setattr(bridge, "create_client", Mock(return_value=client))
    client.loop_forever.side_effect = outcome
    expected = 1 if isinstance(outcome, OSError) else 0
    assert bridge.main(["--broker", "test-broker"]) == expected
    client.connect_async.assert_called_once_with("test-broker", port=1883, keepalive=60)
    client.loop_forever.assert_called_once_with(retry_first_connection=True)
    client.disconnect.assert_called_once()


def test_failed_connection_attempt_is_logged(client, caplog):
    """Explain that a failed TCP connection will be retried automatically."""
    bridge.on_connect_fail(client, None)
    assert "connection attempt failed" in caplog.text
