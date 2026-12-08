"""Cut the picture the way the sound was cut, frame by frame, with flat memory use.

The source is unpacked once into small JPEG frames; every output frame is then picked from the edit list and
piped to ffmpeg. That handles any jump or reversal, which a trim/concat filter graph cannot do cheaply.
"""
import subprocess

FPS, WIDTH = 24, 640


def timeline_from_grains(text):
    """rw: gk's grain log (window start_ms length_ms): one grain per window, played back to back."""
    cuts = {}
    for line in text.splitlines():
        window, start, length = line.split()[:3]
        cuts.setdefault(int(window), (int(start), int(length)))
    out, at = [], 0
    for window in sorted(cuts):
        start, length = cuts[window]
        out.append((at, start, length, False))
        at += length
    return out, at


def timeline_from_edits(text):
    """q, poly, lib: gk's edit list (place_ms source_ms reversed); each cut lasts until the next one."""
    rows = []
    for line in text.splitlines():
        place, start, reverse = (int(x) for x in line.split()[:3])
        if not rows or place - rows[-1][0] >= 80:  # layered or very close hits share one picture cut
            rows.append((place, start, reverse == 1))
    gaps = sorted(b[0] - a[0] for a, b in zip(rows, rows[1:]))
    last = gaps[len(gaps) // 2] if gaps else 1000
    out = [(p, s, (rows[i + 1][0] if i + 1 < len(rows) else p + last) - p, r) for i, (p, s, r) in enumerate(rows)]
    return out, rows[-1][0] + last if rows else 0


def render(src, timeline, total_ms, mix, mix_seconds, out, work, max_seconds, run, safe_in):
    frames = work / "frames"
    frames.mkdir()
    run(["ffmpeg", "-v", "error", "-y", *safe_in, "-i", src, "-t", max_seconds, "-an", "-vf",
         f"fps={FPS},scale='min({WIDTH},iw)':-2", "-q:v", "6", frames / "%06d.jpg"])
    count = len(list(frames.iterdir()))
    if not count or not timeline or total_ms <= 0:
        raise ValueError("no picture to cut")
    stretch = mix_seconds * 1000 / total_ms  # whole-mix speed (s, ss) changes the clock
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
           "-i", str(mix), "-map", "0:v", "-map", "1:a", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", "1100k", "-bufsize", "2200k",
           "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", str(out)]
    encoder = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    at = 0
    try:
        for n in range(int(mix_seconds * FPS)):
            t = n * 1000 / FPS / stretch
            while at + 1 < len(timeline) and timeline[at + 1][0] <= t:
                at += 1
            place, start, length, reverse = timeline[at]
            offset = min(max(t - place, 0), length)
            moment = start + (length - offset if reverse else offset)
            index = min(max(int(moment * FPS / 1000), 0), count - 1) + 1
            encoder.stdin.write((frames / f"{index:06d}.jpg").read_bytes())
        encoder.stdin.close()
        if encoder.wait(timeout=600):
            raise ValueError("video encoding failed")
    finally:
        if encoder.poll() is None:
            encoder.kill()
