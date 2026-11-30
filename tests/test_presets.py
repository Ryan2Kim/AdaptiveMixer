"""Check preset values and untrusted gain dictionaries without MQTT."""

import pytest

from server.presets import GAIN_KEYS, gains_for_mode, validate_gains


@pytest.mark.parametrize("mode,values", [
    ("casual", (0, 0, 0, 0)),
    ("workout", (3, 6, 0, -2)),
    ("focus", (-2, -2, -6, 0)),
])
def test_known_modes(mode, values):
    """Each context must use the agreed drums, bass, vocals, and other settings."""
    assert gains_for_mode(mode) == dict(zip(GAIN_KEYS, values))


@pytest.mark.parametrize("mode", ["sleep", "", "WORKOUT", None, [], {}])
def test_unknown_modes(mode):
    """Unknown names and unexpected input types must return None."""
    assert gains_for_mode(mode) is None


def test_preset_results_are_independent():
    """Changing one returned dictionary must not change the saved preset table."""
    gains = gains_for_mode("workout")
    gains["bass_db"] = -24
    assert gains_for_mode("workout")["bass_db"] == 6


def test_clamping_without_changing_input():
    """Clamp both ends of the range while preserving valid gains and the original dict."""
    payload = dict(zip(GAIN_KEYS, [-100, 100, -2.5, 0]))
    validated = validate_gains(payload)
    assert validated == dict(zip(GAIN_KEYS, [-24, 12, -2.5, 0]))
    assert payload["drums_db"] == -100
    assert payload["bass_db"] == 100


@pytest.mark.parametrize("missing", GAIN_KEYS)
def test_missing_keys(missing):
    """All four gains must be present even when the others are valid."""
    payload = gains_for_mode("casual")
    del payload[missing]
    assert validate_gains(payload) is None


@pytest.mark.parametrize("value", ["6", True, None, [], {}, float("nan"), float("inf"), -float("inf"), 1j])
def test_invalid_values(value):
    """Reject strings, booleans, nonnumeric values, and nonfinite numbers."""
    payload = gains_for_mode("casual")
    payload["bass_db"] = value
    assert validate_gains(payload) is None


@pytest.mark.parametrize("payload", [None, [], "not a dict"])
def test_invalid_payload_types(payload):
    """Only a dictionary can be a gain payload."""
    assert validate_gains(payload) is None


def test_extra_keys_are_removed():
    """Return only the four documented gain fields from a larger payload."""
    payload = gains_for_mode("focus")
    payload["unrelated"] = "ignored"
    assert validate_gains(payload) == gains_for_mode("focus")


def test_boundary_values_and_large_integers():
    """Accept boundary values and clamp large integers without overflow."""
    payload = dict(zip(GAIN_KEYS, [-24, 12.0, 10 ** 400, -(10 ** 400)]))
    assert validate_gains(payload) == dict(zip(GAIN_KEYS, [-24, 12, 12, -24]))
