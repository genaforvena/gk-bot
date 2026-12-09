#!/usr/bin/env python3
"""Public Telegram bot around gk: send audio, video or a YouTube/SoundCloud link, get a mix back.

Files beside this script: token (from @BotFather) and gk (binary). Anyone may use it, in private chats only.
Nothing is written down: job files live in a temporary directory, the queue and each chat's last source (for
typed commands, one hour) live in memory only, and no user ids, links or captions are logged. Stdlib only;
shells out to gk, ffmpeg, ffprobe, yt-dlp and curl. One job at a time.
"""
import json, queue, random, re, subprocess, sys, tempfile, threading, time, urllib.parse
from pathlib import Path

import commands
import video

HERE = Path(__file__).resolve().parent
ACCEPT_SECONDS, AUDIO_SECONDS, VIDEO_SECONDS = 25 * 60, 10 * 60, 5 * 60  # longer sources are trimmed
QUEUE_MAX, PER_CHAT_MAX, REMEMBER_SECONDS = 20, 2, 3600
IN_LIMIT, OUT_LIMIT = 20_000_000, 49_000_000  # cloud Bot API limits
HOSTS = ("youtube.com", "youtu.be", "soundcloud.com")
FORMATS = {"ogg", "mp3", "wav", "flac", "aac", "aiff", "caf", "amr", "mov", "matroska", "avi", "mpegts", "mpeg"}
SAFE_IN = ["-protocol_whitelist", "file,pipe"]
STYLES = {  # button id -> (label, amc words)
    "rw": ("🔀 Rework", []),
    "hs": ("🐢 Half and slow", ["l", "/2", "ss", "0.9", "s", "0.85"]),
    "tr": ("🥁 Tresillo", ["m", "q", "pat", "tresillo", "snap"]),
    "bm": ("🔔 Bembe", ["m", "q", "pat", "bembe", "snap"]),
    "py": ("🌀 4 against 3", ["m", "poly", "pr", "4;3"]),
    "ls": ("🌊 Hypnotic", ["m", "lib", "sim", "lk", "6"]),
    "lc": ("⚡ Glitch", ["m", "lib", "con", "lk", "8"]),
    "rn": ("🎲 Surprise me", None),
}
WELCOME = ("👋 I cut sound into new rhythms, and video along with it.\n\n"
           "Send me:\n• an audio file or voice note\n• a video\n• a YouTube or SoundCloud link\n\n"
           "Then tap a style. That is all.\n\n/commands to steer it yourself · /help for limits")
HELP = ("How it works\n1. Send audio, a voice note, a video, or a YouTube / SoundCloud link.\n"
        "2. Tap a style, or type a command (/commands).\n"
        "3. Under every result: try another style, or 🔁 again for a new take.\n\n"
        "A video comes back as video; tap 🎧 to get sound only.\n\n"
        "Limits: sources up to 25 minutes. I use the first 5 minutes of a video and the first 10 of audio. "
        "Telegram lets me receive files up to 20 MB (links have no such limit). Two jobs per person, one at a time "
        "for everybody.\n\nPrivacy: your files are deleted after each job and nothing is logged about you. "
        "I remember your last source for an hour, in memory only.\nCode: github.com/genaforvena/grainneukeln")
GUIDE = ("Type words after sending something (or as its caption). Mix and match; anything I do not "
         "understand is skipped.\n\n"
         "Easy words\nslow · fast · reverse · chop · glitch · hypnotic · grid · polyrhythm\n"
         "Rhythm names: " + " · ".join(commands.PATTERNS[:12]) + " …\n\n"
         "Everywhere\ns 0.8  speed of the whole mix\nss 0.9  speed of each grain\nl /2  shorter grains (l *2 longer, "
         "l 300 = ms)\nrv 0.3  chance of playing backwards\nc 1,250;5000,15000  frequency bands\n\n"
         "Grid (m q)\npat bembe · pat x..x..x.\nek 5 en 8  five hits in eight\nsw 66  swing · snap · nofill\n\n"
         "Polyrhythm (m poly)\npr 5;4;3\n\nLibrary (m lib)\nsim calm · con jumpy · lk 8 groups\n\n"
         "Repeat a result\nseed 42\n\nExamples\nbembe slow\nm poly pr 7;4 ss 0.8\nchop reverse fast")


class Refused(Exception):
    """A message safe to show the user."""


def run(cmd, timeout=600):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise Refused(f"{Path(str(cmd[0])).name} could not handle this one.")
    return p.stdout


def probe(path):
    out = json.loads(run(["ffprobe", "-v", "error", *SAFE_IN, "-show_entries",
                          "format=duration,format_name:stream=codec_type,channels:stream_disposition=attached_pic",
                          "-of", "json", path], timeout=60))
    if not FORMATS & set(out.get("format", {}).get("format_name", "").split(",")):
        raise Refused("I cannot read that file type. Audio or video files work.")
    streams = out.get("streams", [])
    if not any(s["codec_type"] == "audio" for s in streams):
        raise Refused("There is no sound in that one, and I work from the sound.")
    picture = any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams)
    channels = max([int(s.get("channels") or 0) for s in streams if s["codec_type"] == "audio"] or [0])
    return float(out["format"].get("duration", 0)), picture, channels


def find_link(text):
    m = re.search(r"https?://\S+", text)
    if not m:
        return None
    parts = urllib.parse.urlsplit(m.group(0))
    host = (parts.hostname or "").lower()
    if parts.netloc.lower() != host or not any(host == h or host.endswith("." + h) for h in HOSTS):
        raise Refused("I only open YouTube and SoundCloud links. Or send the file itself.")
    return m.group(0)


def words_of(text):
    """The command part of a message: the text without its link."""
    return re.sub(r"https?://\S+", " ", text)


def wants_audio_only(text):
    return "audio" in words_of(text).lower().split()


def fetch_link(link, work, audio_only):
    sound = audio_only or "soundcloud" in link
    fmt = "bestaudio/best" if sound else "bv*[height<=480]+ba/b[height<=480]/best"
    cmd = ["yt-dlp", "--ignore-config", "--no-cache-dir", "--no-playlist", "--playlist-items", "1",
           "--use-extractors", "youtube.*,soundcloud.*", "--match-filters",
           f"duration<={ACCEPT_SECONDS} & !is_live", "--max-filesize", "300M", "-f", fmt, "-o", work / "src.%(ext)s"]
    run(cmd + ["--", link])
    got = [p for p in work.glob("src.*") if p.suffix != ".part"]
    if not got:
        raise Refused("I could not take that link: longer than 25 minutes, live, private or a playlist?")
    return got[0]


def make_mix(src, words, mode, want_video, as_voice, work, status=lambda s: None):
    """Return (result path, kind, words used, notes)."""
    duration, has_video, channels = probe(src)
    if duration > ACCEPT_SECONDS + 5:
        raise Refused("That is longer than 25 minutes. Send something shorter.")
    picture = want_video and has_video
    limit = VIDEO_SECONDS if picture else AUDIO_SECONDS
    notes = [f"used the first {limit // 60} minutes"] if duration > limit + 1 else []
    wav = work / "in.wav"
    # gk's MP3 export is mono or stereo only (LAME), so a 5.1 or other multichannel source is mixed to stereo.
    downmix = ["-ac", "2"] if channels > 2 else []
    run(["ffmpeg", "-v", "error", "-y", *SAFE_IN, "-i", src, "-vn", "-t", limit, "-ar", "44100", *downmix, wav])
    if "seed" not in words:
        words = words + ["seed", str(random.randrange(1, 100000))]
    grains, outdir = work / "grains.txt", work / "out"
    status("🎛 Mixing…")
    # Forgive: if gk still refuses the line, keep only the style, and failing that rework it plainly.
    attempts = [words] + ([["m", mode, "seed", words[-1]]] if mode != "rw" else []) + [["seed", words[-1]]]
    for attempt in attempts:
        try:
            run([HERE / "gk", "--dump-grains", grains, wav, outdir, "amc", *attempt], timeout=420)
        except (Refused, subprocess.TimeoutExpired):
            continue
        if list(outdir.rglob("*.wav")):
            break
    else:
        raise Refused("I could not make a mix from this one. Try another file.")
    if attempt != words:
        notes.append("some of the command did not work here, so I simplified it")
    mix = sorted(outdir.rglob("*.wav"))[0]
    if picture:
        status("🎬 Cutting the video…")
        try:
            grid = attempt[:1] == ["m"] and attempt[1] != "rw"  # the log's columns depend on the style
            read_log = video.timeline_from_edits if grid else video.timeline_from_grains
            timeline, total = read_log(grains.read_text())
            out = work / "mix.mp4"
            video.render(src, timeline, total, mix, probe_length(mix), out, work, limit, run, SAFE_IN)
            if out.stat().st_size <= OUT_LIMIT:
                return out, "video", attempt, notes
            notes.append("the video was too big for Telegram, so here is the sound")
        except (Refused, ValueError, OSError):
            notes.append("the video did not work, so here is the sound")
    out = work / ("mix.ogg" if as_voice else "mix.mp3")
    codec = ["-c:a", "libopus", "-b:a", "96k"] if as_voice else ["-c:a", "libmp3lame", "-b:a", "192k"]
    run(["ffmpeg", "-v", "error", "-y", "-i", mix, *codec, out])
    return out, "voice" if as_voice else "audio", attempt, notes


def probe_length(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).strip())


def style_name(words):
    plain = [w for i, w in enumerate(words) if w != "seed" and (i == 0 or words[i - 1] != "seed")]
    return next((label for label, w in STYLES.values() if w == plain), "🎚 Your command")


def surprise():
    mode = random.choice(["q", "poly", "lib", "rw"])
    if mode == "q":
        words = ["m", "q", "pat", random.choice(commands.PATTERNS), "snap"]
    elif mode == "poly":
        words = ["m", "poly", "pr", random.choice(["5;4", "7;4", "3;2", "5;4;3", "7;5"])]
    elif mode == "lib":
        words = ["m", "lib", random.choice(["sim", "con"]), "lk", str(random.randrange(4, 12))]
    else:
        words = ["l", random.choice(["/2", "/4", "*2"]), "rv", random.choice(["0", "0.25", "0.5"])]
    return words + (["s", random.choice(["0.85", "1.15"])] if random.random() < 0.3 else [])


def keyboard(result_kind=None):
    ids = list(STYLES)
    rows = [[{"text": STYLES[i][0], "callback_data": i} for i in ids[n:n + 2]] for n in range(0, len(ids), 2)]
    if result_kind:
        rows.insert(0, [{"text": "🔁 Again, new take", "callback_data": "ag"}])
    rows.append([{"text": "🎧 Sound only", "callback_data": "au"}, {"text": "📖 Commands", "callback_data": "cm"}])
    return json.dumps({"inline_keyboard": rows})


class Bot:
    def __init__(self):
        self.token = (HERE / "token").read_text().strip()
        self.jobs = queue.Queue()
        self.waiting = {}  # chat id -> jobs queued or running; memory only
        self.last = {}  # chat id -> (time, message with the source); memory only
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

    def say(self, chat, text, reply_to=None, markup=None):
        fields = {"chat_id": chat, "text": text[:3900], "allow_sending_without_reply": "true",
                  "disable_web_page_preview": "true"}
        if reply_to:
            fields["reply_to_message_id"] = reply_to
        if markup:
            fields["reply_markup"] = markup
        return self.api("sendMessage", fields)

    def quietly(self, method, fields):
        try:
            self.api(method, fields)
        except Exception:
            pass

    def fetch_file(self, meta, work):
        if meta.get("file_size", 0) > IN_LIMIT:
            raise Refused("Telegram only lets me receive files up to 20 MB. Trim it, or send a link.")
        path = self.api("getFile", {"file_id": meta["file_id"]})["file_path"]
        dest = work / "src.bin"
        url = f'url = "https://api.telegram.org/file/bot{self.token}/{path}"\n'
        p = subprocess.run(["curl", "-sSf", "--max-time", "300", "-o", str(dest), "-K", "-"],
                           input=url, capture_output=True, text=True)
        if p.returncode:
            raise Refused("I could not fetch the file from Telegram. Please send it again.")
        return dest

    @staticmethod
    def source_of(msg):
        """(file kind or None, link or None) of a message."""
        kind = next((k for k in ("voice", "audio", "video", "video_note", "animation", "document") if k in msg), None)
        return kind, None if kind else find_link(msg.get("text") or msg.get("caption") or "")

    def remembered(self, chat):
        with self.lock:
            now = time.time()
            for key in [k for k, (at, _) in self.last.items() if now - at > REMEMBER_SECONDS]:
                del self.last[key]
            return self.last.get(chat, (0, None))[1]

    def on_message(self, msg):
        chat = msg.get("chat", {})
        if chat.get("type") != "private":
            return
        chat = chat["id"]
        text = msg.get("text") or msg.get("caption") or ""
        if text.startswith("/"):
            name = text.split()[0].split("@")[0].lower()
            if name in ("/commands", "/command"):
                self.say(chat, GUIDE)
            elif name == "/styles" and self.remembered(chat):
                self.say(chat, "Pick a style:", reply_to=self.remembered(chat)["message_id"], markup=keyboard())
            elif name != "/amc":
                self.say(chat, HELP if name == "/help" else WELCOME)
            if name != "/amc":
                return
        kind, link = self.source_of(msg)
        words, dropped, mode = commands.read(words_of(text).replace("/amc", " "))
        if kind or link:
            with self.lock:
                self.last[chat] = (time.time(), msg)
            if words or "amc" in text.lower().split():
                self.enqueue(chat, msg, words, mode, wants_audio_only(text), dropped)
            else:
                self.say(chat, "Got it. Pick a style, or just type a command:", reply_to=msg["message_id"],
                         markup=keyboard())
            return
        replied = msg.get("reply_to_message")
        source = replied if replied and any(self.source_of(replied)) else self.remembered(chat)
        if words or wants_audio_only(text):
            if source:
                self.enqueue(chat, source, words, mode, wants_audio_only(text), dropped)
            else:
                self.say(chat, "Nice command. Now send me the audio, video or link to use it on.")
        else:
            self.say(chat, "I did not understand that. Send audio, video or a link, or see /commands.")

    def on_button(self, press):
        self.quietly("answerCallbackQuery", {"callback_query_id": press["id"]})
        shown, data = press.get("message", {}), press.get("data")
        chat = shown.get("chat", {})
        if chat.get("type") != "private":
            return
        chat = chat["id"]
        if data == "cm":
            self.say(chat, GUIDE)
            return
        source = shown.get("reply_to_message") or self.remembered(chat)
        if not source:
            self.say(chat, "I no longer have that one. Please send it again.")
            return
        said = re.search(r"amc (.*)", shown.get("caption") or "")
        said = said.group(1) if said else ""
        if data != "au":  # "sound only" keeps the take; everything else gets a new seed
            said = re.sub(r"seed \d+", "", said)
        previous = commands.read(said)
        audio_only = False
        if data == "ag":
            words, mode = previous[0], previous[2]
            audio_only = "video" not in shown
        elif data == "au":
            words, mode, audio_only = previous[0], previous[2], True
        elif data == "rn":
            words, _, mode = commands.read(" ".join(surprise()))
        elif data in STYLES:
            words, _, mode = commands.read(" ".join(STYLES[data][1]))
        else:
            return
        self.enqueue(chat, source, words, mode, audio_only, [])

    def enqueue(self, chat, msg, words, mode, audio_only, dropped):
        with self.lock:
            mine, total = self.waiting.get(chat, 0), sum(self.waiting.values())
            accepted = mine < PER_CHAT_MAX and total < QUEUE_MAX
            if accepted:
                self.waiting[chat] = mine + 1
        if not accepted:
            self.say(chat, "You already have two in the queue. One moment." if mine >= PER_CHAT_MAX
                     else "I am very busy right now. Please try again in a few minutes.")
            return
        note = f"\nSkipping what I do not know: {' '.join(dropped)[:200]} (/commands)" if dropped else ""
        waiting = f"⏳ In the queue, {total} ahead of you." if total else "⏳ Starting…"
        status = self.say(chat, waiting + note)["message_id"]
        self.jobs.put((chat, msg, words, mode, audio_only, dropped, status))

    def work(self, chat, msg, words, mode, audio_only, dropped, status_id):
        def status(text):
            self.quietly("editMessageText", {"chat_id": chat, "message_id": status_id, "text": text})

        kind, link = self.source_of(msg)
        with tempfile.TemporaryDirectory(prefix="gkbot-") as tmp:
            work = Path(tmp)
            status("⬇️ Getting your file…" if kind else "⬇️ Downloading the link…")
            src = self.fetch_file(msg[kind], work) if kind else fetch_link(link, work, audio_only)
            out, as_kind, used, notes = make_mix(src, words, mode, not audio_only, kind == "voice", work, status)
            if out.stat().st_size > OUT_LIMIT:
                raise Refused("The result is bigger than Telegram allows. Try a shorter source.")
            caption = f"{style_name(used)}\namc {' '.join(used)}"
            if dropped:
                notes.append("skipped: " + " ".join(dropped)[:150])
            if notes:
                caption += "\n(" + "; ".join(notes) + ")"
            status("⬆️ Sending…")
            self.api("send" + as_kind.capitalize(),
                     {"chat_id": chat, "caption": caption[:1000], "reply_to_message_id": msg["message_id"],
                      "allow_sending_without_reply": "true", "reply_markup": keyboard(as_kind)},
                     (as_kind, out), timeout=600)
        self.quietly("deleteMessage", {"chat_id": chat, "message_id": status_id})

    def report(self, chat, error):
        print(f"job error: {type(error).__name__}", file=sys.stderr, flush=True)  # no user content in logs
        if chat:
            self.quietly("sendMessage", {"chat_id": chat, "text": "😕 " + (str(error) if isinstance(error, Refused)
                         else "That one failed. Try another file or style.")})

    def worker(self):
        while True:
            job = self.jobs.get()
            try:
                self.work(*job)
            except Exception as e:  # one bad job must not stop the bot
                self.report(job[0], e)
            finally:
                with self.lock:
                    self.waiting[job[0]] -= 1
                    if not self.waiting[job[0]]:
                        del self.waiting[job[0]]

    def introduce(self):
        menu = [("start", "what I do"), ("styles", "styles for your last file"), ("commands", "steer it yourself"),
                ("help", "limits and privacy")]
        self.quietly("setMyCommands", {"commands": json.dumps([{"command": c, "description": d} for c, d in menu])})
        self.quietly("setMyShortDescription", {"short_description":
                     "Cuts your audio or video into new rhythms. Send a file or a YouTube / SoundCloud link."})
        self.quietly("setMyDescription", {"description":
                     "I cut sound into new rhythms, and video along with it.\n\nSend me audio, a voice note, a video, "
                     "or a YouTube / SoundCloud link, then tap a style. Or type commands like: bembe slow, "
                     "chop reverse.\n\nFree, open source, and nothing you send is kept."})

    def serve(self):
        self.introduce()
        threading.Thread(target=self.worker, daemon=True).start()
        offset = 0
        while True:
            try:
                updates = self.api("getUpdates", {"offset": offset, "timeout": 50,
                                                  "allowed_updates": '["message","callback_query"]'}, timeout=70)
            except (Refused, json.JSONDecodeError) as e:
                # Only the Telegram error description (no user content), capped.
                detail = str(e)[:200] if isinstance(e, Refused) else ""
                print(f"poll error: {type(e).__name__} {detail}".rstrip(), file=sys.stderr, flush=True)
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
    if sys.argv[1:2] == ["--local"]:  # test without Telegram: bot.py --local "FILE_OR_LINK words" OUTDIR
        text, outdir = sys.argv[2], Path(sys.argv[3])
        outdir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gkbot-") as tmp:
            first, _, rest = text.partition(" ")
            link = None if Path(first).is_file() else find_link(text)
            said = words_of(rest if not link else text)
            words, dropped, mode = commands.read(said)
            audio_only = wants_audio_only(said)
            src = fetch_link(link, Path(tmp), audio_only) if link else Path(first)
            out, kind, used, notes = make_mix(src, words, mode, not audio_only, False, Path(tmp))
            dest = outdir / out.name
            dest.write_bytes(out.read_bytes())
            print(kind, dest.name, dest.stat().st_size, "| amc", " ".join(used), "| dropped", dropped, "|", notes)
    else:
        Bot().serve()
