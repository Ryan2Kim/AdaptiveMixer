"""MQTT gain input and status output, kept outside the audio callback."""

import json
import logging
import time

import paho.mqtt.client as mqtt

from server.presets import GAIN_KEYS
from player.commands import parse_command

LOGGER = logging.getLogger(__name__)


class PlayerMQTT:
    """Run Paho in its own thread while the main thread schedules status messages."""

    def __init__(self, player):
        """Keep the player state and configure a reconnecting Paho API v2 client."""
        self.player = player
        self.next_status = 0.0
        self.last_status_version = None
        self.client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            reconnect_on_failure=True,
        )
        self.client.on_connect = self.on_connect
        self.client.on_connect_fail = self.on_connect_fail
        self.client.on_disconnect = self.on_disconnect
        self.client.on_message = self.on_message
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.enable_logger(LOGGER)

    def start(self, broker):
        """Start connection attempts in the background so terminal input stays usable."""
        LOGGER.info("Connecting player to %s:1883", broker)
        self.client.connect_async(broker, port=1883, keepalive=60)
        result = self.client.loop_start()
        if result != mqtt.MQTT_ERR_SUCCESS:
            raise RuntimeError(f"Could not start MQTT background thread: {result}")

    def on_connect(self, client, userdata, connect_flags, reason_code, properties):
        """Subscribe after every successful connection, including reconnects."""
        if reason_code.is_failure:
            LOGGER.error("Player MQTT connection rejected: %s", reason_code)
            return
        LOGGER.info("Player connected to MQTT broker: %s", reason_code)
        for topic in ("mix/gains", "player/cmd"):
            result, message_id = client.subscribe(topic, qos=1)
            if result != mqtt.MQTT_ERR_SUCCESS:
                LOGGER.error("Player %s subscription request failed: %s", topic, result)
            else:
                LOGGER.info("Requested %s subscription (id %s)", topic, message_id)

    def on_connect_fail(self, client, userdata):
        """Log a failed attempt while Paho continues trying in its background thread."""
        LOGGER.warning("Player MQTT connection failed; retrying in the background")

    def on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties):
        """Log normal shutdown or a lost connection without stopping local playback."""
        if reason_code.is_failure:
            LOGGER.warning("Player MQTT disconnected: %s; reconnect is enabled", reason_code)
        else:
            LOGGER.info("Player MQTT disconnected: %s", reason_code)

    def on_message(self, client, userdata, message):
        """Parse JSON and replace all four targets only after complete validation."""
        if message.topic == "player/cmd":
            try:
                command = parse_command(message.payload)
            except ValueError as error:
                LOGGER.warning("Ignored malformed player/cmd message: %s", error)
                self.player.report_error(error)
                return
            # Queue only: neither WAV loading nor device control runs in Paho's thread.
            self.player.request_command(command)
            return
        if message.topic != "mix/gains":
            LOGGER.warning("Ignored unexpected player MQTT topic: %r", message.topic)
            return
        try:
            payload = json.loads(message.payload.decode("utf-8"))
            self.player.gains.replace_gains(payload)
        except (UnicodeDecodeError, ValueError, RecursionError) as error:
            LOGGER.warning("Ignored malformed mix/gains message: %s", error)
            self.player.report_error(error)
            return
        LOGGER.info("Applied MQTT target gains")

    def publish_label(self):
        """Queue a main-thread approval event using one complete snapshot of target dB gains."""
        if not self.client.is_connected():
            LOGGER.warning("Cannot send label while MQTT is disconnected")
            return False
        song = self.player.status_snapshot()["song"]
        if song is None:
            LOGGER.warning("Cannot send label without a loaded song")
            return False
        targets = self.player.gains.snapshot()
        payload = {
            "song": song,
            "gains": {key: float(value) for key, value in zip(GAIN_KEYS, targets)},
        }
        result = self.client.publish(
            "feedback/label", json.dumps(payload, allow_nan=False), qos=1, retain=False,
        )
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.warning("Feedback label publish returned error code %s", result.rc)
            return False
        LOGGER.info("Queued feedback label for %s using target dB gains", song)
        return True

    def publish_status(self, playing=None):
        """Send current metadata from the normal loop, without copying audio arrays."""
        if not self.client.is_connected():
            return None
        payload = self.player.status_snapshot()
        if playing is not None:
            payload["playing"] = bool(playing)
        result = self.client.publish("player/status", json.dumps(payload), qos=0, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.warning("Player status publish returned error code %s", result.rc)
        return result

    def tick(self):
        """Publish once per second, and promptly report song changes or errors from the main loop."""
        now = time.monotonic()
        version = self.player.status_version
        if now >= self.next_status or version != self.last_status_version:
            self.next_status = now + 1.0
            result = self.publish_status()
            if result is not None and result.rc == mqtt.MQTT_ERR_SUCCESS:
                self.last_status_version = version

    def stop(self):
        """Send final stopped status, then disconnect and join Paho outside audio work."""
        try:
            result = self.publish_status(playing=False)
            if result is not None and result.rc == mqtt.MQTT_ERR_SUCCESS:
                # A short wait is safe here: the audio stream has already closed.
                try:
                    result.wait_for_publish(timeout=1.0)
                except RuntimeError as error:
                    LOGGER.warning("Could not send final player status: %s", error)
        finally:
            try:
                self.client.disconnect()
            finally:
                self.client.loop_stop()
