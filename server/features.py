"""Pure numerical song features. Stem order is drums, bass, vocals, other."""

import numpy as np
from scipy import signal

FEATURE_NAMES = (
    "tempo_bpm", "bass_low_share", "drums_share", "bass_share", "vocal_share", "brightness",
)


def _mono(audio):
    """Accept a finite one-dimensional signal and use float64 for calculations."""
    if np.iscomplexobj(audio):
        raise ValueError("audio must contain real samples")
    audio = np.asarray(audio, dtype=np.float64)
    if audio.ndim != 1 or not np.all(np.isfinite(audio)):
        raise ValueError("audio must be a finite one-dimensional mono array")
    return audio


def _sample_rate(sample_rate):
    """Reject invalid sample rates before converting sample positions into seconds."""
    if not np.isscalar(sample_rate) or not np.isfinite(sample_rate) or sample_rate <= 0:
        raise ValueError("sample_rate must be positive and finite")
    return float(sample_rate)


def _validated_stems(stems):
    """Check for four equally long mono arrays without stacking copies of the audio."""
    if len(stems) != 4:
        raise ValueError("expected four stems: drums, bass, vocals, other")
    stems = tuple(_mono(stem) for stem in stems)
    if len({len(stem) for stem in stems}) != 1:
        raise ValueError("stems must have the same number of samples")
    return stems


def _energy_shares(stems):
    """Divide each mean-square energy by their sum, handling silence and overflow."""
    stems = _validated_stems(stems)
    scale = max(np.max(np.abs(stem), initial=0.0) for stem in stems)
    if scale == 0:
        return np.zeros(4, dtype=np.float64)
    # A common scale cancels in the ratios and keeps squaring large values safe.
    energies = np.array([np.mean(np.square(stem / scale)) for stem in stems])
    return energies / energies.sum()


def _spectral_share(audio, sample_rate, cutoff_hz, below):
    """Measure a Welch power fraction below or above a frequency, safely for silence."""
    audio = _mono(audio)
    sample_rate = _sample_rate(sample_rate)
    scale = np.max(np.abs(audio), initial=0.0)
    if scale == 0:
        return 0.0
    # Short clips use all available samples instead of triggering a Welch warning.
    frequencies, power = signal.welch(
        audio / scale, fs=sample_rate, nperseg=min(4096, len(audio)),
    )
    total = power.sum()
    if total <= 0:
        return 0.0
    selected = frequencies < cutoff_hz if below else frequencies > cutoff_hz
    return float(np.clip(power[selected].sum() / total, 0.0, 1.0))


def tempo_bpm(drums, sample_rate):
    """Find the drums' repeating onset period in 70-180 BPM, or return 0 if unclear."""
    drums = _mono(drums)
    sample_rate = _sample_rate(sample_rate)
    scale = np.max(np.abs(drums), initial=0.0)
    if len(drums) < 1024 or scale == 0:
        return 0.0
    _, _, spectrum = signal.stft(
        drums / scale, fs=sample_rate, nperseg=1024, noverlap=512, nfft=1024,
        boundary=None, padded=False,
    )
    # Increases in spectral magnitude indicate new drum attacks; decreases do not.
    envelope = np.maximum(np.diff(np.abs(spectrum), axis=1), 0.0).sum(axis=0)
    envelope_rate = sample_rate / 512
    minimum_lag = max(1, int(np.ceil(envelope_rate * 60 / 180)))
    maximum_lag = int(np.floor(envelope_rate * 60 / 70))
    if maximum_lag < minimum_lag or len(envelope) < 2 * maximum_lag + 1:
        return 0.0  # Require enough envelope to compare two of the longest periods.
    envelope -= envelope.mean()
    correlation = signal.correlate(envelope, envelope, mode="full", method="fft")
    correlation = correlation[len(envelope) - 1:]
    peaks, _ = signal.find_peaks(correlation)
    peaks = peaks[(peaks >= minimum_lag) & (peaks <= maximum_lag)]
    if len(peaks) == 0 or correlation[peaks].max() <= 0:
        return 0.0
    # Within 5% of the strongest peak, prefer the shortest period (highest BPM).
    close = peaks[correlation[peaks] >= 0.95 * correlation[peaks].max()]
    peak = int(close.min())
    # A parabola between neighboring lags improves accuracy between STFT frames.
    left, center, right = correlation[peak - 1:peak + 2]
    denominator = left - 2 * center + right
    offset = 0.0 if denominator == 0 else 0.5 * (left - right) / denominator
    lag = peak + np.clip(offset, -0.5, 0.5)
    return float(np.clip(60 * envelope_rate / lag, 70.0, 180.0))


def bass_low_share(bass, sample_rate):
    """Return the fraction of the bass stem's Welch power strictly below 100 Hz."""
    return _spectral_share(bass, sample_rate, 100.0, below=True)


def drums_share(stems):
    """Return drums mean-square energy divided by the energy of all four stems."""
    return float(_energy_shares(stems)[0])


def bass_share(stems):
    """Return bass mean-square energy divided by the energy of all four stems."""
    return float(_energy_shares(stems)[1])


def vocal_share(stems):
    """Return vocal mean-square energy divided by the energy of all four stems."""
    return float(_energy_shares(stems)[2])


def brightness(mix, sample_rate):
    """Return the fraction of the summed mono mix's Welch power above 4 kHz."""
    return _spectral_share(mix, sample_rate, 4000.0, below=False)


def compute_features(stems, sample_rate):
    """Describe four equal-length mono stems with six finite, JSON-ready floats."""
    stems = _validated_stems(stems)
    sample_rate = _sample_rate(sample_rate)
    # Gain ratios are unchanged by a common scale; it also makes summing safe.
    scale = max(np.max(np.abs(stem), initial=0.0) for stem in stems)
    if scale == 0:
        return dict.fromkeys(FEATURE_NAMES, 0.0)
    normalized = tuple(stem / scale for stem in stems)
    shares = _energy_shares(normalized)
    return {
        "tempo_bpm": tempo_bpm(normalized[0], sample_rate),
        "bass_low_share": bass_low_share(normalized[1], sample_rate),
        "drums_share": float(shares[0]),
        "bass_share": float(shares[1]),
        "vocal_share": float(shares[2]),
        "brightness": brightness(sum(normalized), sample_rate),
    }
