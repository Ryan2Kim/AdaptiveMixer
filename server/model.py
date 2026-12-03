"""Residual gain prediction and baselines; no MQTT or audio processing."""

from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from server.presets import GAIN_KEYS, gains_for_mode

FEATURES = (
    "tempo_bpm", "bass_low_share", "drums_share", "bass_share", "vocal_share", "brightness",
)
CONTEXTS = ["casual", "workout", "focus"]
MODEL_PATH = Path(__file__).resolve().parents[1] / "data" / "model.joblib"


def finite_number(value, name):
    """Read a numeric CSV value or number and reject booleans, NaN, and infinity."""
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{name} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not np.isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def preset_gains(context):
    """Copy a normal preset or return karaoke's fixed, never-learned rule."""
    if context == "karaoke":
        return dict(zip(GAIN_KEYS, (3.0, 3.0, -24.0, 3.0)))
    gains = gains_for_mode(context)
    if gains is None:
        raise ValueError(f"unknown context: {context!r}")
    return {key: float(gains[key]) for key in GAIN_KEYS}


def make_vector(context, features):
    """Return casual/workout/focus one-hot values followed by the six song features."""
    if context not in CONTEXTS:
        raise ValueError("learned vectors require casual, workout, or focus")
    if not isinstance(features, dict) or any(key not in features for key in FEATURES):
        raise ValueError("all six song features are required")
    values = [float(context == name) for name in CONTEXTS]
    values += [finite_number(features[key], key) for key in FEATURES]
    return np.array(values, dtype=np.float64)


def chosen_gains(row):
    """Read the four chosen dB labels in drums, bass, vocals, other order."""
    if any(key not in row for key in GAIN_KEYS):
        raise ValueError("all four chosen gain fields are required")
    return np.array([finite_number(row[key], key) for key in GAIN_KEYS])


def learned_rows(rows):
    """Exclude karaoke before inspecting its labels; reject unknown learned contexts."""
    selected = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("each training row must be a dictionary")
        context = row.get("context")
        if context == "karaoke":
            continue
        if context not in CONTEXTS:
            raise ValueError(f"unknown context: {context!r}")
        selected.append(row)
    return selected


def add_residual(context, residual):
    """Add four adjustments to a preset and clamp the final gains to [-24, 12] dB."""
    base = preset_gains(context)
    if context == "karaoke":
        return base
    residual = np.asarray(residual, dtype=np.float64)
    if residual.shape != (4,) or not np.all(np.isfinite(residual)):
        raise ValueError("residual must contain four finite numbers")
    values = np.clip(np.array(list(base.values())) + residual, -24.0, 12.0)
    return {key: float(value) for key, value in zip(GAIN_KEYS, values)}


def presets_only(context, features=None):
    """Baseline one ignores song features and returns the starting preset."""
    return preset_gains(context)


def context_mean_residuals(rows):
    """Learn an average adjustment per context using only the supplied training rows."""
    residuals = {context: [] for context in CONTEXTS}
    for row in learned_rows(rows):
        context = row["context"]
        base = np.array(list(preset_gains(context).values()))
        residuals[context].append(chosen_gains(row) - base)
    return {
        context: np.mean(values, axis=0) if values else np.zeros(4)
        for context, values in residuals.items()
    }


def mean_residual_gains(context, means):
    """Baseline two adds its context's mean residual, falling back to a zero adjustment."""
    if context == "karaoke":
        return preset_gains(context)
    return add_residual(context, means.get(context, np.zeros(4)))


class GainModel:
    """Learn a small adjustment to presets rather than predicting gains from scratch."""

    def __init__(self, alpha=10):
        """Start unfitted; alpha=10 is fixed for the primary model and evaluation."""
        self.alpha = finite_number(alpha, "alpha")
        if self.alpha < 0:
            raise ValueError("alpha must not be negative")
        self.pipeline = None
        self.n_rows = 0
        self.training_sources = []

    def fit(self, rows):
        """Fit a fresh scaler/ridge pipeline on chosen-minus-preset labels, excluding karaoke."""
        rows = learned_rows(rows)
        vectors = [make_vector(row["context"], row) for row in rows]
        residuals = [
            chosen_gains(row) - np.array(list(preset_gains(row["context"]).values()))
            for row in rows
        ]
        self.pipeline = None
        self.n_rows = len(rows)
        self.training_sources = sorted({row.get("source", "unspecified") for row in rows})
        if rows:
            self.pipeline = Pipeline([
                ("scaler", StandardScaler()),
                ("ridge", Ridge(alpha=self.alpha)),
            ])
            self.pipeline.fit(np.array(vectors), np.array(residuals))
        return self

    def predict(self, context, features):
        """Return fixed karaoke, a safe preset fallback, or preset plus learned residual."""
        base = preset_gains(context)
        if context == "karaoke" or self.pipeline is None or self.n_rows < 10:
            return base
        vector = make_vector(context, features)
        residual = self.pipeline.predict(vector.reshape(1, -1))[0]
        return add_residual(context, residual)

    def save(self, path=MODEL_PATH):
        """Save this local model and its row/source metadata with joblib."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, path)

    @classmethod
    def load(cls, path=MODEL_PATH):
        """Load a locally created model and check its saved object type."""
        model = joblib.load(Path(path))
        if not isinstance(model, cls):
            raise ValueError("saved object is not a GainModel")
        return model
