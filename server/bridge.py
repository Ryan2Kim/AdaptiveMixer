"""Bridge context/song state to gains and save explicitly approved feedback rows."""

import argparse
import csv
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import sys

import paho.mqtt.client as mqtt

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.feedback import build_label_row, choose_gains, features_for_song, song_from_status
from server.model import CONTEXTS, GainModel, MODEL_PATH, preset_gains
from server.presets import validate_gains
from server.training import CSV_COLUMNS, DATA_DIR, TRAINING_PATH

LOGGER = logging.getLogger(__name__)
FEATURES_PATH = DATA_DIR / "song_features.json"
TOPICS = ("context/mode", "player/status", "feedback/label", "model/retrain")


def publish_message(client, topic, payload):
    """Queue control JSON/text and log failures without waiting for delivery."""
    if not isinstance(payload, str):
        payload = json.dumps(payload, allow_nan=False)
    result = client.publish(topic, payload, qos=1, retain=False)
    if result.rc != mqtt.MQTT_ERR_SUCCESS:
        LOGGER.error("Publish request for %s returned error code %s", topic, result.rc)
    else:
        LOGGER.info("Queued %s", topic)


def append_label_row(row, path=TRAINING_PATH):
    """Append a validated row, creating one header and preserving existing CSV layout."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    has_rows = path.exists() and path.stat().st_size > 0
    needs_newline = False
    if has_rows:
        with path.open(newline="", encoding="utf-8-sig") as file:
            if tuple(next(csv.reader(file), [])) != CSV_COLUMNS:
                raise ValueError("existing mixes.csv header does not match the training contract")
        # A hand-edited CSV may be missing its final newline; do not join two rows.
        with path.open("rb") as file:
            file.seek(-1, 2)
            needs_newline = file.read(1) not in (b"\n", b"\r")
    with path.open("a", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=CSV_COLUMNS)
        if not has_rows:
            writer.writeheader()
        elif needs_newline:
            file.write("\n")
        writer.writerow(row)


class BridgeState:
    """Keep the last received context/song and the currently loaded numerical files."""

    def __init__(self, features_path=FEATURES_PATH, model_path=MODEL_PATH, training_path=TRAINING_PATH):
        """Start without a confirmed context/song or a fitted model; do no disk I/O yet."""
        self.context = None
        self.song = None
        self.playing = None
        self.feature_cache = {}
        self.model = GainModel()
        self.features_path = Path(features_path)
        self.model_path = Path(model_path)
        self.training_path = Path(training_path)

    def reload_files(self):
        """Reload saved files, logging errors and using safe preset fallbacks if unavailable."""
        self.feature_cache = {}
        try:
            with self.features_path.open(encoding="utf-8") as file:
                cache = json.load(file)
            if not isinstance(cache, dict):
                raise ValueError("feature cache must be an object keyed by song")
            for song in cache:
                try:
                    self.feature_cache[song] = features_for_song(song, cache)
                except ValueError as error:
                    LOGGER.warning("Skipped feature record: %s", error)
        except (OSError, ValueError) as error:
            LOGGER.warning("Cannot load saved features; songs use presets: %s", error)
        self.model = GainModel()
        try:
            loaded = GainModel.load(self.model_path)
            if not isinstance(loaded.n_rows, int) or loaded.n_rows < 0:
                raise ValueError("saved model has an invalid row count")
            self.model = loaded
        except Exception as error:
            # Corrupt/incompatible joblib files have several exception types.
            LOGGER.warning("Cannot load saved model; using presets: %s", error)
        if "synthetic" in getattr(self.model, "training_sources", []):
            LOGGER.warning("Loaded model contains SYNTHETIC training rows; demo only, not real results")
        LOGGER.info("Loaded %d song feature records; model rows=%d", len(self.feature_cache), self.model.n_rows)

    def model_status(self):
        """Report whether learned predictions are enabled, including the ten-row rule."""
        return {
            "trained": bool(self.model.pipeline is not None and self.model.n_rows >= 10),
            "n_rows": int(self.model.n_rows),
        }

    def publish_gains(self, client):
        """Choose the current song's gains, preserving casual playback before context arrives."""
        context = self.context or "casual"
        if self.song is not None and context != "karaoke" and self.song not in self.feature_cache:
            LOGGER.warning("Saved features are missing for song %r; using %s preset", self.song, context)
        try:
            gains = validate_gains(choose_gains(context, self.song, self.feature_cache, self.model))
            if gains is None:
                raise ValueError("model returned invalid gains")
        except (ValueError, RuntimeError) as error:
            LOGGER.warning("Prediction failed; using %s preset: %s", context, error)
            gains = preset_gains(context)
        publish_message(client, "mix/gains", gains)
        if self.context is not None:
            publish_message(client, "device/cmd", f"mode:{self.context}")


def on_connect(client, state, connect_flags, reason_code, properties):
    """Log connections and restore all subscriptions after every reconnect."""
    if reason_code.is_failure:
        LOGGER.error("Broker rejected the connection: %s", reason_code)
        return
    LOGGER.info("Connected to MQTT broker: %s", reason_code)
    for topic in TOPICS:
        result, message_id = client.subscribe(topic, qos=1)
        if result != mqtt.MQTT_ERR_SUCCESS:
            LOGGER.error("Subscription request failed for %s: %s", topic, result)
        else:
            LOGGER.info("Requested %s subscription (QoS 1, id %s)", topic, message_id)
    if state is not None and (state.context is not None or state.song is not None):
        state.publish_gains(client)


def on_connect_fail(client, state):
    """Report failed connection attempts; Paho's network loop schedules retries."""
    LOGGER.warning("MQTT connection attempt failed; automatic retry is enabled")


def on_disconnect(client, state, disconnect_flags, reason_code, properties):
    """Log normal shutdowns and unexpected disconnections with callback API v2."""
    if reason_code.is_failure:
        LOGGER.warning("MQTT disconnected: %s; automatic reconnect is enabled", reason_code)
    else:
        LOGGER.info("MQTT disconnected: %s", reason_code)


def on_message(client, state, message):
    """Handle selection, heartbeat, label, and reload messages in the bridge process."""
    if state is None:
        LOGGER.error("Ignored message: bridge state was not configured")
        return
    try:
        if message.topic == "model/retrain":
            # This request reloads already-saved files; it does not fit a new model.
            state.reload_files()
            publish_message(client, "model/status", state.model_status())
            if state.context is not None or state.song is not None:
                state.publish_gains(client)
            return
        if message.topic not in TOPICS:
            raise ValueError("unexpected topic")
        text = message.payload.decode("utf-8")
        if message.topic == "context/mode":
            context = text.strip()
            if context not in (*CONTEXTS, "karaoke"):
                raise ValueError(f"unknown or malformed mode: {context[:80]!r}")
            if context != state.context:
                state.context = context
                state.publish_gains(client)
        elif message.topic == "player/status":
            payload = json.loads(text)
            song = song_from_status(payload)
            playing = payload.get("playing")
            if "playing" in payload and not isinstance(playing, bool):
                raise ValueError("player/status playing must be a boolean")
            # A normally restarted player needs gains even if it reopens the same folder.
            restarted = playing is True and state.playing is not True
            if "playing" in payload:
                state.playing = playing
            if song != state.song or restarted:
                state.song = song
                # Remember idle/song updates, but only select gains for a song with a context.
                if song is not None and state.context is not None:
                    state.publish_gains(client)
        elif message.topic == "feedback/label":
            if getattr(message, "retain", False):
                raise ValueError("retained labels are rejected to avoid replaying old approvals")
            row = build_label_row(
                state.context, json.loads(text), state.feature_cache,
                timestamp=datetime.now(timezone.utc).isoformat(),
            )
            append_label_row(row, state.training_path)
            LOGGER.info("Saved real feedback: song=%s context=%s", row["song_id"], row["context"])
    except (UnicodeDecodeError, ValueError, OSError, RecursionError) as error:
        LOGGER.warning("Ignored %s message: %s", message.topic, error)


def create_client(state):
    """Give Paho the shared bridge state and enable v2 callbacks/reconnect delays."""
    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        reconnect_on_failure=True, userdata=state,
    )
    client.on_connect = on_connect
    client.on_connect_fail = on_connect_fail
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    client.enable_logger(LOGGER)
    return client


def main(argv=None):
    """Load offline files first, then service MQTT until the user presses Ctrl+C."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker", default="localhost", help="broker host (default: localhost)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = BridgeState()
    state.reload_files()
    client = create_client(state)
    try:
        LOGGER.info("Connecting to %s:1883", args.broker)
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
