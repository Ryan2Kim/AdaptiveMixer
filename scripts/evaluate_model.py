"""Compare fixed baselines and alpha=10 ridge with leave-one-song-out validation."""

import argparse
from pathlib import Path
import sys

import numpy as np
from sklearn.model_selection import LeaveOneGroupOut

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.model import (
    CONTEXTS, GainModel, chosen_gains, context_mean_residuals,
    learned_rows, make_vector, mean_residual_gains, presets_only,
)
from server.presets import GAIN_KEYS
from server.training import TRAINING_PATH, load_rows, print_counts, warn_synthetic


def score_predictions(truth, predicted, contexts):
    """Summarize absolute dB errors across rows, within contexts, and per output."""
    truth = np.asarray(truth, dtype=np.float64)
    predicted = np.asarray(predicted, dtype=np.float64)
    contexts = np.asarray(contexts)
    if truth.shape != predicted.shape or truth.ndim != 2 or truth.shape[1] != 4 or len(truth) == 0:
        raise ValueError("scores need matching nonempty (rows, 4) arrays")
    if len(contexts) != len(truth) or not np.all(np.isfinite(truth)) or not np.all(np.isfinite(predicted)):
        raise ValueError("scores need finite predictions and one context per row")
    errors = np.abs(truth - predicted)
    return {
        "overall": float(errors.mean()),
        "per_context": {
            context: float(errors[contexts == context].mean()) if np.any(contexts == context) else None
            for context in CONTEXTS
        },
        "per_output": {key: float(errors[:, index].mean()) for index, key in enumerate(GAIN_KEYS)},
    }


def evaluate_rows(rows, alpha=10):
    """Hold out every row of one song; refit all learned quantities on other songs only."""
    rows = learned_rows(rows)
    if not rows or any(not isinstance(row.get("song_id"), str) or not row["song_id"].strip() for row in rows):
        raise ValueError("evaluation needs rows with nonempty song_id values")
    groups = np.array([row["song_id"] for row in rows])
    if len(set(groups)) < 2:
        raise ValueError("leave-one-song-out evaluation needs at least two songs")
    vectors = np.array([make_vector(row["context"], row) for row in rows])
    truth = np.array([chosen_gains(row) for row in rows])
    predictions = {name: np.empty_like(truth) for name in ("presets", "context_mean", "ridge")}
    folds = []
    for train_indices, test_indices in LeaveOneGroupOut().split(vectors, truth, groups):
        train_rows = [rows[index] for index in train_indices]
        # Both the scaler and ridge are created/fitted inside this fold.
        model = GainModel(alpha=alpha).fit(train_rows)
        means = context_mean_residuals(train_rows)
        for index in test_indices:
            row = rows[index]
            results = {
                "presets": presets_only(row["context"], row),
                "context_mean": mean_residual_gains(row["context"], means),
                "ridge": model.predict(row["context"], row),
            }
            for name, gains in results.items():
                predictions[name][index] = [gains[key] for key in GAIN_KEYS]
        folds.append({
            "test_song": str(groups[test_indices[0]]),
            "train_songs": sorted(set(groups[train_indices].tolist())),
            "train_indices": train_indices.tolist(),
            "test_indices": test_indices.tolist(),
            "n_train": model.n_rows,
        })
    contexts = [row["context"] for row in rows]
    return {
        "rows": rows, "truth": truth, "predictions": predictions, "folds": folds,
        "scores": {name: score_predictions(truth, value, contexts) for name, value in predictions.items()},
    }


def print_report(result):
    """Print row-weighted held-out MAE in dB for all three methods."""
    print("Leave-one-song-out MAE (dB; row-weighted)")
    for name, scores in result["scores"].items():
        print(f"{name}: overall={scores['overall']:.4f}")
        contexts = ", ".join(
            f"{key}={value:.4f}" if value is not None else f"{key}=n/a"
            for key, value in scores["per_context"].items()
        )
        outputs = ", ".join(f"{key}={value:.4f}" for key, value in scores["per_output"].items())
        print(f"  per context: {contexts}")
        print(f"  per output:  {outputs}")
    fallback = sum(fold["n_train"] < 10 for fold in result["folds"])
    print(f"Folds: {len(result['folds'])}; ridge preset-fallback folds (<10 training rows): {fallback}")


def main(argv=None):
    """Evaluate real feedback by default and show a clearly non-tuning alpha sweep."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=TRAINING_PATH)
    parser.add_argument("--allow-synthetic", action="store_true", help="development only")
    args = parser.parse_args(argv)
    try:
        rows, skipped = load_rows(args.csv, args.allow_synthetic)
        warn_synthetic(rows)
        print_counts(rows, skipped)
        result = evaluate_rows(rows, alpha=10)
        print_report(result)
        print("Alpha sweep (sensitivity only, not for choosing)")
        print("Primary comparison remains alpha=10; do not select alpha from these held-out results.")
        print("  alpha    ridge MAE (dB)")
        for alpha in (0.1, 1, 10, 100):
            scores = result if alpha == 10 else evaluate_rows(rows, alpha=alpha)
            print(f"  {alpha:5g}    {scores['scores']['ridge']['overall']:.4f}")
        return 0
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
