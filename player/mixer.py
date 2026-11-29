"""NumPy-only helpers for mixing drums, bass, vocals, and other stereo stems."""

import numpy as np


def db_to_linear(db):
    """Clamp dB gains to [-24, 12], then convert them to amplitude multipliers."""
    db = np.clip(np.asarray(db, dtype=np.float32), -24.0, 12.0)
    return np.power(np.float32(10.0), db / np.float32(20.0))


def soft_limit(x, threshold=0.8):
    """Leave quiet samples alone and bend louder samples smoothly toward +/-1."""
    if not 0.0 <= threshold < 1.0:
        raise ValueError("threshold must be at least 0 and less than 1")
    x = np.asarray(x, dtype=np.float32)
    magnitude = np.abs(x)
    headroom = 1.0 - threshold

    # Scale tanh to use the space between the threshold and full volume.
    excess = np.maximum(magnitude - threshold, 0.0)
    limited = threshold + headroom * np.tanh(excess / headroom)
    return np.where(magnitude <= threshold, x, np.copysign(limited, x))


def smooth_gains(current, target, frames, sample_rate, tau=0.15):
    """Smooth four dB gains; return a (4, frames) linear ramp and new current dB.

    Each sample moves a little closer to the target. After tau seconds, about
    63% of the dB change is complete. Pass the returned current into the next
    call to keep the smoothing continuous between blocks.
    """
    current = np.asarray(current, dtype=np.float32)
    target = np.asarray(target, dtype=np.float32)
    if current.shape != (4,) or target.shape != (4,):
        raise ValueError("current and target must each contain four dB gains")
    if not np.all(np.isfinite(current)) or not np.all(np.isfinite(target)):
        raise ValueError("current and target gains must be finite")
    if not isinstance(frames, (int, np.integer)) or frames < 0:
        raise ValueError("frames must be a nonnegative integer")
    if not np.isfinite(sample_rate) or sample_rate <= 0:
        raise ValueError("sample_rate must be positive and finite")
    if not np.isfinite(tau) or tau <= 0:
        raise ValueError("tau must be positive and finite")

    # Keep the starting point and destination within the supported dB range.
    current = np.clip(current, -24.0, 12.0)
    target = np.clip(target, -24.0, 12.0)
    if frames == 0:
        return np.empty((4, 0), dtype=np.float32), current.copy()

    # Start at sample 1 so the next block continues after the previous sample.
    times = np.arange(1, frames + 1, dtype=np.float32) / sample_rate
    remaining = np.exp(-times / tau)
    ramp_db = target[:, None] + (current - target)[:, None] * remaining
    return db_to_linear(ramp_db), ramp_db[:, -1].copy()


def mix_block(stem_blocks, gain_ramp):
    """Multiply each stereo stem by its linear ramp and sum the four stems.

    Stems must have shape (4, frames, 2), ordered drums, bass, vocals, other.
    The ramp must have shape (4, frames). The result has shape (frames, 2).
    Call soft_limit separately when you want to limit the resulting samples.
    """
    stem_blocks = np.asarray(stem_blocks, dtype=np.float32)
    gain_ramp = np.asarray(gain_ramp, dtype=np.float32)
    if stem_blocks.ndim != 3 or stem_blocks.shape[0] != 4 or stem_blocks.shape[2] != 2:
        raise ValueError("stem_blocks must have shape (4, frames, 2)")
    if gain_ramp.shape != stem_blocks.shape[:2]:
        raise ValueError("gain_ramp must have shape (4, frames)")

    # The extra gain dimension applies the same gain to left and right channels.
    return np.sum(stem_blocks * gain_ramp[:, :, None], axis=0)
