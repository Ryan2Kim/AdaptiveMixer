"""Test WAV loading and JSON cache behavior using only temporary synthetic files."""

import json
from pathlib import Path
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

from scripts import compute_features as script
from server.features import FEATURE_NAMES


@pytest.fixture
def paths(tmp_path, monkeypatch):
    """Redirect every file operation into a temporary directory outside the repository."""
    stems = tmp_path / "stems"
    output = tmp_path / "data" / "song_features.json"
    stems.mkdir()
    monkeypatch.setattr(script, "STEMS_ROOT", stems)
    monkeypatch.setattr(script, "FEATURES_FILE", output)
    return stems, output


@pytest.fixture
def make_song(paths):
    """Write four tiny stereo WAV fixtures with different left/right samples."""
    def write_song(name):
        """Create one synthetic song folder in the temporary stem directory."""
        folder = paths[0] / name
        folder.mkdir()
        for index, stem in enumerate(script.STEM_NAMES, start=1):
            audio = np.tile([0.1 * index, 0.3 * index], (4096, 1)).astype(np.float32)
            sf.write(folder / f"{stem}.wav", audio, 44100, subtype="FLOAT")
        return folder
    return write_song


def test_load_converts_stereo_to_mono(make_song):
    """Read stems in the fixed order and average their two channels."""
    stems, sample_rate = script.load_mono_stems(make_song("song01"))
    assert sample_rate == 44100
    assert len(stems) == 4
    for index, stem in enumerate(stems, start=1):
        assert stem.ndim == 1
        np.testing.assert_allclose(stem, 0.2 * index, atol=1e-7)


@pytest.mark.parametrize("rate,frames,problem", [(48000, 4096, "sample rate"), (44100, 2048, "frame count")])
def test_stem_timing_validation(make_song, rate, frames, problem):
    """Mismatched rates or lengths must fail before feature computation."""
    folder = make_song("song01")
    sf.write(folder / "bass.wav", np.zeros((frames, 2)), rate)
    with pytest.raises(ValueError, match=problem):
        script.load_mono_stems(folder)


def test_create_json_and_table(paths, make_song, capsys):
    """A first run creates a six-number record and the requested table."""
    make_song("song01")
    assert script.main([]) == 0
    cache = json.loads(paths[1].read_text())
    assert set(cache) == {"song01"}
    assert set(cache["song01"]) == set(FEATURE_NAMES)
    assert cache["song01"]["drums_share"] == pytest.approx(1 / 30)
    assert all(isinstance(value, float) for value in cache["song01"].values())
    output = capsys.readouterr().out
    for heading in ("song", "tempo", "bass_low", "drums", "bass", "vocal", "brightness"):
        assert heading in output
    assert "song01" in output
    assert list(paths[1].parent.iterdir()) == [paths[1]]


def test_cached_song_does_not_read_audio(paths, make_song, monkeypatch):
    """Cached valid features must be reused without loading WAV samples again."""
    make_song("song01")
    cached = dict.fromkeys(FEATURE_NAMES, 0.25)
    script.save_cache({"song01": cached})
    reader = Mock(side_effect=AssertionError("cached song should not load WAVs"))
    monkeypatch.setattr(script.sf, "read", reader)
    assert script.main([]) == 0
    reader.assert_not_called()
    assert script.load_cache() == {"song01": cached}


def test_force_recomputes_and_preserves_other_songs(paths, make_song):
    """Force replaces the selected result while keeping unrelated existing records."""
    make_song("song01")
    make_song("song02")
    cached = dict.fromkeys(FEATURE_NAMES, 0.25)
    script.save_cache({"song01": cached, "older_song": cached})
    assert script.main(["--song", "song01", "--force"]) == 0
    cache = script.load_cache()
    assert set(cache) == {"song01", "older_song"}
    assert cache["older_song"] == cached
    assert cache["song01"]["tempo_bpm"] == 0.0
    assert cache["song01"]["drums_share"] == pytest.approx(1 / 30)


def test_incomplete_cache_entry_is_recomputed(paths, make_song):
    """A partial record is not a reason to skip extraction."""
    make_song("song01")
    script.save_cache({"song01": {"tempo_bpm": 120}})
    assert script.main([]) == 0
    assert set(script.load_cache()["song01"]) == set(FEATURE_NAMES)


@pytest.mark.parametrize("text", ["broken JSON", "[]"])
def test_bad_cache_is_preserved(paths, make_song, capsys, text):
    """Do not destroy an unreadable cache by silently treating it as empty."""
    make_song("song01")
    paths[1].parent.mkdir()
    paths[1].write_text(text)
    assert script.main([]) == 1
    assert paths[1].read_text() == text
    assert "ERROR" in capsys.readouterr().err


def test_continue_after_bad_song(paths, make_song, capsys):
    """A missing stem fails that song while allowing valid results to be saved."""
    (paths[0] / "a_bad_song").mkdir()
    make_song("song01")
    assert script.main([]) == 1
    assert set(script.load_cache()) == {"song01"}
    assert "a_bad_song" in capsys.readouterr().err


def test_failed_atomic_replace_preserves_original(paths, monkeypatch):
    """If replacing the cache fails, preserve the old file and remove temporary files."""
    original = {"original": dict.fromkeys(FEATURE_NAMES, 0.0)}
    script.save_cache(original)
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("test failure")))
    with pytest.raises(OSError, match="test failure"):
        script.save_cache({"new": dict.fromkeys(FEATURE_NAMES, 0.0)})
    assert script.load_cache() == original
    assert list(paths[1].parent.iterdir()) == [paths[1]]


@pytest.mark.parametrize("value", [None, [], {}, {name: True for name in FEATURE_NAMES}, {name: float("nan") for name in FEATURE_NAMES}])
def test_invalid_cached_features(value):
    """The pure cache validator must reject missing, boolean, and nonfinite fields."""
    assert not script.valid_cache_entry(value)


def test_valid_cached_features():
    """All six finite numeric feature fields make a reusable cache record."""
    assert script.valid_cache_entry(dict.fromkeys(FEATURE_NAMES, 0.0))


def test_empty_folder_and_missing_song(paths):
    """A missing selection or no song folders must return an error."""
    assert script.main([]) == 1
    assert script.main(["--song", "missing"]) == 1
    assert not paths[1].exists()


def test_song_argument_rejects_parent_path(paths):
    """A song selection must stay a folder name under the stem root."""
    with pytest.raises(SystemExit) as error:
        script.main(["--song", ".."])
    assert error.value.code == 2
