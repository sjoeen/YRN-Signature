"""Local beat and tap tempo estimation. PCM is 8 kHz mono signed 16-bit LE."""
from array import array
from math import isfinite, sqrt
from statistics import median
import sys

try:
    from math import sumprod
except ImportError:  # Python < 3.12
    def sumprod(a, b):
        return sum(x * y for x, y in zip(a, b))


def tapped(times) -> int | None:
    """Estimate BPM from the most recent taps, ignoring isolated bad intervals."""
    times = list(times)[-9:]
    if len(times) < 4:
        return None
    intervals = [b - a for a, b in zip(times, times[1:])]
    if any(d <= 0 or not isfinite(d) for d in intervals):
        return None
    period = median(intervals)
    regular = [d for d in intervals if abs(d - period) <= 0.15 * period]
    if len(regular) * 2 < len(intervals):
        return None
    bpm = round(60 * len(regular) / sum(regular))
    return bpm if 30 <= bpm <= 300 else None


# Non-overlapping 64-sample frames give 125 onset measurements per second.
_FPS = 125


def _powers(samples):
    """Split energy by the variation within and between groups of 4 and 16."""
    bass, mid, high = [], [], []
    it = iter(samples)
    groups = zip(it, it, it, it)
    for _ in range(len(samples) // 64):
        e1 = e4 = e16 = 0
        for _ in range(4):
            block = 0
            for _ in range(4):
                a, b, c, d = next(groups)
                group = a + b + c + d
                block += group
                e1 += a*a + b*b + c*c + d*d
                e4 += group*group
            e16 += block*block
        # Each band's sum of squares is scaled by 16 for integer arithmetic.
        bass.append(e16)
        mid.append(4 * e4 - e16)
        high.append(16 * e1 - 4 * e4)
    return bass, mid, high


def _onsets(power):
    # Smooth before taking positive changes in amplitude over 16 ms.
    level = [sqrt(a + 2*b + c) for a, b, c in zip(power, power[1:], power[2:])]
    peak = max(level)
    if peak < 64 * 12:
        return None
    flux = [max(0., 0.95*b - a - 0.005*peak) for a, b in zip(level, level[2:])]
    positives = sorted(x for x in flux if x)
    if len(positives) < 12:
        return None
    # Limit exceptional hits, and let quieter percussion contribute too.
    limit = positives[int(0.97 * len(positives))]
    return [min(1., x / limit) for x in flux]


def _correlations(signal):
    # Center the envelope so random transients have near-zero correlation.
    n = len(signal)
    mean = sum(signal) / n
    x = [v - mean for v in signal]
    total = sumprod(x, x)
    if not total:
        return None
    return [sumprod(x[:n-k], x[k:]) / total * n / (n-k)
            for k in range(min(n // 2, 6 * _FPS + 2))]


def estimate(pcm: bytes) -> int | None:
    """Return a likely 60–185 BPM pulse, or None without enough periodic sound."""
    if len(pcm) < 16000 * 5 or len(pcm) % 2:
        return None
    samples = array('h')
    samples.frombytes(pcm[-16000 * 16:])
    if sys.byteorder != 'little':
        samples.byteswap()
    powers = _powers(samples)
    # A sustained tone can look periodic when sampled at the frame rate.
    # Check for genuine changes in energy over 128 ms blocks first.
    energy = [sum(frame) for frame in zip(*powers)]
    blocks = sorted(sum(energy[k:k+16]) for k in range(0, len(energy)-15, 16))
    tail = len(blocks) // 20
    if blocks[tail] >= .80 * blocks[-tail-1]:
        return None
    bands = [b for power in powers if (b := _onsets(power))]
    if not bands:
        return None
    signal = [sum(values) for values in zip(*bands)]
    threshold = max(signal) * 0.25
    if sum(v >= threshold for v in signal) < 12:
        return None
    corr = _correlations([a + 2*b + c for a, b, c in zip(signal, signal[1:], signal[2:])])
    # A near-perfect cycle under 128 ms typically comes from a tone.
    if not corr or max(corr[5:16]) > .85:
        return None

    def strength(lag):
        i = int(lag)
        return corr[i] + (lag - i) * (corr[i + 1] - corr[i])

    # Look for a repeating pulse over several beats. A shorter pulse with
    # comparable strength helps distinguish 120 BPM from the 60 BPM octave.
    best, result = 0.17, None
    for bpm in range(60, 186):
        period = 60 * _FPS / bpm
        first = strength(period)
        if first < 0.10:
            continue
        score = weights = 0.
        for beats, weight in ((1, .36), (2, .26), (3, .15), (4, .15), (6, .08)):
            lag = beats * period
            if lag >= len(corr) - 1:
                break
            score += weight * strength(lag)
            weights += weight
        score /= weights
        # Avoid mistaking a recurring accent on every second or third beat
        # for the main pulse. The latter can only fit at the low end.
        penalty = .45 * max(0., strength(period / 2) - .45 * score)
        if bpm * 3 <= 185:
            penalty = max(penalty, .60 * (strength(period / 3) - .30 * score))
        score -= penalty
        if score > best:
            best, result = score, bpm
    return result
