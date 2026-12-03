"""Compute and cache features: python scripts/compute_features.py [--song song01] [--force]."""

import argparse
import json
import math
from pathlib import Path
import sys
import tempfile

import numpy as np
import soundfile as sf

# Let the requested direct script command find the server package at the root.
if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.features import FEATURE_NAMES, compute_features

ROOT = Path(__file__).resolve().parents[1]
STEMS_ROOT = ROOT / "stems" / "htdemucs"
FEATURES_FILE = ROOT / "data" / "song_features.json"
STEM_NAMES = ("drums", "bass", "vocals", "other")


def load_mono_stems(folder):
    """Read float32 WAVs, verify timing, and average left/right into mono arrays."""
    stems = []
    sample_rate = None
    for name in STEM_NAMES:
        audio, rate = sf.read(str(folder / f"{name}.wav"), dtype="float32", always_2d=True)
        if audio.shape[1] not in (1, 2):
            raise ValueError(f"{name}.wav: expected mono or stereo audio")
        if stems and rate != sample_rate:
            raise ValueError(f"{name}.wav: sample rate {rate} differs from {sample_rate}")
        if stems and len(audio) != len(stems[0]):
            raise ValueError(f"{name}.wav: frame count differs from drums.wav")
        stems.append(audio.mean(axis=1, dtype=np.float64))
        sample_rate = rate
    return stems, sample_rate


def load_cache():
    """Read an existing song-to-features dictionary; do not overwrite malformed JSON."""
    if not FEATURES_FILE.exists():
        return {}
    with FEATURES_FILE.open(encoding="utf-8") as file:
        cache = json.load(file)
    if not isinstance(cache, dict):
        raise ValueError("song_features.json must contain an object keyed by song name")
    return cache


def valid_cache_entry(entry):
    """Reuse a record only when all six required values are finite numbers."""
    if not isinstance(entry, dict):
        return False
    for name in FEATURE_NAMES:
        value = entry.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False
        try:
            if not math.isfinite(value):
                return False
        except OverflowError:
            return False
    return True


def save_cache(cache):
    """Write a temporary JSON file, then replace the cache only after writing succeeds."""
    FEATURES_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=FEATURES_FILE.parent,
            prefix="song_features_", suffix=".tmp", delete=False,
        ) as file:
            temporary_path = Path(file.name)
            json.dump(cache, file, indent=2, sort_keys=True, allow_nan=False)
            file.write("\n")
        temporary_path.replace(FEATURES_FILE)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def print_row(song, features):
    """Show one song's six values in the same order as the table headings."""
    values = " ".join(f"{features[name]:10.4f}" for name in FEATURE_NAMES)
    print(f"{song:<24} {values}")


def main(argv=None):
    """Process selected folders, keep successful results, and report any failed songs."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--song", help="process just this folder name under stems/htdemucs")
    parser.add_argument("--force", action="store_true", help="recompute even if already cached")
    args = parser.parse_args(argv)
    if args.song and (Path(args.song).name != args.song or args.song in (".", "..")):
        parser.error("--song must be a song folder name, not a path")
    try:
        cache = load_cache()
        if args.song:
            folders = [STEMS_ROOT / args.song]
            if not folders[0].is_dir():
                raise ValueError(f"song folder not found: {args.song}")
        else:
            folders = sorted(folder for folder in STEMS_ROOT.iterdir() if folder.is_dir())
        if not folders:
            raise ValueError(f"no song folders found in {STEMS_ROOT}")
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1

    headings = ("tempo", "bass_low", "drums", "bass", "vocal", "brightness")
    print(f"{'song':<24} " + " ".join(f"{name:>10}" for name in headings))
    failed = False
    changed = False
    for folder in folders:
        try:
            features = cache.get(folder.name)
            if args.force or not valid_cache_entry(features):
                stems, sample_rate = load_mono_stems(folder)
                features = compute_features(stems, sample_rate)
                cache[folder.name] = features
                changed = True
            print_row(folder.name, features)
        except (OSError, RuntimeError, ValueError) as error:
            print(f"ERROR {folder.name}: {error}", file=sys.stderr)
            failed = True
    if changed:
        try:
            save_cache(cache)
        except (OSError, ValueError) as error:
            print(f"ERROR saving features: {error}", file=sys.stderr)
            return 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
