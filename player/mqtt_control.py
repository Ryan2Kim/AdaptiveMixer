"""MQTT gain input and status output, kept outside the audio callback."""

import json
import logging
import time

import paho.mqtt.client as mqtt

from server.presets import GAIN_KEYS

LOGGER = logging.getLogger(__name__)


class PlayerMQTT:
    """Run Paho in its own thread while the main thread schedules status messages."""

    def __init__(self, player, song):
        """Keep the player state and configure a reconnecting Paho API v2 client."""
        self.player = player
        self.song = song
        self.next_status = 0.0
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
        result, message_id = client.subscribe("mix/gains", qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.error("Player gain subscription request failed: %s", result)
        else:
            LOGGER.info("Requested mix/gains subscription (id %s)", message_id)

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
        if message.topic != "mix/gains":
            LOGGER.warning("Ignored unexpected player MQTT topic: %r", message.topic)
            return
        try:
            payload = json.loads(message.payload.decode("utf-8"))
            self.player.gains.replace_gains(payload)
        except (UnicodeDecodeError, ValueError, RecursionError) as error:
            LOGGER.warning("Ignored malformed mix/gains message: %s", error)
            return
        LOGGER.info("Applied MQTT target gains")

    def publish_label(self):
        """Queue a main-thread approval event using one complete snapshot of target dB gains."""
        if not self.client.is_connected():
            LOGGER.warning("Cannot send label while MQTT is disconnected")
            return False
        targets = self.player.gains.snapshot()
        payload = {
            "song": self.song,
            "gains": {key: float(value) for key, value in zip(GAIN_KEYS, targets)},
        }
        result = self.client.publish(
            "feedback/label", json.dumps(payload, allow_nan=False), qos=1, retain=False,
        )
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.warning("Feedback label publish returned error code %s", result.rc)
            return False
        LOGGER.info("Queued feedback label for %s using target dB gains", self.song)
        return True

    def publish_status(self, playing):
        """Queue a current status snapshot; skip offline telemetry instead of saving it."""
        if not self.client.is_connected():
            return None
        payload = {
            "song": self.song,
            "playing": bool(playing),
            "underruns": self.player.underruns,
        }
        # QoS 0 telemetry is refreshed every second and is not retained.
        result = self.client.publish("player/status", json.dumps(payload), qos=0, retain=False)
        if result.rc != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.warning("Player status publish returned error code %s", result.rc)
        return result

    def tick(self):
        """From the main thread, send status at most once per second while typing."""
        now = time.monotonic()
        if now >= self.next_status:
            self.next_status = now + 1.0
            self.publish_status(playing=not self.player.finished.is_set())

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
