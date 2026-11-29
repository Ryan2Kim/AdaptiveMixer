"""Run with: python -m pytest tests/test_mixer.py -v."""

import numpy as np
import pytest

from player.mixer import db_to_linear, mix_block, smooth_gains, soft_limit


@pytest.fixture
def stems():
    """Make repeatable stereo samples without audio files or hardware."""
    return np.random.default_rng(250).uniform(-0.5, 0.5, (4, 64, 2)).astype(np.float32)


def constant_ramp(db, frames):
    """Make a fixed linear gain for every stem and sample from one dB value."""
    return np.full((4, frames), db_to_linear(db), dtype=np.float32)


def test_zero_db_equals_plain_sum(stems):
    """A gain of 0 dB must leave each stem unchanged before summing."""
    mixed = mix_block(stems, constant_ramp(0, stems.shape[1]))
    np.testing.assert_array_equal(mixed, stems.sum(axis=0))
    assert mixed.shape == (64, 2)
    assert mixed.dtype == np.float32


def test_plus_six_db_about_doubles_amplitude(stems):
    """Six dB is about twice the original amplitude (exactly about 1.995)."""
    mixed = mix_block(stems, constant_ramp(6, stems.shape[1]))
    np.testing.assert_allclose(mixed, 2 * stems.sum(axis=0), rtol=0.003, atol=1e-6)


def test_minus_twenty_four_db_is_quiet(stems):
    """Minus 24 dB keeps about 6.3% of the amplitude; it is not complete mute."""
    mixed = mix_block(stems, constant_ramp(-24, stems.shape[1]))
    np.testing.assert_allclose(mixed, 0.0630957 * stems.sum(axis=0), atol=1e-7)
    assert np.max(np.abs(mixed)) < 0.064 * np.max(np.abs(stems.sum(axis=0)))


def test_db_conversion_and_clamping():
    """Both single gains and arrays must obey the lower and upper dB limits."""
    assert db_to_linear(0) == 1.0
    np.testing.assert_allclose(
        db_to_linear([-100, -24, 0, 12, 100]),
        [10 ** (-24 / 20), 10 ** (-24 / 20), 1, 10 ** (12 / 20), 10 ** (12 / 20)],
        rtol=1e-6,
    )


@pytest.mark.parametrize("threshold", [0.0, 0.8, 0.95])
def test_soft_limit_is_bounded_and_preserves_small_samples(threshold):
    """Limiting must work on both signs while keeping quiet samples exact."""
    quiet = np.array([-threshold, -threshold / 2, 0, threshold / 2, threshold], dtype=np.float32)
    np.testing.assert_array_equal(soft_limit(quiet, threshold), quiet)
    loud = np.array([-1e6, -2, -1, 0, 1, 2, 1e6], dtype=np.float32)
    limited = soft_limit(loud, threshold)
    assert np.all(np.abs(limited) <= 1.0)
    np.testing.assert_array_equal(limited, -soft_limit(-loud, threshold))
    above = (1 + threshold) / 2
    assert threshold < soft_limit(above, threshold) < above


def test_ramp_moves_monotonically_toward_target():
    """Each stem must approach its target without overshooting in either direction."""
    current = np.array([-24, 12, -12, 0], dtype=np.float32)
    target = np.array([12, -24, 0, 0], dtype=np.float32)
    ramp, new_current = smooth_gains(current, target, 1000, 1000)
    assert ramp.shape == (4, 1000)
    assert ramp.dtype == np.float32
    direction = np.sign(target - current)[:, None]
    with_start = np.column_stack((db_to_linear(current), ramp))
    assert np.all(np.diff(with_start, axis=1) * direction >= -1e-7)
    lower = np.minimum(db_to_linear(current), db_to_linear(target))[:, None]
    upper = np.maximum(db_to_linear(current), db_to_linear(target))[:, None]
    assert np.all(ramp >= lower)
    assert np.all(ramp <= upper)
    np.testing.assert_allclose(db_to_linear(new_current), ramp[:, -1])
    np.testing.assert_allclose(new_current, target, atol=0.05)


def test_ramp_time_constant_and_block_continuity():
    """Splitting a ramp into blocks must preserve its timing and saved dB state."""
    current = np.zeros(4, dtype=np.float32)
    target = np.full(4, 6, dtype=np.float32)
    whole, whole_current = smooth_gains(current, target, 150, 1000)
    first, saved = smooth_gains(current, target, 60, 1000)
    second, final = smooth_gains(saved, target, 90, 1000)
    np.testing.assert_allclose(np.concatenate((first, second), axis=1), whole, rtol=1e-6)
    np.testing.assert_allclose(final, whole_current, rtol=1e-6)
    np.testing.assert_allclose(whole_current, 6 * (1 - np.exp(-1)), rtol=1e-6)


def test_empty_blocks_preserve_current_gains():
    """An empty block has no output samples and makes no smoothing progress."""
    current = np.array([-24, -12, 0, 12], dtype=np.float32)
    ramp, saved = smooth_gains(current, np.zeros(4), 0, 44100)
    assert ramp.shape == (4, 0)
    np.testing.assert_array_equal(saved, current)
    assert mix_block(np.empty((4, 0, 2), dtype=np.float32), ramp).shape == (0, 2)


@pytest.mark.parametrize("threshold", [-0.1, 1, float("nan")])
def test_invalid_limiter_threshold(threshold):
    """Reject a threshold that leaves no valid space for the limiter curve."""
    with pytest.raises(ValueError, match="threshold"):
        soft_limit([0], threshold)


@pytest.mark.parametrize("kwargs", [{"frames": -1}, {"sample_rate": 0}, {"tau": 0}])
def test_invalid_smoothing_parameters(kwargs):
    """Reject invalid timing values with a useful error instead of dividing by zero."""
    settings = {"frames": 10, "sample_rate": 44100, "tau": 0.15}
    settings.update(kwargs)
    with pytest.raises(ValueError):
        smooth_gains(np.zeros(4), np.zeros(4), **settings)


def test_invalid_mixer_shapes():
    """Reject mono stems and wrongly shaped ramps before accidental broadcasting."""
    with pytest.raises(ValueError, match="stem_blocks"):
        mix_block(np.zeros((4, 10, 1)), np.ones((4, 10)))
    with pytest.raises(ValueError, match="gain_ramp"):
        mix_block(np.zeros((4, 10, 2)), np.ones((4, 9)))
