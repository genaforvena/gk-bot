"""Render selected bot recipes against a synthetic phrase with the bundled GK binary."""

from array import array
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

import bot
import suggestions


class RecipeAudioTests(unittest.TestCase):
    def test_generated_starters_move_phrases_without_flattening_peaks(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "phrase.wav"
            sample_rate = 22050
            with wave.open(str(source), "wb") as file:
                file.setparams((1, 2, sample_rate, 0, "NONE", "not compressed"))
                samples = array("h")
                for frame in range(8 * sample_rate):
                    seconds = frame / sample_rate
                    pulse = max(0, 1 - seconds % 0.5 * 7) ** 2
                    pitch = (173, 233, 293, 349)[int(seconds * 2) % 4]
                    sample = (0.40 + 0.30 * pulse) * math.sin(2 * math.pi * pitch * seconds)
                    samples.append(round(32767 * sample))
                file.writeframes(samples.tobytes())

            profile = bot.source_profile(source)
            self.assertGreaterEqual(profile.beats, 2)
            short = next(script for name, script in suggestions.scripts(profile, 1) if name == "filled")
            for recipe, script in (*suggestions.scripts(profile), ("filled", short)):
                with self.subTest(recipe=recipe):
                    work = root / recipe
                    work.mkdir()
                    words = ["seed 17", *script.split(" | ")]
                    bot.make_mix(source, words, "script", False, False, work)
                    edits = [tuple(map(int, row.split())) for row in (work / "grains.txt").read_text().splitlines()]
                    moved = sum(place != origin for place, origin, _ in edits)
                    self.assertGreater(moved, len(edits) * 0.9)
                    with wave.open(str(work / "out/script.wav"), "rb") as file:
                        rendered = array("h")
                        rendered.frombytes(file.readframes(file.getnframes()))
                    peak = max(map(abs, rendered))
                    self.assertGreater(peak, 1000)
                    near_peak = sum(abs(sample) >= peak - 2 for sample in rendered)
                    self.assertLess(near_peak / len(rendered), 0.002)


if __name__ == "__main__":
    unittest.main()
