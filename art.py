"""Draws the bot's picture and description card (original art): a wave cut into grains and reshuffled."""
import math, random
from PIL import Image, ImageDraw, ImageFont

BG, COLOURS = (18, 16, 28), [(255, 107, 107), (255, 193, 94), (78, 205, 196), (122, 137, 255), (214, 122, 255)]


def grains(draw, cx, cy, inner, outer, n, rng):
    order = list(range(n))
    for i in range(0, n, 6):  # reshuffle inside each group, like the rework mixer
        part = order[i:i + 6]
        rng.shuffle(part)
        order[i:i + 6] = part
    for slot, g in enumerate(order):
        a = 2 * math.pi * slot / n - math.pi / 2
        h = 0.25 + 0.75 * abs(math.sin(g * 0.55) * math.cos(g * 0.17))
        r0, r1 = inner, inner + (outer - inner) * h
        draw.line([(cx + r0 * math.cos(a), cy + r0 * math.sin(a)), (cx + r1 * math.cos(a), cy + r1 * math.sin(a))],
                  fill=COLOURS[(g // 6) % len(COLOURS)], width=max(int(4.2 * inner / n), 3))


def card(size, path, title):
    w, h = size[0] * 3, size[1] * 3
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    rng = random.Random(7)
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", int(h * 0.085 if title else h * 0.2))
    except OSError:
        font = ImageFont.load_default()
    if title:
        grains(d, h * 0.5, h * 0.5, h * 0.2, h * 0.43, 72, rng)
        d.text((h * 0.99, h * 0.35), "grainneukeln", font=font, fill=(240, 240, 248))
        d.text((h * 0.99, h * 0.50), "sound and video,\ncut into new rhythms", font=font.font_variant(size=int(h * 0.055)),
               fill=(170, 170, 195), spacing=int(h * 0.02))
    else:
        grains(d, w / 2, h / 2, w * 0.2, w * 0.42, 72, rng)
        d.text((w / 2, h / 2), "gk", font=font, fill=(240, 240, 248), anchor="mm")
    img.resize(size, Image.LANCZOS).save(path, quality=93)


card((640, 640), "avatar.jpg", False)
card((640, 360), "card.jpg", True)
