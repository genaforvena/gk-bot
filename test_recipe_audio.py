"""Render selected bot recipes against a synthetic phrase with the bundled GK binary."""

from array import array
import math
import random
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

import bot
import commands
import suggestions

# One fixed draw per run: an unseeded draw made this test fail 2-4 times in 8-12 runs
# (oracle #1980) when it sampled a recipe with only 1-2 grains.

RNG_SEED = 2026


class RecipeAudioTests(unittest.TestCase):
    def test_bot_pattern_names_match_the_bundled_gk(self):
        gk = Path(__file__).with_name("gk")
        result = subprocess.run([str(gk), "patterns"], capture_output=True, text=True, check=True)
        # Pattern entries are indented; the header and footer help lines are not.
        names = {line.split()[0] for line in result.stdout.splitlines()
                 if line.startswith("  ") and line.split()}
        self.assertEqual(set(commands.PATTERNS), names)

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
            rng = random.Random(RNG_SEED)
            starters = (*suggestions.scripts(profile, rng=rng), *suggestions.scripts(profile, 1, rng=rng))
            experiments = [(key, command.removeprefix("gk: ")) for key in suggestions.DIRECTIONS
                           for command in suggestions.explorations(key, profile)]
            for index, (recipe, script) in enumerate([*starters, *experiments]):
                with self.subTest(recipe=recipe):
                    work = root / f"{index:02}-{recipe}"
                    work.mkdir()
                    words = ["seed 17", *script.split(" | ")]
                    bot.make_mix(source, words, "script", False, False, work)
                    edits = [tuple(map(int, row.split())) for row in (work / "grains.txt").read_text().splitlines()]
                    moved = sum(place != origin for place, origin, _ in edits)
                    # A recipe with fewer than 4 grains cannot move 90% of them (1 grain is 0 or 100%):
                    # the recipes still render and differ, so only the longer edit lists are checked here.
                    # A ranged recipe only re-sources the grains starting inside its range, so most
                    # grains outside it correctly keep their source time.
                    if len(edits) >= 4 and "@" not in script:
                        self.assertGreater(moved, len(edits) * 0.9)
                    else:
                        self.assertGreater(moved, 0)
                    with wave.open(str(work / "out/script.wav"), "rb") as file:
                        rendered = array("h")
                        rendered.frombytes(file.readframes(file.getnframes()))
                    peak = max(map(abs, rendered))
                    self.assertGreater(peak, 1000)
                    near_peak = sum(abs(sample) >= peak - 2 for sample in rendered)
                    self.assertLess(near_peak / len(rendered), 0.002)


if __name__ == "__main__":
    unittest.main()
