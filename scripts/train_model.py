"""Train residual gains from labeled CSV rows; defaults to real feedback only."""

import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.model import GainModel, MODEL_PATH
from server.training import TRAINING_PATH, load_rows, print_counts, warn_synthetic


def main(argv=None):
    """Filter rows, print counts, fit alpha=10, and save without confusing synthetic models."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, default=TRAINING_PATH)
    parser.add_argument("--allow-synthetic", action="store_true", help="development only")
    parser.add_argument("--output", type=Path, help="optional joblib destination")
    args = parser.parse_args(argv)
    try:
        rows, skipped = load_rows(args.csv, args.allow_synthetic)
        warn_synthetic(rows)
        print_counts(rows, skipped)
        if not rows:
            raise ValueError("no eligible rows; collect real feedback or explicitly allow synthetic demo data")
        model = GainModel().fit(rows)
        synthetic = any(row["source"] == "synthetic" for row in rows)
        output = args.output or (MODEL_PATH.with_name("model_synthetic.joblib") if synthetic else MODEL_PATH)
        model.save(output)
        print(f"Saved {output}; n_rows={model.n_rows}; alpha=10")
        if model.n_rows < 10:
            print("Fewer than 10 rows: predictions will use presets until more rows are fitted.")
        return 0
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
