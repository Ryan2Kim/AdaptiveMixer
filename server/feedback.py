"""Pure gain selection and real-feedback row validation; no file or MQTT operations."""

import math

from server.model import CONTEXTS, FEATURES, make_vector, preset_gains
from server.presets import GAIN_KEYS


def song_name(value, allow_empty=False):
    """Accept a folder name rather than a path; an empty status song means no song."""
    if not isinstance(value, str):
        raise ValueError("song must be a folder-name string")
    value = value.strip()
    if allow_empty and not value:
        return None
    if not value or value in (".", "..") or any(char in value for char in ("/", "\\", "\x00")):
        raise ValueError("song must be a nonempty folder name, not a path")
    return value


def song_from_status(payload):
    """Read only the song field needed for selection, without resetting gains for heartbeats."""
    if not isinstance(payload, dict) or "song" not in payload:
        raise ValueError("player/status must be an object with a song field")
    if payload["song"] is None:
        return None  # The idle/ejected player now uses the contract's JSON null.
    return song_name(payload["song"], allow_empty=True)


def features_for_song(song, feature_cache):
    """Return six finite saved features, or explain why this song cannot supply them."""
    song = song_name(song)
    if not isinstance(feature_cache, dict) or song not in feature_cache:
        raise ValueError(f"saved features are missing for song {song!r}")
    try:
        values = make_vector("casual", feature_cache[song])[3:]
    except ValueError as error:
        raise ValueError(f"invalid saved features for song {song!r}: {error}") from error
    return {key: float(value) for key, value in zip(FEATURES, values)}


def choose_gains(context, song, feature_cache, model):
    """Use fixed karaoke, learned song gains when possible, and otherwise the preset."""
    base = preset_gains(context)
    if context == "karaoke" or model is None:
        return base
    try:
        features = features_for_song(song, feature_cache)
    except ValueError:
        return base
    return model.predict(context, features)


def build_label_row(context, payload, feature_cache, timestamp):
    """Validate a complete approval message and build one real row without changing inputs."""
    if context == "karaoke":
        raise ValueError("karaoke is fixed and must never be labeled or learned")
    if context not in CONTEXTS:
        raise ValueError("no valid learned context has been received yet")
    if not isinstance(payload, dict) or "song" not in payload or "gains" not in payload:
        raise ValueError("feedback/label must contain song and gains")
    song = song_name(payload["song"])
    features = features_for_song(song, feature_cache)
    gains = payload["gains"]
    if not isinstance(gains, dict):
        raise ValueError("gains must be an object with all four dB fields")
    validated = {}
    for key in GAIN_KEYS:
        if key not in gains:
            raise ValueError(f"missing gain field: {key}")
        value = gains[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{key} must be a number, not a string or boolean")
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{key} must be finite")
        if not -24 <= value <= 12:
            raise ValueError(f"{key} is outside [-24, 12] dB")
        validated[key] = float(value)
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("a timestamp is required")
    return {
        "timestamp": timestamp, "song_id": song, "context": context,
        **features, **validated, "source": "real",
    }
