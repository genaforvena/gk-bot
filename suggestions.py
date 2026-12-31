"""Generate GK scripts from a short source-audio sample."""

from array import array
from dataclasses import dataclass
import math
import statistics
import sys


RATE = 8000
FRAME = RATE // 50
SECONDS = 24
ENV_MAX = 50  # gk language: env takes 0-50; larger values drop the slice statement


@dataclass(frozen=True)
class Profile:
    beats: int
    fade: int
    gap: int
    accent: int = 2
    span: int = 0

    def button(self, page):
        return f"ideas:{self.beats}:{self.span}:{self.fade}:{self.gap}:{self.accent}:{page}"


def decode_button(data):
    try:
        _, beats, span, fade, gap, accent, page = data.split(":")
        beats, span, fade, gap, accent, page = map(int, (beats, span, fade, gap, accent, page))
    except ValueError:
        return None
    # Old chat buttons may carry a fade up to 56; scripts() clamps it to ENV_MAX when building text.
    if 1 <= beats <= 4 and 0 <= span <= 8 and 32 <= fade <= 56 and gap in (0, 1) and 1 <= accent <= 3 and page in (0, 1):
        return Profile(beats, fade, gap, accent, span), page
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
    fade = min(ENV_MAX, max(32, round(40 + min(sustain, 2) * 6 - attack_rate)))
    accent = round(3 - min(attack_rate, 4) / 2)
    span = round(statistics.median([s / 50 for s in spans])) if spans else 0
    return Profile(beats, fade, int(quiet >= 0.32), accent, min(8, max(0, span)))


def _slice_stmt(rng, beats, fade):
    """One slice statement: length anchored on the measured beats, fade jittered."""
    span = rng.choice([beats, beats, beats + 1, max(1, beats - 1)])
    length = rng.choice([f"*{span}", f"/{rng.choice([2, 3, 4])}", f"*{span}"])
    env = max(32, min(ENV_MAX, fade + rng.randint(-6, 6)))
    return f"slice {length} env {env}"


def _grid_stmt(rng, beats, span):
    grid = rng.choice([beats, beats, span, 1, 2, 3, 4])
    return f"grid {grid} fill"


def _pick_stmt(rng, gap):
    return rng.choice(["pick random", "pick random", "pick onset" if gap else "pick random"])


def _tail_stmt(rng, profile):
    """An optional finishing statement, sampled per build."""
    return rng.choice([
        f"speed {rng.choice(['0.8', '0.85', '0.9', '1.15', '1.25'])}",
        "speed 0.85",
        "backwards",
        f"backwards {rng.choice(['0.25', '0.5', '0.75'])}",
        "",
        "",
    ])


def scripts(profile, page=0, rng=None):
    """Generate complementary scripts combinatorially from the measured profile.

    Every call samples fresh parts (slice length/env, grid size, pick mode,
    tail) anchored on the profile's beats/fade/gap, so repeated builds differ
    instead of repeating fixed templates. Names describe the dominant trait
    of each generated script.
    """
    import random as _random
    rng = rng or _random
    beats, fade, gap, span = profile.beats, min(ENV_MAX, max(32, profile.fade)), profile.gap, profile.span
    out = []
    seen = set()
    for _ in range(12):
        if len(out) >= (2 if page == 0 else 4):
            break
        slice_s = _slice_stmt(rng, beats, fade)
        grid_s = _grid_stmt(rng, beats, span or beats + 1)
        parts = [slice_s, grid_s, _pick_stmt(rng, gap)]
        tail = _tail_stmt(rng, profile)
        if tail:
            parts.append(tail)
        # occasional second slice composes lengths (slice *2 | slice /3 ...)
        if rng.random() < 0.25:
            parts.insert(1, _slice_stmt(rng, beats, fade))
        # sometimes touch only part of the track with a range; never on `grid`, the only
        # placement here: on a short source a placement range can snap empty and drop the
        # statement, leaving the script with no grains and the suggested button failing
        if rng.random() < 0.3:
            spots = [i for i, p in enumerate(parts) if p.startswith(("backwards", "pick "))]
            if spots:
                i = rng.choice(spots)
                parts[i] += " @ " + rng.choice(["25..50", "50..75", "50..100"])
        script = " | ".join(parts)
        if script in seen:
            continue
        seen.add(script)
        if "backwards" in tail:
            name = "reverse" if tail == "backwards" else "partial_reverse"
        elif tail.startswith("speed"):
            name = "slower" if float(tail.split()[1]) < 1 else "shuffle"
        else:
            name = "shuffle"
        out.append((name, script))
    # pad with the classic shapes if sampling collided (never expected)
    classic = [
        ("shuffle", f"slice *{beats} env {fade} | grid {beats} fill | pick random"),
        ("slower", f"slice *{beats} env {fade} | grid {beats} fill | pick onset | speed 0.85"),
    ]
    for name, script in classic:
        if len(out) >= (2 if page == 0 else 4):
            break
        if script not in seen:
            out.append((name, script))
    return tuple(out)


# Match whole requests. A negation or an extra constraint deserves a new
# question, never a partial match that silently discards it.
DIRECTIONS = {
    "shuffle": ("shuffle phrases", "shuffle", "rearrange phrases", "shuffle the phrases",
                "перемешать фразы", "перемешай фразы"),
    "smooth": ("less choppy", "make it less choppy", "smoother", "longer grains",
               "плавнее", "сделай плавнее", "длиннее зёрна"),
    "chop": ("shorter grains", "chop", "more cuts", "chop it up", "more choppy",
             "короче зёрна", "мельче", "больше нарезки"),
    "reverse": ("sometimes backwards", "occasionally backwards", "reverse some cuts",
                "reverse some phrases", "иногда задом наперёд", "иногда задом наперед"),
    "slow": ("slow down", "slower", "slow it down", "slow", "медленнее", "замедлить"),
    "stretch": ("stretch", "stretch a bit", "time stretch", "растянуть", "растяни"),
    "mirror": ("mirror the hits", "mirror the order", "mirror", "flip the order",
               "reverse the order", "reverse the order of hits",
               "отзеркалить порядок", "зеркально", "в обратном порядке"),
    "ranges": ("different parts", "different grinds", "only the ending", "a range",
               "range", "разные части", "разные участки", "только конец", "диапазон"),
}


def direction(request):
    words = " ".join(request.casefold().strip(" ?!.").split())
    for prefix in ("how do i ", "how to ", "can you ", "please ", "как ", "пожалуйста "):
        if words.startswith(prefix):
            words = words[len(prefix):]
            break
    return next((key for key, aliases in DIRECTIONS.items() if words in aliases), None)


def explorations(key, profile):
    """Two related experiments. Keep the rest of the recipe readable."""
    beats, fade = (profile.beats, min(ENV_MAX, max(32, profile.fade))) if profile else (2, 44)

    def cut(length, grid=beats, tail=""):
        return f"gk: slice {length} env {fade} | grid {grid} fill | pick random{tail}"

    if key == "shuffle":
        other = beats * 2 if beats <= 2 else beats - 2
        return cut(f"*{beats}", beats), cut(f"*{other}", other)
    if key == "smooth":
        fade = max(48, fade)
        return cut(f"*{beats + 1}", beats + 1), cut(f"*{beats + 2}", beats + 2)
    if key == "chop":
        return cut("/2"), cut("/4")
    if key == "reverse":
        return tuple(cut(f"*{beats}", tail=f" | backwards {p}") for p in ("0.25", "0.5"))
    if key == "slow":
        return tuple(cut(f"*{beats}", tail=f" | speed {s}") for s in ("0.9", "0.75"))
    if key == "stretch":
        return tuple(cut(f"*{beats}", tail=f" | stretch {s}") for s in ("0.8", "1.25"))
    if key == "mirror":
        return tuple(cut(f"*{beats}", tail=" | mirror" + more)
                     for more in ("", " | backwards 0.25"))
    if key == "ranges":
        return (
            f"gk: slice *{beats} env {fade} | grid {beats} fill | pick random | backwards 0.5 @ 50..100",
            f"gk: slice *{beats} env {fade} | grid {beats} fill | pick random @ 50..100 from 0..50",
        )
    raise ValueError("unknown exploration")
