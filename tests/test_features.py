"""Synthetic numerical checks; none of these signals are training data or audio files."""

import numpy as np
import pytest

from server import features


@pytest.fixture
def sine():
    """Provide repeatable mono tones generated entirely in memory."""
    def make_sine(frequency, sample_rate=44100, seconds=3):
        """Return a sine sampled over the requested duration."""
        time = np.arange(int(sample_rate * seconds)) / sample_rate
        return np.sin(2 * np.pi * frequency * time)
    return make_sine


@pytest.mark.parametrize("frequency,expected_low", [(60, True), (1000, False)])
def test_bass_low_share(sine, frequency, expected_low):
    """Low bass tones belong below 100 Hz; a 1 kHz tone does not."""
    value = features.bass_low_share(sine(frequency), 44100)
    assert value > 0.95 if expected_low else value < 0.05


@pytest.mark.parametrize("bpm", [90, 120, 140])
@pytest.mark.parametrize("sample_rate", [22050, 44100, 48000])
def test_click_train_tempo(bpm, sample_rate):
    """Known click intervals must recover the beat within two BPM."""
    drums = np.zeros(12 * sample_rate)
    positions = np.rint(np.arange(0, 12, 60 / bpm) * sample_rate).astype(int)
    drums[positions[positions < len(drums)]] = 1.0
    assert features.tempo_bpm(drums, sample_rate) == pytest.approx(bpm, abs=2)


def test_energy_shares_and_helpers(sine):
    """Twice the amplitude means four times the energy: drums get 4/(4+1+1+1)."""
    tone = sine(200)
    stems = (2 * tone, tone, tone, tone)
    assert features.drums_share(stems) == pytest.approx(4 / 7)
    assert features.bass_share(stems) == pytest.approx(1 / 7)
    assert features.vocal_share(stems) == pytest.approx(1 / 7)
    np.testing.assert_allclose(features._energy_shares(stems), [4 / 7, 1 / 7, 1 / 7, 1 / 7])


@pytest.mark.parametrize("frequencies,bright", [([8000, 8200, 8500, 9000], True), ([100, 150, 200, 250], False)])
def test_brightness_of_summed_mix(sine, frequencies, bright):
    """High-frequency mixtures have high brightness and low-frequency mixtures do not."""
    mix = sum(sine(frequency) for frequency in frequencies)
    value = features.brightness(mix, 44100)
    assert value > 0.9 if bright else value < 0.1


def test_compute_features_matches_individual_helpers(sine):
    """The combined result must expose exactly the six documented helper values."""
    stems = (sine(200), sine(60), sine(1000), sine(8000))
    actual = features.compute_features(stems, 44100)
    expected = {
        "tempo_bpm": features.tempo_bpm(stems[0], 44100),
        "bass_low_share": features.bass_low_share(stems[1], 44100),
        "drums_share": features.drums_share(stems),
        "bass_share": features.bass_share(stems),
        "vocal_share": features.vocal_share(stems),
        "brightness": features.brightness(sum(stems), 44100),
    }
    assert set(actual) == set(features.FEATURE_NAMES)
    assert actual == pytest.approx(expected)
    assert all(isinstance(value, float) and np.isfinite(value) for value in actual.values())


@pytest.mark.parametrize("length", [0, 1, 1023, 44100])
def test_silence_and_empty_inputs(length):
    """Silence and empty arrays must produce six finite zeros without warnings."""
    silence = np.zeros(length)
    stems = (silence,) * 4
    assert features.compute_features(stems, 44100) == dict.fromkeys(features.FEATURE_NAMES, 0.0)
    for helper in (features.tempo_bpm, features.bass_low_share, features.brightness):
        assert helper(silence, 44100) == 0.0
    for helper in (features.drums_share, features.bass_share, features.vocal_share):
        assert helper(stems) == 0.0


def test_too_short_tempo():
    """A non-silent clip too short to compare beat periods must return zero tempo."""
    assert features.tempo_bpm(np.ones(100), 44100) == 0.0
    assert features.tempo_bpm(np.ones(44100), 44100) == 0.0


def test_brightness_uses_the_sum_not_separate_stem_powers(sine):
    """Opposite stems cancel in the summed mix even though each has energy."""
    high = sine(8000)
    quiet = np.zeros_like(high)
    result = features.compute_features((high, -high, quiet, quiet), 44100)
    assert result["brightness"] == 0.0
    assert result["drums_share"] == pytest.approx(0.5)


def test_welch_fraction_helper_and_nyquist(sine):
    """The shared spectrum helper must honor its cutoff and a low Nyquist frequency."""
    assert features._spectral_share(sine(60), 44100, 100, True) > 0.95
    assert features._spectral_share(sine(1000), 44100, 100, True) < 0.05
    assert features.brightness(sine(200, sample_rate=8000), 8000) == 0.0


def test_validators_accept_mono_arrays():
    """Normalize real array inputs while preserving the four-stem contract."""
    mono = features._mono(np.zeros(4, dtype=np.float32))
    assert mono.dtype == np.float64
    assert features._sample_rate(44100) == 44100.0
    validated = features._validated_stems((mono,) * 4)
    assert len(validated) == 4
    assert all(stem.shape == (4,) for stem in validated)


@pytest.mark.parametrize("audio", [np.zeros((4, 2)), [0, np.nan], [np.inf], [1j]])
def test_invalid_mono_arrays(audio):
    """Reject stereo, complex, and nonfinite inputs rather than emitting bad features."""
    with pytest.raises(ValueError):
        features._mono(audio)


@pytest.mark.parametrize("sample_rate", [0, -1, np.nan, np.inf])
def test_invalid_sample_rate(sample_rate):
    """Frequency and timing calculations require a positive finite rate."""
    with pytest.raises(ValueError):
        features._sample_rate(sample_rate)


@pytest.mark.parametrize("stems", [(np.zeros(4),) * 3, (np.zeros(4),) * 3 + (np.zeros(3),)])
def test_invalid_stem_sets(stems):
    """Require four equal-length arrays before combining samples or energy ratios."""
    with pytest.raises(ValueError):
        features._validated_stems(stems)


def test_large_and_quiet_signals_remain_finite():
    """Common scaling keeps energy ratios valid at very large or tiny amplitudes."""
    for scale in (1e200, 1e-200):
        stems = (np.full(4096, 2 * scale),) + (np.full(4096, scale),) * 3
        result = features.compute_features(stems, 44100)
        assert all(np.isfinite(value) for value in result.values())
        assert result["drums_share"] == pytest.approx(4 / 7)
