"""Pure selection and label-row tests; these functions do not read or write files."""

from copy import deepcopy
from unittest.mock import Mock

import pytest

from server.feedback import build_label_row, choose_gains, features_for_song, song_from_status, song_name
from server.model import FEATURES, GainModel, preset_gains
from server.presets import GAIN_KEYS
from server.training import CSV_COLUMNS


@pytest.fixture
def cache():
    """Provide two distinct saved song descriptors without audio."""
    return {
        "song01": dict(zip(FEATURES, [120, 0.8, 0.3, 0.4, 0.2, 0.1])),
        "song02": dict(zip(FEATURES, [160, 0.2, 0.2, 0.1, 0.5, 0.3])),
    }


@pytest.fixture
def payload():
    """Represent one explicit user approval with all four target gains."""
    return {"song": "song01", "gains": dict(zip(GAIN_KEYS, [1, 2, -3, 4]))}


@pytest.mark.parametrize("context", ["casual", "workout", "focus"])
def test_model_selection_uses_requested_song(cache, context):
    """Pass the current song's own six features to the model in the current context."""
    model = Mock(spec=GainModel)
    model.predict.return_value = dict(zip(GAIN_KEYS, [2, 3, -4, 1]))
    assert choose_gains(context, "song02", cache, model) == model.predict.return_value
    model.predict.assert_called_once_with(context, cache["song02"])


@pytest.mark.parametrize("song", [None, "unknown", "../song01"])
def test_missing_song_features_use_preset(cache, song):
    """A missing or unusable feature lookup must not call learned prediction."""
    model = Mock(spec=GainModel)
    assert choose_gains("workout", song, cache, model) == preset_gains("workout")
    model.predict.assert_not_called()


def test_karaoke_and_unfitted_model(cache):
    """Karaoke bypasses the model, while an unfitted model retains its preset fallback."""
    model = Mock(spec=GainModel)
    assert choose_gains("karaoke", "song01", cache, model) == preset_gains("karaoke")
    model.predict.assert_not_called()
    assert choose_gains("focus", "song01", cache, GainModel()) == preset_gains("focus")
    assert choose_gains("casual", "song01", cache, None) == preset_gains("casual")


def test_invalid_saved_features_fall_back_but_cannot_be_labeled(cache, payload):
    """Bad cached features are safe for playback but must never become a training row."""
    cache["song01"]["tempo_bpm"] = float("nan")
    assert choose_gains("focus", "song01", cache, GainModel()) == preset_gains("focus")
    with pytest.raises(ValueError, match="invalid saved features"):
        build_label_row("focus", payload, cache, "timestamp")


def test_builds_exact_real_csv_row_without_mutating_inputs(cache, payload):
    """Combine server context, the message's song features, and its chosen target gains."""
    original_cache, original_payload = deepcopy(cache), deepcopy(payload)
    row = build_label_row("workout", payload, cache, "2026-12-03T00:00:00+00:00")
    assert tuple(row) == CSV_COLUMNS
    assert row["song_id"] == "song01" and row["context"] == "workout"
    assert row["source"] == "real"
    for key in FEATURES:
        assert row[key] == cache["song01"][key]
    for key in GAIN_KEYS:
        assert row[key] == payload["gains"][key]
        assert isinstance(row[key], float)
    assert cache == original_cache and payload == original_payload


def test_label_song_is_authoritative_and_cannot_spoof_context_or_source(cache, payload):
    """Use the explicit label song while keeping context/source under bridge control."""
    payload.update(song="song02", context="karaoke", source="synthetic")
    row = build_label_row("focus", payload, cache, "timestamp")
    assert row["song_id"] == "song02" and row["tempo_bpm"] == 160
    assert row["context"] == "focus" and row["source"] == "real"


@pytest.mark.parametrize("context,reason", [("karaoke", "never"), (None, "no valid"), ("unknown", "no valid")])
def test_unlabelable_contexts(cache, payload, context, reason):
    """Never label a fixed or unconfirmed context as learned feedback."""
    with pytest.raises(ValueError, match=reason):
        build_label_row(context, payload, cache, "timestamp")


@pytest.mark.parametrize("value,reason", [(-25, "outside"), (13, "outside"), (10 ** 400, "outside"),
    (True, "number"), ("6", "number"), (None, "number"), (float("nan"), "finite"), (float("inf"), "finite")])
def test_rejects_bad_gains_instead_of_clamping(cache, payload, value, reason):
    """Training labels must preserve real choices; invalid labels are rejected wholesale."""
    payload["gains"]["bass_db"] = value
    with pytest.raises(ValueError, match=reason):
        build_label_row("casual", payload, cache, "timestamp")


@pytest.mark.parametrize("key", GAIN_KEYS)
def test_requires_all_four_gains(cache, payload, key):
    """A partial gain object must not be filled with invented defaults."""
    del payload["gains"][key]
    with pytest.raises(ValueError, match=key):
        build_label_row("casual", payload, cache, "timestamp")


def test_missing_features_and_invalid_payloads(cache, payload):
    """Missing features, malformed JSON values, and absent timestamps need clear rejection."""
    with pytest.raises(ValueError, match="missing"):
        build_label_row("casual", payload, {}, "timestamp")
    for value in [None, [], {}, {"song": "song01", "gains": []}]:
        with pytest.raises(ValueError):
            build_label_row("casual", value, cache, "timestamp")
    with pytest.raises(ValueError, match="timestamp"):
        build_label_row("casual", payload, cache, "")


def test_gain_boundaries_are_allowed(cache, payload):
    """Exact supported boundary values are valid human choices."""
    payload["gains"] = dict(zip(GAIN_KEYS, [-24, 12, 0, 1]))
    row = build_label_row("focus", payload, cache, "timestamp")
    assert row["drums_db"] == -24 and row["bass_db"] == 12


def test_status_and_feature_helpers(cache):
    """Status may clear a song, while saved-feature lookups always return a new six-field dict."""
    assert song_from_status({"song": " song01 ", "underruns": 10}) == "song01"
    assert song_from_status({"song": ""}) is None
    assert song_from_status({"song": None}) is None
    values = features_for_song("song01", cache)
    values["tempo_bpm"] = 99
    assert cache["song01"]["tempo_bpm"] == 120
    assert song_name("song01") == "song01"
    for status in [None, [], {}, {"song": 12}]:
        with pytest.raises(ValueError):
            song_from_status(status)


@pytest.mark.parametrize("song", ["", "..", "a/b", "a\\b", None])
def test_invalid_song_ids(song):
    """Labels use folder names and cannot smuggle paths or absent song IDs."""
    with pytest.raises(ValueError):
        song_name(song)
