"""Temporary CSV scenarios simulate provenance tags; none are real project feedback."""

import csv
import json

import numpy as np
import pytest

from scripts import evaluate_model, make_synthetic_mixes, train_model
from server import model, training
from server.presets import GAIN_KEYS


@pytest.fixture
def song_features():
    """Make two different numerical song descriptions without any audio."""
    return {
        "song01": dict(zip(model.FEATURES, [90, 0.9, 0.3, 0.4, 0.2, 0.1])),
        "song02": dict(zip(model.FEATURES, [160, 0.2, 0.2, 0.3, 0.4, 0.3])),
    }


@pytest.fixture
def rows(song_features):
    """Create explicitly synthetic test rows using the deterministic demo generator."""
    return make_synthetic_mixes.make_rows(song_features, repeats=5, noise_db=0.05, timestamp="test")


@pytest.fixture
def write_csv(tmp_path):
    """Write isolated test CSVs with the exact training schema."""
    def write(rows, name="mixes.csv"):
        """Save simulated rows only inside pytest's temporary folder."""
        path = tmp_path / name
        with path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(file, fieldnames=training.CSV_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)
        return path
    return write


def test_real_only_filter_and_explicit_mixing(rows, write_csv):
    """Simulated real rows are retained; synthetic rows need explicit opt-in."""
    real = [dict(row, source="real") for row in rows[:3]]
    synthetic = rows[3:6]
    karaoke = {"context": "karaoke", "song_id": "fixed_rule", "source": "real"}
    path = write_csv(real + synthetic + [karaoke])
    selected, skipped = training.load_rows(path)
    assert len(selected) == 3
    assert {row["source"] for row in selected} == {"real"}
    assert skipped == {"synthetic": 3, "karaoke": 1}
    selected, skipped = training.load_rows(path, allow_synthetic=True)
    assert len(selected) == 6
    assert {row["source"] for row in selected} == {"real", "synthetic"}
    assert skipped["karaoke"] == 1


@pytest.mark.parametrize("field,value", [
    ("source", "unknown"), ("context", "unknown"), ("song_id", ""),
    ("tempo_bpm", "NaN"), ("drums_db", 100), ("bass_db", "bad"),
])
def test_invalid_csv_rows_fail(rows, write_csv, field, value):
    """Reject malformed real-labeled rows instead of silently changing training labels."""
    row = dict(rows[0], source="real")
    row[field] = value
    with pytest.raises(ValueError, match="line 2"):
        training.load_rows(write_csv([row]))


def test_bad_csv_header(tmp_path):
    """The documented schema must be present before rows are read."""
    path = tmp_path / "bad.csv"
    path.write_text("song_id,context\nsong01,casual\n")
    with pytest.raises(ValueError, match="columns"):
        training.load_rows(path)


def test_training_defaults_to_real_and_does_not_save_empty(rows, write_csv, tmp_path, monkeypatch, capsys):
    """Default training refuses an all-synthetic file and creates no real model."""
    path = write_csv(rows)
    destination = tmp_path / "model.joblib"
    monkeypatch.setattr(train_model, "MODEL_PATH", destination)
    assert train_model.main(["--csv", str(path)]) == 1
    assert not destination.exists()
    output = capsys.readouterr()
    assert "Excluded synthetic: 30" in output.out
    assert "no eligible rows" in output.err


def test_synthetic_training_warns_and_uses_separate_model(rows, write_csv, tmp_path, monkeypatch, capsys):
    """Opted-in demo training must not overwrite the default real model path."""
    path = write_csv(rows)
    real_model = tmp_path / "model.joblib"
    monkeypatch.setattr(train_model, "MODEL_PATH", real_model)
    assert train_model.main(["--csv", str(path), "--allow-synthetic"]) == 0
    synthetic_model = real_model.with_name("model_synthetic.joblib")
    assert synthetic_model.exists() and not real_model.exists()
    fitted = model.GainModel.load(synthetic_model)
    assert fitted.n_rows == 30
    assert fitted.training_sources == ["synthetic"]
    output = capsys.readouterr().out
    assert "WARNING: SYNTHETIC" in output
    assert "Rows per context" in output and "Rows per song" in output
    assert "song01: 15" in output and "song02: 15" in output


def test_real_training_default_destination(rows, write_csv, tmp_path, monkeypatch, capsys):
    """A simulated real-only CSV uses model.joblib and no synthetic warning."""
    path = write_csv([dict(row, source="real") for row in rows])
    destination = tmp_path / "model.joblib"
    monkeypatch.setattr(train_model, "MODEL_PATH", destination)
    assert train_model.main(["--csv", str(path)]) == 0
    assert destination.exists()
    assert "WARNING: SYNTHETIC" not in capsys.readouterr().out


def test_evaluation_report_and_sensitivity_label(rows, write_csv, capsys):
    """Print all requested comparisons and mark the sweep as diagnostic, not tuning."""
    assert evaluate_model.main(["--csv", str(write_csv(rows)), "--allow-synthetic"]) == 0
    output = capsys.readouterr().out
    for phrase in ["WARNING: SYNTHETIC", "NOT REAL RESULTS", "songs: 2", "Selected rows: 30",
                   "presets: overall", "context_mean: overall", "ridge: overall",
                   "per context", "per output", "sensitivity only, not for choosing"]:
        assert phrase in output
    for key in GAIN_KEYS:
        assert key in output
    for alpha in ["0.1", "100"]:
        assert alpha in output


def test_evaluation_refuses_synthetic_without_flag(rows, write_csv, capsys):
    """An all-synthetic input must not silently produce a real-only report."""
    assert evaluate_model.main(["--csv", str(write_csv(rows))]) == 1
    assert "at least two songs" not in capsys.readouterr().out


def test_generator_hidden_rule_and_labels(song_features):
    """The disclosed linear rule has the requested slow-vocal and low-bass effects."""
    features = dict(song_features["song01"], tempo_bpm=60, bass_low_share=0.9, drums_share=0.25, brightness=0.5)
    np.testing.assert_allclose(make_synthetic_mixes.hidden_residual(features), [0, -3.6, 3, 1.5])
    first = make_synthetic_mixes.make_rows({"demo": features}, repeats=2, noise_db=0, seed=1)
    second = make_synthetic_mixes.make_rows({"demo": features}, repeats=2, noise_db=0, seed=1)
    assert first == second
    assert len(first) == 6
    assert all(row["source"] == "synthetic" and row["context"] != "karaoke" for row in first)
    assert first[0]["vocals_db"] == 3
    assert all(-24 <= row[key] <= 12 for row in first for key in GAIN_KEYS)


@pytest.mark.parametrize("kwargs", [{"repeats": 0}, {"noise_db": -1}, {"noise_db": np.nan}])
def test_generator_invalid_options(song_features, kwargs):
    """Reject invalid generation settings before any output file is written."""
    with pytest.raises(ValueError):
        make_synthetic_mixes.make_rows(song_features, **kwargs)


def test_generator_csv_and_real_file_protection(song_features, tmp_path, monkeypatch):
    """Write a separate synthetic CSV and reject the real feedback destination."""
    features_path = tmp_path / "features.json"
    features_path.write_text(json.dumps(song_features))
    output = tmp_path / "mixes_synthetic.csv"
    assert make_synthetic_mixes.main(["--features", str(features_path), "--output", str(output)]) == 0
    selected, _ = training.load_rows(output, allow_synthetic=True)
    assert len(selected) == 30
    assert {row["source"] for row in selected} == {"synthetic"}
    real_path = tmp_path / "real_mixes.csv"
    real_path.write_text("keep real feedback intact")
    monkeypatch.setattr(make_synthetic_mixes, "TRAINING_PATH", real_path)
    with pytest.raises(SystemExit) as error:
        make_synthetic_mixes.main(["--features", str(features_path), "--output", str(real_path)])
    assert error.value.code == 2
    assert real_path.read_text() == "keep real feedback intact"
