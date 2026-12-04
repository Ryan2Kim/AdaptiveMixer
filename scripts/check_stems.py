"""Check Demucs stem metadata. Run with: python scripts/check_stems.py."""

from pathlib import Path

import soundfile as sf


# Resolve paths from this script so the command works from any working directory.
STEMS_ROOT = Path(__file__).resolve().parents[1] / "stems" / "htdemucs"
STEM_NAMES = ("drums.wav", "bass.wav", "vocals.wav", "other.wav")


def inspect_song(song_folder: Path):
    """Return metadata and problems without printing or loading audio samples."""
    problems = []
    metadata = {}

    # Read only headers and metadata; never load the audio samples into memory.
    for name in STEM_NAMES:
        stem_path = song_folder / name
        if not stem_path.is_file():
            problems.append(f"missing {name}")
            continue
        try:
            metadata[name] = sf.info(str(stem_path))
        except (OSError, RuntimeError, ValueError) as error:
            # Keep even a multiline library error on the song's single output line.
            message = " ".join(str(error).split())
            problems.append(f"cannot read {name}: {message}")

    # Compare every readable stem, reporting the actual values if they differ.
    if len({info.samplerate for info in metadata.values()}) > 1:
        values = ", ".join(
            f"{name}={info.samplerate} Hz" for name, info in metadata.items()
        )
        problems.append(f"sample rate mismatch ({values})")
    if len({info.frames for info in metadata.values()}) > 1:
        values = ", ".join(
            f"{name}={info.frames}" for name, info in metadata.items()
        )
        problems.append(f"frame count mismatch ({values})")

    return metadata, problems


def check_song(song_folder: Path) -> bool:
    """Print one summary line and return True only when all four stems match."""
    metadata, problems = inspect_song(song_folder)

    # For a problem song, the summary uses the first readable stem as a reference.
    if metadata:
        first = next(iter(metadata.values()))
        sample_rate = f"{first.samplerate} Hz"
        duration = f"{first.frames / first.samplerate:.3f} s"
    else:
        sample_rate = "N/A"
        duration = "N/A"
    status = "; ".join(problems) if problems else "OK"
    print(f"{song_folder.name} | {sample_rate} | {duration} | {status}")
    return not problems


def main() -> int:
    """Check each song folder and return an exit code for the whole collection."""
    # Treat a missing, unreadable, or empty input directory as an error.
    try:
        songs = sorted(folder for folder in STEMS_ROOT.iterdir() if folder.is_dir())
    except OSError as error:
        message = " ".join(str(error).split())
        print(f"ERROR: cannot list {STEMS_ROOT}: {message}")
        return 1
    if not songs:
        print(f"ERROR: no song folders found in {STEMS_ROOT}")
        return 1

    # Keep checking after a failure so every song gets its own result line.
    failed = False
    for song_folder in songs:
        if not check_song(song_folder):
            failed = True
    return 1 if failed else 0


# Pass the result to the shell, where 0 means success and 1 means a problem.
if __name__ == "__main__":
    raise SystemExit(main())
