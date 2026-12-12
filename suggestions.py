"""Generate GK scripts from a short source-audio sample."""

from array import array
from dataclasses import dataclass
import math
import statistics
import sys


RATE = 8000
FRAME = RATE // 50
SECONDS = 24


@dataclass(frozen=True)
class Profile:
    beats: int
    fade: int
    gap: int
    accent: int = 2

    def button(self, page):
        return f"ideas:{self.beats}:{self.fade}:{self.gap}:{self.accent}:{page}"


def decode_button(data):
    try:
        _, beats, fade, gap, accent, page = data.split(":")
        beats, fade, gap, accent, page = map(int, (beats, fade, gap, accent, page))
    except ValueError:
        return None
    if 1 <= beats <= 4 and 32 <= fade <= 56 and gap in (0, 1) and 1 <= accent <= 3 and page in (0, 1):
        return Profile(beats, fade, gap, accent), page
    return None


def analyse(pcm):
    """Measure sustained sound and fresh attacks in mono 8 kHz, signed 16-bit PCM."""
    samples = array("h")
    samples.frombytes(pcm)
    if sys.byteorder != "little":
        samples.byteswap()
    levels = [math.sqrt(sum(x * x for x in samples[i:i + FRAME]) / FRAME)
              for i in range(0, len(samples) - FRAME + 1, FRAME)]
    if not levels or max(levels) < 12:
        return None
    floor = max(8, max(levels) * 0.10)
    spans = []
    length = attacks = last_attack = 0
    previous = 0.0
    for i, level in enumerate(levels):
        if level >= floor:
            length += 1
            if level > max(floor, previous * 1.65) and i - last_attack >= 4:
                attacks += 1
                last_attack = i
        elif length:
            spans.append(length)
            length = 0
        previous = level
    if length:
        spans.append(length)
    sustain = statistics.median(spans) / 50
    attack_rate = attacks * 50 / len(levels)
    quiet = 1 - sum(spans) / len(levels)
    phrase = 2 + min(sustain, 2.5) * 0.8 - min(attack_rate, 4) * 0.35
    beats = 1 if len(levels) < 70 else min(4, max(2, round(phrase)))
    fade = min(56, max(32, round(40 + min(sustain, 2) * 6 - attack_rate)))
    accent = round(3 - min(attack_rate, 4) / 2)
    return Profile(beats, fade, int(quiet >= 0.32), accent)


def scripts(profile, page=0):
    """Build complementary edits with timing and fades derived from the source."""
    beats, fade, gap = profile.beats, profile.fade, profile.gap
    main = f"slice *{beats} env {fade} | grid {beats} fill"
    rolling = f"slice *{beats + 1} env {fade} | grid {beats + 1} fill"
    if page == 0:
        pick = "pick onset" if gap else "pick random"
        return (
            ("shuffle", main + " | pick random"),
            # At 0.85 the extra tail fits inside the two faded edges, even at env 32.
            ("slower", main + f" | {pick} | speed 0.85"),
        )
    slots = ["."] * 4
    slots[0] = slots[profile.accent] = "x"
    accents = f"slice *{beats} env {fade} | pat {''.join(slots)} cyc {4 * beats} | pick random"
    return (
        ("reverse", main + " | backwards"),
        ("longer", rolling + " | pick random"),
        ("filled", f"slice /3 env {fade} | grid {beats} fill | pick random"),
        ("accents", accents),
    )
