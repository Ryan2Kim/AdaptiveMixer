"""Model checks use labeled synthetic data only, never reported project results."""

from unittest.mock import Mock

import numpy as np
import pytest

from scripts.evaluate_model import evaluate_rows, score_predictions
from server import model
from server.features import FEATURE_NAMES
from server.presets import GAIN_KEYS


@pytest.fixture(scope="module")
def rows():
    """Generate independent songs with a known linear residual rule and small noise."""
    rng = np.random.default_rng(250)
    result = []
    for song in range(24):
        values = [rng.uniform(70, 175), *rng.uniform(0, 1, 5)]
        features = dict(zip(model.FEATURES, values))
        residual = np.array([0.02 * (values[0] - 120), -3 * values[1], 4 * values[4] - 2, 2 * values[5]])
        for context in model.CONTEXTS:
            base = np.array(list(model.preset_gains(context).values()))
            for repeat in range(2):
                gains = base + residual + rng.normal(0, 0.03, 4)
                result.append({
                    "timestamp": "synthetic-test", "song_id": f"song{song:02d}",
                    "context": context, **features, **dict(zip(GAIN_KEYS, gains)), "source": "synthetic",
                })
    return result


@pytest.mark.parametrize("context", model.CONTEXTS)
def test_untrained_and_small_models_use_presets(rows, context):
    """Unfitted and fewer-than-ten-row models must ignore learned adjustments."""
    assert model.GainModel().predict(context, {}) == model.preset_gains(context)
    small = model.GainModel().fit(rows[:9])
    assert small.n_rows == 9
    assert small.predict(context, {}) == model.preset_gains(context)


def test_karaoke_fixed_and_excluded(rows):
    """Karaoke never reaches fitting, vector construction, or learned prediction."""
    fixed = dict(zip(GAIN_KEYS, [3.0, 3.0, -24.0, 3.0]))
    fitted = model.GainModel().fit(rows[:12] + [{"context": "karaoke"}])
    assert fitted.n_rows == 12
    fitted.pipeline.predict = Mock(side_effect=AssertionError("karaoke must bypass ridge"))
    assert fitted.predict("karaoke", None) == fixed
    assert model.preset_gains("karaoke") == fixed
    assert model.presets_only("karaoke") == fixed
    assert model.mean_residual_gains("karaoke", {}) == fixed
    assert model.add_residual("karaoke", None) == fixed


def test_outputs_are_clamped(rows):
    """Large finite predicted residuals must remain within the allowed dB bounds."""
    fitted = model.GainModel().fit(rows[:12])
    fitted.pipeline.predict = Mock(return_value=np.array([[1000, -1000, 50, -50]]))
    assert fitted.predict("casual", rows[0]) == dict(zip(GAIN_KEYS, [12.0, -24.0, 12.0, -24.0]))


def test_vector_order_and_presets_are_stable():
    """Keep the context columns and six feature positions consistent across all calls."""
    assert model.CONTEXTS == ["casual", "workout", "focus"]
    assert model.FEATURES == FEATURE_NAMES
    features = dict(zip(reversed(model.FEATURES), reversed(range(1, 7))))
    for index, context in enumerate(model.CONTEXTS):
        vector = model.make_vector(context, features)
        np.testing.assert_array_equal(vector[:3], np.eye(3)[index])
        np.testing.assert_array_equal(vector[3:], np.arange(1, 7))
        assert len(vector) == 9
        assert model.presets_only(context, features) == model.preset_gains(context)
    changed = model.preset_gains("casual")
    changed["bass_db"] = 99
    assert model.preset_gains("casual")["bass_db"] == 0


def test_pipeline_residuals_and_round_trip(rows, tmp_path):
    """Fit the requested pipeline and preserve predictions and metadata through joblib."""
    fitted = model.GainModel().fit(rows)
    assert fitted.pipeline.named_steps["ridge"].alpha == 10
    assert list(fitted.pipeline.named_steps) == ["scaler", "ridge"]
    assert fitted.n_rows == len(rows)
    assert fitted.training_sources == ["synthetic"]
    destination = tmp_path / "model.joblib"
    fitted.save(destination)
    loaded = model.GainModel.load(destination)
    assert loaded.n_rows == fitted.n_rows
    assert loaded.training_sources == fitted.training_sources
    assert loaded.predict("focus", rows[0]) == pytest.approx(fitted.predict("focus", rows[0]))
    loaded.fit([])
    assert loaded.n_rows == 0 and loaded.pipeline is None


def test_context_mean_baseline_uses_training_residuals():
    """Estimate per-context adjustments, with preset fallback for absent contexts."""
    chosen = dict(zip(GAIN_KEYS, [2.0, 2.0, 2.0, 2.0]))
    rows = [{"context": "casual", **chosen}, {"context": "karaoke"}]
    means = model.context_mean_residuals(rows)
    np.testing.assert_allclose(means["casual"], 2)
    assert model.mean_residual_gains("casual", means) == chosen
    assert model.mean_residual_gains("workout", means) == model.preset_gains("workout")
    np.testing.assert_array_equal(model.chosen_gains(chosen), [2, 2, 2, 2])
    assert model.learned_rows(rows) == rows[:1]


def test_ridge_beats_presets_on_linear_hidden_rule(rows):
    """Held-out synthetic-song error must improve when the residual follows a linear rule."""
    result = evaluate_rows(rows)
    assert result["scores"]["ridge"]["overall"] < result["scores"]["presets"]["overall"]
    assert len(result["folds"]) == 24


def test_no_song_or_scaler_leakage(rows, monkeypatch):
    """Inspect actual fit rows and scaler statistics for every held-out-song fold."""
    calls = []
    original_fit = model.GainModel.fit

    def tracked_fit(self, training_rows):
        """Capture each fold's real inputs and verify the scaler fitted only those rows."""
        fitted = original_fit(self, training_rows)
        vectors = [model.make_vector(row["context"], row) for row in training_rows]
        np.testing.assert_allclose(self.pipeline.named_steps["scaler"].mean_, np.mean(vectors, axis=0))
        calls.append({row["song_id"] for row in training_rows})
        return fitted

    monkeypatch.setattr(model.GainModel, "fit", tracked_fit)
    result = evaluate_rows(rows + [{"context": "karaoke"}])
    for fold, actual_training_songs in zip(result["folds"], calls):
        assert fold["test_song"] not in actual_training_songs
        assert set(fold["train_songs"]) == actual_training_songs
        assert set(fold["train_indices"]).isdisjoint(fold["test_indices"])
        assert all(result["rows"][index]["song_id"] == fold["test_song"] for index in fold["test_indices"])
    assert len(result["rows"]) == len(rows)


def test_ten_row_fallback_applies_within_each_fold(rows):
    """Nine-row training folds must use presets even if the full dataset has ten rows."""
    selected = [dict(row, song_id=f"unique{index}") for index, row in enumerate(rows[:10])]
    result = evaluate_rows(selected)
    assert all(fold["n_train"] == 9 for fold in result["folds"])
    np.testing.assert_allclose(result["predictions"]["ridge"], result["predictions"]["presets"])


def test_mae_report():
    """Compute overall, per-context, and per-output errors with explicit missing contexts."""
    scores = score_predictions(np.zeros((2, 4)), [[1, 2, 3, 4], [0, 0, 0, 0]], ["casual", "workout"])
    assert scores["overall"] == 1.25
    assert scores["per_context"] == {"casual": 2.5, "workout": 0.0, "focus": None}
    assert list(scores["per_output"].values()) == [0.5, 1.0, 1.5, 2.0]


@pytest.mark.parametrize("value", [True, None, "bad", np.nan, np.inf, -np.inf])
def test_bad_numeric_values(value):
    """Bad CSV/feature numbers must fail rather than producing invalid model values."""
    with pytest.raises(ValueError):
        model.finite_number(value, "test")


def test_numeric_strings_and_invalid_contracts(rows):
    """Accept CSV numbers while rejecting missing features, unknown contexts, and bad labels."""
    assert model.finite_number("2.5", "test") == 2.5
    for context in ["unknown", "karaoke"]:
        with pytest.raises(ValueError):
            model.make_vector(context, rows[0])
    with pytest.raises(ValueError):
        model.make_vector("casual", {})
    with pytest.raises(ValueError):
        model.preset_gains("unknown")
    with pytest.raises(ValueError):
        model.learned_rows([{"context": "unknown"}])
    with pytest.raises(ValueError):
        model.chosen_gains({})
    with pytest.raises(ValueError):
        model.add_residual("casual", [np.nan] * 4)
    with pytest.raises(ValueError):
        evaluate_rows([dict(rows[0], song_id="only_song")])
