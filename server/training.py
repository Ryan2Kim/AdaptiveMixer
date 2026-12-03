"""Shared CSV filtering and console summaries for offline model scripts."""

from collections import Counter
import csv
from pathlib import Path

import numpy as np

from server.model import CONTEXTS, FEATURES, chosen_gains, make_vector
from server.presets import GAIN_KEYS

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
TRAINING_PATH = DATA_DIR / "mixes.csv"
CSV_COLUMNS = ("timestamp", "song_id", "context") + FEATURES + GAIN_KEYS + ("source",)


def load_rows(path=TRAINING_PATH, allow_synthetic=False):
    """Load valid labeled rows; exclude synthetic by default and always exclude karaoke."""
    selected = []
    skipped = {"synthetic": 0, "karaoke": 0}
    with Path(path).open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        if not set(CSV_COLUMNS).issubset(reader.fieldnames or []):
            raise ValueError("CSV must contain all columns listed in AGENTS.md Training data")
        for line, raw in enumerate(reader, start=2):
            if None in raw or any(raw.get(key) is None for key in CSV_COLUMNS):
                raise ValueError(f"line {line}: wrong number of CSV values")
            source = raw["source"].strip()
            if source not in ("real", "synthetic"):
                raise ValueError(f"line {line}: source must be real or synthetic")
            if source == "synthetic" and not allow_synthetic:
                skipped["synthetic"] += 1
                continue
            context = raw["context"].strip()
            if context == "karaoke":
                skipped["karaoke"] += 1
                continue
            row = dict(raw, context=context, source=source, song_id=raw["song_id"].strip())
            try:
                if not row["song_id"]:
                    raise ValueError("song_id must not be empty")
                vector = make_vector(context, row)
                gains = chosen_gains(row)
                if np.any(gains < -24) or np.any(gains > 12):
                    raise ValueError("chosen gain labels must be within [-24, 12] dB")
            except ValueError as error:
                raise ValueError(f"line {line}: {error}") from error
            row.update(zip(FEATURES, vector[3:]))
            row.update(zip(GAIN_KEYS, gains))
            selected.append(row)
    return selected, skipped


def warn_synthetic(rows):
    """Make synthetic inclusion impossible to mistake for real experimental results."""
    if any(row["source"] == "synthetic" for row in rows):
        print("!" * 76)
        print("WARNING: SYNTHETIC ROWS INCLUDED - DEMO ONLY, NOT REAL RESULTS")
        print("Do not use these numbers as reported project performance.")
        print("!" * 76)


def print_counts(rows, skipped):
    """Print the selected population and its context/song counts before fitting."""
    print(f"Selected rows: {len(rows)}; songs: {len({row['song_id'] for row in rows})}")
    print(f"Excluded synthetic: {skipped['synthetic']}; excluded karaoke: {skipped['karaoke']}")
    contexts = Counter(row["context"] for row in rows)
    print("Rows per context:")
    for context in CONTEXTS:
        print(f"  {context}: {contexts[context]}")
    print("Rows per song:")
    for song, count in sorted(Counter(row["song_id"] for row in rows).items()):
        print(f"  {song}: {count}")
