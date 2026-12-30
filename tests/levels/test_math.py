"""Run with python3 test_math.py [directory containing tempo_math.py]."""
from array import array
from math import exp, pi, sin
from pathlib import Path
import random
import sys
import unittest

root = Path(__file__).resolve().parent
if __name__ == "__main__" and len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
    root = sys.argv.pop(1)
sys.path.insert(0, str(root))
from tempo_math import estimate, tapped


def encoded(wave):
    pcm = array("h", (round(max(-32768, min(32767, x))) for x in wave))
    if sys.byteorder != "little":
        pcm.byteswap()
    return pcm.tobytes()


def drums(bpm, style="click", jitter=0.0, missing=(), seconds=11, seed=45):
    rng = random.Random(seed)
    wave = [0.] * (8000 * seconds)
    kick = [18000 * sin(2*pi*65*i/8000) * exp(-i/280) for i in range(900)]
    snare = [rng.uniform(-18500, 18500) * exp(-i/200) for i in range(640)]
    hat = [rng.uniform(-4500, 4500) * exp(-i/65) for i in range(200)]
    click = [14000.] * 60

    def play(sound, when, gain=1.):
        start = round((when + rng.uniform(-jitter, jitter)) * 8000)
        for i, value in enumerate(sound, start):
            if 0 <= i < len(wave):
                wave[i] += gain * value

    step = 60 / bpm
    for n in range(int(seconds / step) + 1):
        beat = 0.127 + n * step
        if n in missing:
            continue
        if style == "click":
            play(click, beat)
        elif style == "kick":
            play(kick, beat)
        else:
            if style == "pop" or n % 2 == 0:
                play(kick, beat, rng.uniform(.85, 1.))
            if n % 2:
                play(snare, beat)
            if style == "rap" and n % 4 == 1:
                play(kick, beat + .5 * step, .76)
            play(hat, beat, .7)
            play(hat, beat + .5 * step)
    return encoded(wave)


class TempoTests(unittest.TestCase):
    def test_clicks(self):
        for bpm in (60, 72, 80, 90, 100, 110, 120, 126, 128, 135, 150, 160, 174, 185):
            with self.subTest(bpm=bpm):
                self.assertAlmostEqual(estimate(drums(bpm)), bpm, delta=1)

    def test_aligned_triples(self):
        # At 180 BPM every third beat starts on a frame boundary.
        wave = [0.] * 80000
        for index in range(30):
            start = round(index * 8000 / 3)
            wave[start:start+80] = [16000.] * 80
        self.assertEqual(estimate(encoded(wave)), 180)

    def test_drums(self):
        for style in ("kick", "pop", "rap"):
            for bpm in (70, 85, 96, 115, 128, 145, 174):
                with self.subTest(style=style, bpm=bpm):
                    pcm = drums(bpm, style, .011, (4, 13))
                    self.assertAlmostEqual(estimate(pcm), bpm, delta=2)

    def test_backing_track(self):
        rng = random.Random(42)
        raw = array("h", drums(95, "rap", .010, (4, 13), seconds=14))
        if sys.byteorder != "little":
            raw.byteswap()
        wave = [
            x + 3000 * (sin(2*pi*110*i/8000) + sin(2*pi*165*i/8000) + rng.uniform(-.7, .7))
            for i, x in enumerate(raw)
        ]
        self.assertAlmostEqual(estimate(encoded(wave)), 95, delta=2)

    def test_unreliable(self):
        rng = random.Random(52)
        self.assertIsNone(estimate(b""))
        self.assertIsNone(estimate(bytes(160000)))
        self.assertIsNone(estimate(encoded([rng.uniform(-12000, 12000) for _ in range(90000)])))
        for frequency in (50, 170, 440):
            tone = [15000 * sin(2*pi*frequency*i/8000) for i in range(80000)]
            self.assertIsNone(estimate(encoded(tone)))
        wave = [0.] * 80000
        for _ in range(32):
            start = rng.randrange(len(wave) - 120)
            wave[start:start+120] = [12000.] * 120
        self.assertIsNone(estimate(encoded(wave)))

    def test_taps(self):
        self.assertEqual(tapped([3, 3.5, 4, 4.5]), 120)
        self.assertEqual(tapped([0, .51, 1., 2., 2.50, 3.]), 120)
        self.assertEqual(tapped([0, .5, 1, 1.1, 1.5, 2., 2.5]), 120)
        self.assertEqual(tapped([0, .2, .4, .6]), 300)
        self.assertEqual(tapped([0, 2, 4, 6]), 30)
        for seq in ([], [0, .5, 1], [1, 1, 1.5, 2], [2, 1, 1.5, 2], [1, 4, 7, 10]):
            self.assertIsNone(tapped(seq))


if __name__ == "__main__":
    unittest.main()
