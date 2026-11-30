"""Starting dB presets and gain validation, independent of MQTT and audio hardware."""

import math


# Keep this table consistent with the starting presets recorded in AGENTS.md.
GAIN_KEYS = ("drums_db", "bass_db", "vocals_db", "other_db")
PRESET_GAINS = {
    "casual": {"drums_db": 0, "bass_db": 0, "vocals_db": 0, "other_db": 0},
    "workout": {"drums_db": 3, "bass_db": 6, "vocals_db": 0, "other_db": -2},
    "focus": {"drums_db": -2, "bass_db": -2, "vocals_db": -6, "other_db": 0},
}


def gains_for_mode(mode):
    """Return a separate preset dict, or None if the mode is not recognized."""
    if not isinstance(mode, str):
        return None
    gains = PRESET_GAINS.get(mode)
    return gains.copy() if gains is not None else None


def validate_gains(payload_dict):
    """Return four clamped numeric gains, or None when any required value is invalid.

    Extra keys are ignored and the caller's dict is never changed. JSON numbers
    are accepted, but booleans, numeric strings, NaN, and infinity are rejected.
    """
    if not isinstance(payload_dict, dict):
        return None
    validated = {}
    for key in GAIN_KEYS:
        if key not in payload_dict:
            return None
        value = payload_dict[key]
        # bool is a subclass of int in Python, so reject it explicitly.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        if isinstance(value, float) and not math.isfinite(value):
            return None
        validated[key] = float(max(-24, min(12, value)))
    return validated
