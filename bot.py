#!/usr/bin/env python3
"""Public Telegram bot around gk: send audio, video or a YouTube/SoundCloud link, get a mix back.

Files beside this script: token (from @BotFather) and gk (binary). Anyone may use it, in private chats only.
Nothing is stored: files live in a temporary directory for one job, the queue is in memory, and no user ids,
names, links or captions are logged. Stdlib only; shells out to gk, ffmpeg, ffprobe, yt-dlp and curl.
One job at a time. A button press needs no saved state: the bot replies to your message, and Telegram hands
that message back with the press.
"""
import json, queue, random, re, shlex, subprocess, sys, tempfile, threading, time, urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
MAX_SECONDS, MAX_VIDEO_SECONDS = 600, 300
QUEUE_MAX, PER_CHAT_MAX = 20, 2
IN_LIMIT, OUT_LIMIT = 20_000_000, 49_000_000  # cloud Bot API limits
HOSTS = ("youtube.com", "youtu.be", "soundcloud.com")
HELP = ("I grind sound into new rhythms (granular remixing with gk).\n\n"
        "Send audio, a voice note, a video, or a YouTube / SoundCloud link, then pick a style button.\n"
        "Limits: 10 minutes of audio, 5 of video, 20 MB per uploaded file. One job runs at a time.\n\n"
        "Or write your own amc line as the caption, for example:\n"
        "amc l /2 ss 0.9\namc m q pat bembe snap\namc m poly pr 4;3\namc m lib sim lk 6\n"
        "Add seed 42 to repeat a result, or the word audio to skip video.\n"
        "Video follows the cuts in the default mode only (not m q, poly or lib).\n\n"
        "Nothing you send is kept. Code: github.com/genaforvena/grainneukeln")
PRESETS = {  # button id -> (label, amc line, audio only)
    "rw": ("Rework", [], False),
    "hs": ("Half and slow", ["l", "/2", "ss", "0.9", "s", "0.85"], False),
    "tr": ("Tresillo", ["m", "q", "ek", "3", "en", "8", "snap"], True),
    "bm": ("Bembe", ["m", "q", "pat", "bembe", "snap"], True),
    "py": ("4 against 3", ["m", "poly", "pr", "4;3"], True),
    "ls": ("Hypnotic", ["m", "lib", "sim", "lk", "6"], True),
    "lc": ("Glitch", ["m", "lib", "con", "lk", "8"], True),
    "au": ("Rework, audio only", [], True),
}
AMC_WORD = re.compile(r"-?[A-Za-z0-9.,:;*/+|{}@_x!]+(-[A-Za-z0-9.,:;*/+|{}@_x!]+)*")
FORMATS = {"ogg", "mp3", "wav", "flac", "aac", "aiff", "caf", "amr", "mov", "matroska", "avi", "mpegts", "mpeg"}
SAFE_IN = ["-protocol_whitelist", "file,pipe"]


def keyboard():
    ids = list(PRESETS)
    rows = [[{"text": PRESETS[i][0], "callback_data": i} for i in ids[n:n + 2]] for n in range(0, len(ids), 2)]
    return json.dumps({"inline_keyboard": rows})




class Refused(Exception):
    """A message safe to show the user."""


def run(cmd, timeout=600):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        tail = (p.stderr or p.stdout).strip().splitlines()[-3:]
        raise Refused(f"{Path(str(cmd[0])).name} failed:\n" + "\n".join(tail)[:700])
    return p.stdout


def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", *SAFE_IN, "-show_entries",
                          "format=duration,format_name:stream=codec_type:stream_disposition=attached_pic",
                          "-of", "json", path], timeout=60))
    if not FORMATS & set(out.get("format", {}).get("format_name", "").split(",")):
        raise Refused("That file type is not supported.")
    video = any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
                for s in out.get("streams", []))
    return float(out["format"].get("duration", 0)), video


def parse_request(text):
    """Return (link or None, amc tokens, audio_only)."""
    link = None
    m = re.search(r"https?://\S+", text)
    if m:
        link = m.group(0)
        parts = urllib.parse.urlsplit(link)
        host = (parts.hostname or "").lower()
        if parts.netloc.lower() != host or not any(host == h or host.endswith("." + h) for h in HOSTS):
            raise Refused("Only YouTube and SoundCloud links for now.")
        text = text.replace(link, " ")
    words = shlex.split(text)
    audio_only = "audio" in words
    amc = words[words.index("amc") + 1:] if "amc" in words else []
    amc = [w for w in amc if w != "audio"]
    if len(amc) > 30 or not all(len(w) <= 60 and AMC_WORD.fullmatch(w) for w in amc):
        raise Refused("That amc line has something I do not accept (series lines in [] are off too). /help")
    return link, amc, audio_only


def fetch_link(link, work, audio_only):
    fmt = "bestaudio/best" if audio_only or "soundcloud" in link else "bv*[height<=720]+ba/b[height<=720]/best"
    limit = MAX_SECONDS if audio_only or "soundcloud" in link else MAX_VIDEO_SECONDS
    run(["yt-dlp", "--ignore-config", "--no-cache-dir", "--no-playlist", "--playlist-items", "1",
         "--use-extractors", "youtube.*,soundcloud.*", "--match-filters", f"duration<={limit} & !is_live",
         "--max-filesize", "200M", "-f", fmt, "-o", work / "src.%(ext)s", "--", link])
    got = [p for p in work.glob("src.*") if p.suffix != ".part"]
    if not got:
        raise Refused("Nothing was downloaded: is it too long (10 min audio, 5 min video), live, or a playlist?")
    return got[0]


def grain_cuts(log):
    """gk's grain log (window start_ms length_ms) -> one (start_s, length_s) per window, in output order."""
    cuts = {}
    for line in log.read_text().splitlines():
        window, start, length = line.split()[:3]
        cuts.setdefault(int(window), (float(start) / 1000, float(length) / 1000))
    return [cuts[k] for k in sorted(cuts)]


def cut_video(src, cuts, mix, out, work):
    """Cut the picture the way the audio was cut, then stretch it to the mix's length (covers s / ss)."""
    base = work / "base.mp4"
    run(["ffmpeg", "-v", "error", "-y", *SAFE_IN, "-i", src, "-an", "-vf",
         "scale='min(720,iw)':-2,fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
         "-g", "15", base])
    # frame-accurate trim of every grain in one filter graph
    n = len(cuts)
    graph = [f"[0:v]split={n}" + "".join(f"[s{i}]" for i in range(n))]
    for i, (start, length) in enumerate(cuts):
        graph.append(f"[s{i}]trim=start={start:.3f}:duration={length:.3f},setpts=PTS-STARTPTS[v{i}]")
    stretch = probe(mix)[0] / max(sum(c[1] for c in cuts), 0.001)
    graph.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0,setpts=PTS*{stretch:.6f},fps=30[v]")
    script = work / "graph.txt"
    script.write_text(";\n".join(graph))
    run(["ffmpeg", "-v", "error", "-y", "-i", base, "-i", mix, "-filter_complex_script", script,
         "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
         "-maxrate", "1200k", "-bufsize", "2400k", "-c:a", "aac", "-b:a", "160k", "-shortest",
         "-movflags", "+faststart", out], timeout=1800)


def make_mix(src, amc, want_video, as_voice, work):
    """Return (result path, kind, caption)."""
    duration, has_video = probe(src)
    if duration > MAX_SECONDS:
        raise Refused("Longer than 10 minutes.")
    wav = work / "in.wav"
    run(["ffmpeg", "-v", "error", "-y", *SAFE_IN, "-i", src, "-vn", "-t", MAX_SECONDS, "-ar", "44100", wav])
    if "seed" not in amc:
        amc = amc + ["seed", str(random.randrange(1, 100000))]
    log, outdir = work / "grains.txt", work / "out"
    run([HERE / "gk", "--dump-grains", log, wav, outdir, "amc", *amc], timeout=420)
    mixes = sorted(outdir.rglob("*.wav"))
    if not mixes:
        raise Refused("gk wrote no mix (series lines are not supported here).")
    mix, caption = mixes[0], "amc " + " ".join(amc)
    if want_video and has_video and duration > MAX_VIDEO_SECONDS:
        caption += "\n(video over 5 minutes: audio only)"
    elif want_video and has_video:
        if log.exists() and log.stat().st_size:
            out = work / "mix.mp4"
            cut_video(src, grain_cuts(log), mix, out, work)
            return out, "video", caption
        caption += "\n(this mode has no video cuts yet: audio only)"
    out = work / ("mix.ogg" if as_voice else "mix.mp3")
    codec = ["-c:a", "libopus", "-b:a", "96k"] if as_voice else ["-c:a", "libmp3lame", "-b:a", "192k"]
    run(["ffmpeg", "-v", "error", "-y", "-i", mix, *codec, out])
    return out, "voice" if as_voice else "audio", caption


class Bot:
    def __init__(self):
        self.token = (HERE / "token").read_text().strip()
        self.jobs = queue.Queue()
        self.waiting = {}  # chat id -> jobs queued or running; memory only
        self.lock = threading.Lock()

    def api(self, method, fields=None, upload=None, timeout=120):
        # The token goes to curl on stdin, so it never shows in the process list.
        cmd = ["curl", "-sS", "--max-time", str(timeout), "-K", "-"]
        for key, value in (fields or {}).items():
            cmd += ["--form-string", f"{key}={value}"]
        if upload:
            cmd += ["-F", f"{upload[0]}=@{upload[1]}"]
        url = f'url = "https://api.telegram.org/bot{self.token}/{method}"\n'
        p = subprocess.run(cmd, input=url, capture_output=True, text=True)
        reply = json.loads(p.stdout or "{}")
        if not reply.get("ok"):
            raise Refused(f"Telegram {method}: {reply.get('description') or 'no answer'}")
        return reply["result"]

    def say(self, chat, text, reply_to=None, buttons=False):
        fields = {"chat_id": chat, "text": text[:3900], "allow_sending_without_reply": "true"}
        if reply_to:
            fields["reply_to_message_id"] = reply_to
        if buttons:
            fields["reply_markup"] = keyboard()
        return self.api("sendMessage", fields)

    def fetch_file(self, meta, work):
        if meta.get("file_size", 0) > IN_LIMIT:
            raise Refused("Telegram lets a bot receive only 20 MB. Send a link or a smaller file.")
        path = self.api("getFile", {"file_id": meta["file_id"]})["file_path"]
        dest = work / "src.bin"
        url = f'url = "https://api.telegram.org/file/bot{self.token}/{path}"\n'
        p = subprocess.run(["curl", "-sSf", "--max-time", "300", "-o", str(dest), "-K", "-"],
                           input=url, capture_output=True, text=True)
        if p.returncode:
            raise Refused("Could not fetch the file from Telegram.")
        return dest

    @staticmethod
    def source_of(msg):
        text = msg.get("text") or msg.get("caption") or ""
        kind = next((k for k in ("voice", "audio", "video", "video_note", "document") if k in msg), None)
        return kind, text

    def on_message(self, msg):
        chat = msg.get("chat", {})
        if chat.get("type") != "private":
            return
        kind, text = self.source_of(msg)
        if text.startswith("/"):
            self.say(chat["id"], HELP)
            return
        link, amc, audio_only = parse_request(text)
        if not kind and not link:
            self.say(chat["id"], HELP)
        elif "amc" in text.split():
            self.enqueue(chat["id"], msg, amc, audio_only)
        else:
            self.say(chat["id"], "Pick a style:", reply_to=msg["message_id"], buttons=True)

    def on_button(self, press):
        self.api("answerCallbackQuery", {"callback_query_id": press["id"]})
        shown = press.get("message", {})
        original, preset = shown.get("reply_to_message"), PRESETS.get(press.get("data"))
        chat = shown.get("chat", {})
        if chat.get("type") != "private" or not preset:
            return
        if not original:
            self.say(chat["id"], "I no longer see the original message. Please send it again.")
            return
        self.enqueue(chat["id"], original, list(preset[1]), preset[2])

    def enqueue(self, chat, msg, amc, audio_only):
        with self.lock:
            mine, total = self.waiting.get(chat, 0), sum(self.waiting.values())
            if mine < PER_CHAT_MAX and total < QUEUE_MAX:
                self.waiting[chat] = mine + 1
                self.jobs.put((chat, msg, amc, audio_only))
        if mine >= PER_CHAT_MAX:
            self.say(chat, "You already have two jobs waiting. Try again when one is done.")
        elif total >= QUEUE_MAX:
            self.say(chat, "The queue is full. Please try again later.")
        else:
            self.say(chat, f"Queued, {total} ahead of you." if total else "Working on it…")

    def work(self, chat, msg, amc, audio_only):
        kind, text = self.source_of(msg)
        link = parse_request(text)[0] if not kind else None
        with tempfile.TemporaryDirectory(prefix="gkbot-") as tmp:
            work = Path(tmp)
            src = self.fetch_file(msg[kind], work) if kind else fetch_link(link, work, audio_only)
            out, as_kind, caption = make_mix(src, amc, not audio_only, kind == "voice", work)
            if out.stat().st_size > OUT_LIMIT:
                raise Refused("The result is over Telegram's 50 MB limit.")
            self.api("send" + as_kind.capitalize(),
                     {"chat_id": chat, "caption": caption[:1000], "reply_to_message_id": msg["message_id"],
                      "allow_sending_without_reply": "true", "reply_markup": keyboard()},
                     (as_kind, out), timeout=600)

    def report(self, chat, error):
        print(f"job error: {type(error).__name__}", file=sys.stderr, flush=True)  # no user content in logs
        try:
            self.say(chat, str(error) if isinstance(error, Refused) else "That one failed. Try another file or style.")
        except Exception:
            pass

    def worker(self):
        while True:
            chat, msg, amc, audio_only = self.jobs.get()
            try:
                self.work(chat, msg, amc, audio_only)
            except Exception as e:  # one bad job must not stop the bot
                self.report(chat, e)
            finally:
                with self.lock:
                    self.waiting[chat] -= 1
                    if not self.waiting[chat]:
                        del self.waiting[chat]

    def serve(self):
        self.api("setMyCommands", {"commands": json.dumps([{"command": "help", "description": "how to use"}])})
        threading.Thread(target=self.worker, daemon=True).start()
        offset = 0
        while True:
            try:
                updates = self.api("getUpdates", {"offset": offset, "timeout": 50,
                                                  "allowed_updates": '["message","callback_query"]'}, timeout=70)
            except (Refused, json.JSONDecodeError) as e:
                print(f"poll error: {type(e).__name__}", file=sys.stderr, flush=True)
                time.sleep(10)
                continue
            for u in updates:
                offset = u["update_id"] + 1
                press, msg = u.get("callback_query"), u.get("message")
                try:
                    if press:
                        self.on_button(press)
                    elif msg:
                        self.on_message(msg)
                except Exception as e:
                    source = (press or {}).get("message") or msg or {}
                    self.report(source.get("chat", {}).get("id"), e)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--local"]:  # test without Telegram: bot.py --local FILE_OR_LINK_TEXT OUTDIR
        text, outdir = sys.argv[2], Path(sys.argv[3])
        outdir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gkbot-") as tmp:
            first, _, rest = text.partition(" ")
            if Path(first).is_file():
                link, amc, audio_only = parse_request(rest)
                src = Path(first)
            else:
                link, amc, audio_only = parse_request(text)
                src = fetch_link(link, Path(tmp), audio_only)
            out, kind, caption = make_mix(src, amc, not audio_only, False, Path(tmp))
            dest = outdir / out.name
            dest.write_bytes(out.read_bytes())
            print(kind, dest, dest.stat().st_size, "|", caption)
    else:
        Bot().serve()
