"""Forward context presets over MQTT: python server/bridge.py --broker localhost."""

import argparse
import json
import logging

import paho.mqtt.client as mqtt

# Support launching this file directly and importing it in tests.
if __package__:
    from .presets import gains_for_mode, validate_gains
else:
    from presets import gains_for_mode, validate_gains

LOGGER = logging.getLogger(__name__)


def on_connect(client, userdata, connect_flags, reason_code, properties):
    """Log each connection and subscribe again after every successful reconnect."""
    if reason_code.is_failure:
        LOGGER.error("Broker rejected the connection: %s", reason_code)
        return
    LOGGER.info("Connected to MQTT broker: %s", reason_code)
    result, message_id = client.subscribe("context/mode", qos=1)
    if result != mqtt.MQTT_ERR_SUCCESS:
        LOGGER.error("Subscription request failed: %s", result)
    else:
        LOGGER.info("Requested context/mode subscription (QoS 1, id %s)", message_id)


def on_connect_fail(client, userdata):
    """Report failed connection attempts; the network loop will keep retrying."""
    LOGGER.warning("MQTT connection attempt failed; automatic retry is enabled")


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    """Log normal shutdowns and unexpected disconnections using callback API v2."""
    if reason_code.is_failure:
        LOGGER.warning("MQTT disconnected: %s; automatic reconnect is enabled", reason_code)
    else:
        LOGGER.info("MQTT disconnected: %s", reason_code)


def on_message(client, userdata, message):
    """Validate a plain-text context and queue its gain JSON and device command."""
    if message.topic != "context/mode":
        LOGGER.warning("Ignored unexpected topic: %r", message.topic)
        return
    try:
        mode = message.payload.decode("utf-8").strip()
    except UnicodeDecodeError:
        LOGGER.warning("Ignored context/mode message with invalid UTF-8")
        return
    gains = gains_for_mode(mode)
    if gains is None:
        LOGGER.warning("Ignored unknown or malformed mode: %r", mode[:80])
        return
    gains = validate_gains(gains)
    if gains is None:
        LOGGER.error("Ignored invalid preset gains for mode %r", mode)
        return

    # Queue small control messages only. Never send audio or wait for delivery here.
    messages = (
        ("mix/gains", json.dumps(gains, allow_nan=False)),
        ("device/cmd", f"mode:{mode}"),
    )
    for topic, payload in messages:
        result = client.publish(topic, payload, qos=1, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.error("Publish request for %s returned error code %s", topic, result.rc)
        else:
            LOGGER.info("Queued %s for %s", topic, mode)


def create_client():
    """Build a Paho 2.x client with v2 callbacks and automatic reconnect delays."""
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        reconnect_on_failure=True,
    )
    client.on_connect = on_connect
    client.on_connect_fail = on_connect_fail
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.enable_logger(LOGGER)
    return client


def main(argv=None):
    """Connect on port 1883 and service MQTT messages until the user presses Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker", default="localhost", help="broker host (default: localhost)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    client = create_client()
    try:
        LOGGER.info("Connecting to %s:1883", args.broker)
        # Async connection plus retry_first_connection also handles a broker starting late.
        client.connect_async(args.broker, port=1883, keepalive=60)
        client.loop_forever(retry_first_connection=True)
        return 0
    except KeyboardInterrupt:
        LOGGER.info("Stopping MQTT bridge")
        return 0
    except (OSError, ValueError) as error:
        LOGGER.error("MQTT bridge failed: %s", error)
        return 1
    finally:
        client.disconnect()


if __name__ == "__main__":
    raise SystemExit(main())
