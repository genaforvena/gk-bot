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
        parts = line.split()[:3]
        if len(parts) < 3:
            continue
        window, start, length = (int(round(float(x))) for x in parts)
        cuts.setdefault(window, (start, length))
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
        cols = line.split()[:3]
        if len(cols) < 3:
            continue
        place, start, reverse = (int(round(float(x))) for x in cols)
        if not rows or place - rows[-1][0] >= 80:  # layered or very close hits share one picture cut
            rows.append((place, start, reverse == 1))
    gaps = sorted(b[0] - a[0] for a, b in zip(rows, rows[1:]))
    last = gaps[len(gaps) // 2] if gaps else 1000
    out = [(p, s, (rows[i + 1][0] if i + 1 < len(rows) else p + last) - p, r) for i, (p, s, r) in enumerate(rows)]
    return out, rows[-1][0] + last if rows else 0


TARGET_BYTES = 40_000_000  # video with its sound: well under Telegram's 50 MB (bot.OUT_LIMIT is 49 MB)
AUDIO_KBPS = 160


def video_maxrate_k(seconds):
    """The x264 maxrate in kbit/s that keeps `seconds` of video (at this maxrate) plus its AAC sound under TARGET_BYTES.

    Short clips keep the 1100 kbit/s ceiling; a 5-minute worst case (high motion) gets about 900 kbit/s, so the file
    is about 40 MB instead of about 47.7 MB. Never below 300 kbit/s.
    """
    if seconds <= 0:
        return 1100
    kbps = (TARGET_BYTES * 8 / seconds - AUDIO_KBPS * 1000) / 1000
    return int(max(300, min(1100, kbps)))


def frame_cuts(timeline, mix_seconds):
    """Yield (start, length, reverse, offset) for each output frame.

    The edit list's place_ms is output time already (gk applies stretch to the edit list before
    logging it), so frame n sits at n/FPS exactly; only the frame count follows the mix length.
    """
    at = 0
    for n in range(int(mix_seconds * FPS)):
        t = n * 1000 / FPS
        while at + 1 < len(timeline) and timeline[at + 1][0] <= t:
            at += 1
        place, start, length, reverse = timeline[at]
        yield start, length, reverse, min(max(t - place, 0), length)


def render(src, timeline, total_ms, mix, mix_seconds, out, work, max_seconds, run, safe_in):
    frames = work / "frames"
    frames.mkdir()
    run(["ffmpeg", "-v", "error", "-y", *safe_in, "-i", src, "-t", max_seconds, "-an", "-vf",
         f"fps={FPS},scale='min({WIDTH},iw)':-2", "-q:v", "6", frames / "%06d.jpg"])
    count = len(list(frames.iterdir()))
    if not count or not timeline or total_ms <= 0:
        raise ValueError("no picture to cut")
    maxrate = video_maxrate_k(mix_seconds)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
           "-i", str(mix), "-map", "0:v", "-map", "1:a", "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-maxrate", f"{maxrate}k", "-bufsize", f"{2 * maxrate}k",
           "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k", "-movflags", "+faststart", "-shortest", str(out)]
    encoder = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for start, length, reverse, offset in frame_cuts(timeline, mix_seconds):
            moment = start + (length - offset if reverse else offset)
            index = min(max(int(moment * FPS / 1000), 0), count - 1) + 1
            encoder.stdin.write((frames / f"{index:06d}.jpg").read_bytes())
        encoder.stdin.close()
        if encoder.wait(timeout=600):
            raise ValueError("video encoding failed")
    finally:
        if encoder.poll() is None:
            encoder.kill()
