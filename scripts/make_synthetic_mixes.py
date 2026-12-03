"""Generate explicitly synthetic demo feedback; never write the real mixes.csv."""

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

import numpy as np

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.model import CONTEXTS, FEATURES, add_residual, finite_number, make_vector
from server.training import CSV_COLUMNS, DATA_DIR, TRAINING_PATH

FEATURES_PATH = DATA_DIR / "song_features.json"
SYNTHETIC_PATH = DATA_DIR / "mixes_synthetic.csv"


def hidden_residual(features):
    """Define the known demo rule: slower songs lift vocals and low bass reduces bass gain."""
    vector = make_vector("casual", features)[3:]
    tempo, bass_low, drums, bass, vocals, bright = vector
    return np.array([2 * (drums - 0.25), -4 * bass_low, (120 - tempo) / 20, 3 * bright])


def make_rows(song_features, repeats=5, seed=250, noise_db=0.5, timestamp=""):
    """Make repeatable synthetic labels for the existing songs and three learned contexts."""
    if not isinstance(repeats, int) or repeats < 1:
        raise ValueError("repeats must be a positive integer")
    noise_db = finite_number(noise_db, "noise_db")
    if noise_db < 0:
        raise ValueError("noise_db must not be negative")
    if not isinstance(song_features, dict) or not song_features:
        raise ValueError("song_features.json must contain at least one song object")
    rng = np.random.default_rng(seed)
    rows = []
    for song, features in sorted(song_features.items()):
        if not isinstance(song, str) or not song.strip():
            raise ValueError("song IDs must be nonempty strings")
        feature_values = dict(zip(FEATURES, make_vector("casual", features)[3:]))
        residual = hidden_residual(features)
        for context in CONTEXTS:
            for repeat in range(repeats):
                gains = add_residual(context, residual + rng.normal(0, noise_db, 4))
                rows.append({
                    "timestamp": timestamp, "song_id": song, "context": context,
                    **feature_values, **gains, "source": "synthetic",
                })
    return rows


def main(argv=None):
    """Write a separate labeled demo CSV using the saved numerical song features."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--features", type=Path, default=FEATURES_PATH)
    parser.add_argument("--output", type=Path, default=SYNTHETIC_PATH)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--seed", type=int, default=250)
    parser.add_argument("--noise-db", type=float, default=0.5)
    args = parser.parse_args(argv)
    if args.output.resolve() == TRAINING_PATH.resolve():
        parser.error("synthetic output must not overwrite the real data/mixes.csv")
    try:
        with args.features.open(encoding="utf-8") as file:
            features = json.load(file)
        rows = make_rows(features, args.repeats, args.seed, args.noise_db,
                         timestamp=datetime.now(timezone.utc).isoformat())
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        print("WARNING: SYNTHETIC DATA ONLY - never use for reported project results")
        print(f"Wrote {len(rows)} rows for {len(features)} songs to {args.output}")
        return 0
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
