#!/usr/bin/env python3
"""Public Telegram bot around gk: send audio, video or a YouTube/SoundCloud link, get a mix back.

Files beside this script: token (from @BotFather, never committed) and the gk binary. Anyone may use it, in private chats only.
Job files live in a temporary directory. The queue and each chat's last source (for typed commands,
one hour) live in memory. Each chat's last delivered output is cached briefly for a next pass. Durable state
is aggregate usage and explicit suggestions. Stdlib only; shells out to gk, ffmpeg, ffprobe, yt-dlp
and curl. One job at a time.
"""
import json, os, queue, random, re, shutil, sqlite3, subprocess, sys, tempfile, threading, time, urllib.parse
from pathlib import Path

from bot_data import BotData, DEFAULT_DIR, SUGGESTION_MAX
from current_file import CurrentFileStore
from output_cache import OutputCache
import commands
import strings
import suggestions
import video

HERE = Path(__file__).resolve().parent
ACCEPT_SECONDS, AUDIO_SECONDS, VIDEO_SECONDS = 25 * 60, 10 * 60, 5 * 60  # longer sources are trimmed
REMEMBER_SECONDS = 3600
# GK_BOT_API points at a local Telegram Bot API server (files up to 2 GB); without it the cloud limits apply.
API_BASE = os.environ.get("GK_BOT_API", "").rstrip("/")
IN_LIMIT, OUT_LIMIT = (200_000_000, 200_000_000) if API_BASE else (20_000_000, 49_000_000)
HOSTS = ("youtube.com", "youtu.be", "soundcloud.com")
FORMATS = {"ogg", "mp3", "wav", "w64", "flac", "aac", "aiff", "caf", "amr", "mov", "matroska", "avi", "mpegts", "mpeg"}
SAFE_IN = ["-protocol_whitelist", "file,pipe"]
STYLES = {  # button id -> script statements (labels: strings.TEXT["style_" + id])
    "rw": ["slice *1", "grid 2", "pick random"],
    "hs": ["slice /2", "grid 2", "speed 0.9", "stretch 0.85"],
    "tr": ["slice /8", "grid 1", "pat tresillo", "snap"],
    "bm": ["grid 1", "pat bembe", "snap"],
    "py": ["grid 1", "poly 4 against 3"],
    "ls": ["slice *2 env 50", "grid 2 fill", "pick random"],
    "lc": ["slice /2 env 36", "grid 1 fill", "pick random", "backwards 0.25 @ 50..100"],
    "rn": None,  # surprise: random script
}
SCRIPT_EDITS = {"backwards": "backwards 0.25", "stretch": "stretch 0.8"}
# Telegram caps copy_text at 256 characters; a script cut there loses the edit or mid-statement.
COPY_TEXT_LIMIT = 256


class CommandError(Exception):
    """A failed external command: its program name, last diagnostic line and stripped stderr lines."""

    def __init__(self, tool, detail="", lines=()):
        super().__init__(tool)
        self.tool, self.detail, self.lines = tool, detail, tuple(lines)


class Refused(Exception):
    """A message safe to show the user: a strings.TEXT key with its names, shown in the sender's language."""

    def __init__(self, key, **names):
        super().__init__(key)
        self.key, self.names = key, names

    def text(self, lang):
        return strings.t(lang, self.key, **self.names)


def run(cmd, timeout=600):
    return run_process(cmd, timeout).stdout


def run_process(cmd, timeout=600):
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        lines = [line.strip() for line in p.stderr.splitlines() if line.strip()]
        raise CommandError(Path(str(cmd[0])).name, lines[-1] if lines else "", lines)
    return p


def probe(path):
    try:
        out = json.loads(run(["ffprobe", "-v", "error", *SAFE_IN, "-show_entries",
                              "format=duration,format_name:stream=codec_type,channels:stream_disposition=attached_pic",
                              "-of", "json", path], timeout=60))
    except (ValueError, CommandError):
        raise Refused("unknown_type") from None
    if not FORMATS & set(out.get("format", {}).get("format_name", "").split(",")):
        raise Refused("unknown_type")
    streams = out.get("streams", [])
    if not any(s["codec_type"] == "audio" for s in streams):
        raise Refused("no_sound")
    picture = any(s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic") for s in streams)
    def _num(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
    channels = max([int(_num(s.get("channels"))) for s in streams if s.get("codec_type") == "audio"] or [0])
    return _num(out.get("format", {}).get("duration")), picture, channels


URL_RE = re.compile(r"https?://\S+")
# Punctuation a sentence or bracket adds after a pasted link; never part of a YouTube/SoundCloud
# URL, and yt-dlp rejects the link when it stays attached (`https://youtu.be/ID.` -> bad ID).
URL_TRAILING = ".,;:!?\"'»”’…"
URL_CLOSERS = {")": "(", "]": "[", "}": "{", ">": "<", "»": "«", "”": "\"", "’": "'"}


def trimmed_link(raw):
    """The link without a closing bracket/punctuation the sentence put after it."""
    link = raw
    while link:
        ch = link[-1]
        if ch in URL_TRAILING:
            link = link[:-1]
        elif ch in URL_CLOSERS and link.count(ch) > link.count(URL_CLOSERS[ch]):
            link = link[:-1]
        else:
            break
    return link


def _link_spans(text):
    """(start, end, url) for each link, also taking an enclosing <...>/(...)/quotes with it."""
    for m in URL_RE.finditer(text):
        start, end = m.span()
        raw = m.group(0)
        link = trimmed_link(raw)
        removed = raw[len(link):]
        if removed and start > 0:
            opener = URL_CLOSERS.get(removed[0])
            if opener and text[start - 1] == opener:
                start -= 1
        yield start, end, link


def find_link(text):
    for _, _, link in _link_spans(text):
        parts = urllib.parse.urlsplit(link)
        host = (parts.hostname or "").lower()
        if parts.netloc.lower() != host or not any(host == h or host.endswith("." + h) for h in HOSTS):
            raise Refused("only_links")
        return link
    return None


def words_of(text):
    """The command part of a message: the text without its link."""
    out, last = [], 0
    for start, end, _ in _link_spans(text):
        out.append(text[last:start])
        out.append(" ")
        last = end
    out.append(text[last:])
    return "".join(out)


def wants_audio_only(text):
    return "audio" in words_of(text).lower().split()


AUDIO_WORD = re.compile(r"(?<!\S)audio(?!\S)", re.IGNORECASE)


def without_audio_word(text):
    """The command text without its `audio` control word (`audio` asks for the sound only)."""
    return AUDIO_WORD.sub(" ", text)


def local_request(text):
    """Parse bot.py --local TEXT: its link (or first word as a file), script words, dropped words, mode, audio_only."""
    first, _, rest = text.partition(" ")
    link = None if Path(first).is_file() else find_link(text)
    said = words_of(rest if not link else text)
    command = without_audio_word(said)
    detect = commands.single_detect(command)
    if detect is not None:
        words = [f"detect:{detect[0]}:{detect[1]}"] if detect[0] else []
        dropped, mode = [], "detect"
    else:
        script = commands.script_words(command)
        if script:
            words, dropped, mode = script[0], script[1], "script"
        else:
            words, dropped, mode = commands.read_script(command)
    return first, link, words, dropped, mode, wants_audio_only(said)


LINK_ERRORS = (  # yt-dlp's own wording -> strings key; first match wins, never echoed to the user
    (("confirm you're not a bot", "confirm you are not a bot"), "link_blocked"),
    (("private video", "sign in to confirm your age", "members-only"), "link_private"),
    (("live event", "is live", "premieres in"), "link_live"),
    (("available in your country", "geo restrict", "blocked it in your country"), "link_region"),
    (("requested format is not available", "no video formats found"), "link_format"),
    (("video unavailable", "is unavailable", "does not exist", "removed by the uploader", "has been terminated"), "link_gone"),
)


def link_error_key(detail):
    """The strings key for a yt-dlp failure line: what the user can do next, never the link or the title."""
    low = detail.lower()
    for needles, key in LINK_ERRORS:
        if any(n in low for n in needles):
            return key
    return "link_failed"


def fetch_link(link, work, audio_only):
    sound = audio_only or "soundcloud" in link
    fmt = "bestaudio/best" if sound else "bv*[height<=480]+ba/b[height<=480]/best"
    cmd = ["yt-dlp", "--ignore-config", "--no-cache-dir", "--no-playlist", "--playlist-items", "1",
           "--use-extractors", "youtube.*,soundcloud.*", "--match-filters",
           f"duration<={ACCEPT_SECONDS} & !is_live", "--max-filesize", "300M"]
    if shutil.which("node"):
        cmd += ["--js-runtimes", "node"]
    cmd += ["-f", fmt, "-o", work / "src.%(ext)s"]
    try:
        run(cmd + ["--", link])
    except CommandError as e:
        raise Refused(link_error_key(e.detail)) from None
    got = [p for p in work.glob("src.*") if p.suffix != ".part"]
    if not got:
        raise Refused("link_failed")
    return got[0]


NOTE_LIMIT = 400


def clip_note(text):
    """Cap a gk note for a Telegram caption without cutting a word in half."""
    if len(text) <= NOTE_LIMIT:
        return text
    cut = text[:NOTE_LIMIT].rsplit(" ", 1)[0]
    return (cut or text[:NOTE_LIMIT]) + "…"


def gk_notes(stderr):
    """gk's dropped-statement notes (`note: ...` lines on stderr, own script words only), capped for a caption."""
    return [("gk_note", {"note": clip_note(line.strip()[5:].strip())}) for line in stderr.splitlines() if line.strip().startswith("note:")]


def gk_refusal(detail, stderr_lines=()):
    """A mix failure that keeps gk's own last diagnostic line (e.g. why a placement was refused).

    A failed run also carries gk's dropped-statement notes: they say which statement was
    dropped and why, so name them before the last line instead of hiding them (#2812).
    """
    # gk appends the --dump-grains path it could not write; that path is the bot's temp file, not the user's.
    reason = re.sub(r"\s*\(the grain log .*? was not written\)", "", detail)
    reason = reason.strip().replace("\r", " ").replace("\n", " ")
    notes = []
    for line in stderr_lines:
        line = line.strip()
        if line.startswith("note:"):
            note = clip_note(line[5:].strip())
            if note and note not in notes:
                notes.append(note)
    if notes:
        reason = "; ".join([*notes, reason] if reason else notes)
    reason = reason[:500]
    return Refused("no_mix_reason", reason=reason) if reason else Refused("no_mix")

def make_mix(src, words, mode, want_video, as_voice, work, status=lambda s: None):
    """Return (result path, kind, words used, notes)."""
    duration, has_video, channels = probe(src)
    if duration > ACCEPT_SECONDS + 5:
        raise Refused("too_long")
    picture = want_video and has_video
    limit = VIDEO_SECONDS if picture else AUDIO_SECONDS
    notes = [("used_first", {"minutes": limit // 60})] if duration > limit + 1 else []  # (strings key, names)
    wav = work / "in.wav"
    # gk's MP3 export is mono or stereo only (LAME), so a 5.1 or other multichannel source is mixed to stereo.
    downmix = ["-ac", "2"] if channels > 2 else []
    try:
        run(["ffmpeg", "-v", "error", "-y", *SAFE_IN, "-i", src, "-vn", "-t", limit, "-ar", "44100", *downmix, wav])
    except CommandError:
        raise Refused("unknown_type") from None
    grains, outdir = work / "grains.txt", work / "out"
    status("mixing")
    outdir.mkdir()
    if mode == "lib":
        # `gk lib` is a separate tool (docs/language.md); its log feeds the same video timeline.
        if "--seed" not in words:
            words = ["--seed", str(random.randrange(1, 100000)), *words]
        mix = outdir / "lib.wav"
        gk_cmd = [HERE / "gk", "lib", wav, mix, "--dump-grains", grains, *words]
    else:
        words = list(commands.fill_grids(words))
        if not any(w.split()[0].lower() == "seed" for w in words):
            seeded = [f"seed {random.randrange(1, 100000)}", *words]
            if fits_script_menu(seeded):
                words = seeded
        mix = outdir / "script.wav"
        gk_cmd = [HERE / "gk", "-e", " | ".join(words), wav, mix, "--dump-grains", grains]
    try:
        gk_run = run_process(gk_cmd, timeout=420)
    except CommandError as e:
        raise gk_refusal(e.detail, e.lines) from None
    except (Refused, subprocess.TimeoutExpired):
        raise Refused("no_mix") from None
    notes.extend(gk_notes(gk_run.stderr))
    if not mix.exists():
        lines = [line.strip() for line in gk_run.stderr.splitlines() if line.strip()]
        raise gk_refusal(lines[-1] if lines else "", lines)
    if picture:
        status("cutting_video")
        try:
            timeline, total = video.timeline_from_edits(grains.read_text())
            out = work / "mix.mp4"
            video.render(src, timeline, total, mix, probe_length(mix), out, work, limit, run, SAFE_IN)
            if out.stat().st_size <= OUT_LIMIT:
                return out, "video", words, notes
            notes.append(("video_too_big", {}))
        except (Refused, CommandError, ValueError, OSError):
            notes.append(("video_failed", {}))
    out = work / ("mix.ogg" if as_voice else "mix.mp3")
    codec = ["-c:a", "libopus", "-b:a", "96k"] if as_voice else ["-c:a", "libmp3lame", "-b:a", "192k"]
    try:
        run(["ffmpeg", "-v", "error", "-y", "-i", mix, *codec, out])
    except CommandError:
        raise Refused("no_mix") from None
    return out, "voice" if as_voice else "audio", words, notes


def probe_length(path):
    try:
        return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).strip())
    except (ValueError, CommandError):
        return 0.0


def surprise():
    kind = random.choice(["q", "poly", "rw"])
    if kind == "q":
        words = ["grid 1", f"pat {random.choice(commands.PATTERNS)}", "snap"]
    elif kind == "poly":
        ratios = random.choice(["5;4", "7;4", "3;2", "5;4;3", "7;5"]).split(";")
        words = ["grid 1", "poly " + " against ".join(ratios)]
    else:
        words = [f"slice {random.choice(['/2', '/4', '*2'])}",
                 f"backwards {random.choice(['0', '0.25', '0.5'])}"]
    if words[0].startswith("slice ") and len(words) > 1:
        # rw branch: a range on the backwards statement touches only part of the track.
        if random.random() < 0.5:
            words[1] += " @ " + random.choice(["25..50", "50..75", "50..100"])
    elif random.random() < 0.5:
        words[1] += " @ " + random.choice(["25..50", "50..75", "50..100"])
    return words + ([f"stretch {random.choice(['0.85', '1.15'])}"] if random.random() < 0.3 else [])


def make_random_command():
    """A fresh random `gk:` script, for editing before sending.

    script_words() must accept every statement with nothing dropped, so the
    draft can be sent as-is or tweaked and still parse.
    """
    for _ in range(40):
        profile = suggestions.Profile(random.randint(1, 4), random.randint(32, suggestions.ENV_MAX),
                                      random.randint(0, 1), random.randint(1, 3))
        page = random.randint(0, 1)
        options = suggestions.scripts(profile, page)
        script = options[random.randrange(len(options))][1]
        text = "gk: " + script
        found = commands.script_words(text)
        if found and not found[1]:
            return text
    return "gk: slice *2 env 44 | grid 2 fill | pick random"


def style_keyboard(lang):
    ids = list(STYLES)
    rows = [[copy_button(strings.t(lang, "style_" + i), style_command(i)) for i in ids[n:n + 2]]
            for n in range(0, len(ids), 2)]
    rows.append([{"text": strings.t(lang, "btn_sound"), "callback_data": "au"},
                 {"text": strings.t(lang, "btn_commands"), "callback_data": "cm"}])
    draft = make_random_command()
    rows.append([{"text": strings.t(lang, "btn_random"), "copy_text": {"text": draft}}])
    return json.dumps({"inline_keyboard": rows})


def source_profile(source):
    p = subprocess.run(["ffmpeg", "-v", "error", *SAFE_IN, "-i", str(source), "-t", str(suggestions.SECONDS),
                        "-vn", "-ac", "1", "-ar", str(suggestions.RATE), "-f", "s16le", "-"],
                       capture_output=True, timeout=30)
    if p.returncode:
        raise Refused("no_sound")
    profile = suggestions.analyse(p.stdout)
    if profile is None:
        raise Refused("quiet_sample")
    return profile


def fits_script_menu(words):
    return commands.script_words("gk: " + " | ".join(words)) == (words, [])


def script_edit(words):
    operators = {word.split()[0].lower() for word in words}
    for operator, statement in SCRIPT_EDITS.items():
        if (operator not in operators
                and len(edit_command(words, (operator, statement))) <= COPY_TEXT_LIMIT
                and fits_script_menu([*words, statement])):
            return operator, statement
    return None


def suggestion_script(profile, name, page=0):
    """The script for a named suggestion on that page, or None."""
    return next((script for key, script in suggestions.scripts(profile, page) if key == name), None)


def resolve_detect(src, words):
    """Profile src fresh and turn a detect pass (optional detect:name:page marker) into script statements."""
    profile = source_profile(src)
    name, page = "", 0
    if words and words[0].startswith("detect:"):
        bits = words[0].split(":")
        if len(bits) == 3 and bits[2].isdigit():
            name, page = bits[1], int(bits[2])
    script = suggestion_script(profile, name, page) if name else None
    if script is None:
        script = suggestions.scripts(profile)[0][1]
    return script.split(" | ")


def style_command(style_id):
    """A fresh copy-paste script for a style button."""
    words = surprise() if style_id == "rn" else STYLES.get(style_id)
    return "gk: " + " | ".join(words or STYLES["rw"])


def edit_command(words, edit):
    """The tapped mix's statements plus one edit, as a copy-paste command."""
    return "gk: " + " | ".join([*words, edit[1]])


RESHAPE_ROUNDS = 12


def reshape_rounds(count=RESHAPE_ROUNDS):
    """`count` combinatorial rounds, each re-detecting before rendering.

    Rounds are detect markers: at execution each pass profiles its actual
    input and builds that named suggestion fresh (same generator logic as
    the menus), so the chain wobbles instead of repeating one script.
    """
    names = ["shuffle", "slower", "reverse", "partial_reverse"]
    return [("detect", (random.choice(names), random.randint(0, 1))) for _ in range(count)]


def copy_button(label, text):
    return {"text": label, "copy_text": {"text": text[:COPY_TEXT_LIMIT]}}


def recipe_keyboard(lang, profile, page=0, result_kind=None, edit_words=None):
    def button(label, data, **names):
        return {"text": strings.t(lang, label, **names), "callback_data": data}

    if result_kind:
        rows = [[button("btn_again", "ag"), button("btn_sound", "au")]]
        if profile:
            for name, script in suggestions.scripts(profile, page):
                label = strings.t(lang, "next_pass", idea=strings.t(lang, "idea_" + name, script=script))
                rows.append([copy_button(label, "gk: " + script)])
        rows.append([button("btn_next_more", "next:analyse"), button("btn_commands", "cm")])
        rows.append([button("menu_how", "how")])
        rows.append([button("btn_reshape", "next:reshape"), button("btn_clear", "cq")])
        edit = script_edit(edit_words) if edit_words else None
        if edit:
            rows.append([copy_button(strings.t(lang, "btn_edit_" + edit[0]), edit_command(edit_words, edit))])
        draft = make_random_command()
        rows.append([{"text": strings.t(lang, "btn_random"), "copy_text": {"text": draft}}])
        return json.dumps({"inline_keyboard": rows})
    rows = []
    if profile:
        for name, script in suggestions.scripts(profile, page):
            rows.append([copy_button(strings.t(lang, "idea_" + name, script=script),
                                     "gk: " + script)])
    more = profile.button(1 - page) if profile else "analyse"
    rows.append([button("btn_more", more), button("btn_commands", "cm")])
    rows.append([button("menu_how", "how"), button("btn_reshape", "reshape")])
    draft = make_random_command()
    rows.append([{"text": strings.t(lang, "btn_random"), "copy_text": {"text": draft}}])
    return json.dumps({"inline_keyboard": rows})


class Bot:
    def __init__(self):
        self.token = (HERE / "token").read_text().strip()
        self.jobs = queue.Queue()
        self.pending = 0  # jobs queued or rendering; memory only
        self._running = False
        self.last = {}  # chat id -> (time, message with the source); memory only
        self.profiles = {}  # chat -> (monotonic time, last measured profile)
        self.epoch = {}  # chat id -> chain generation; a new upload starts a new chain
        self.lock = threading.Lock()
        self.output_cache = OutputCache()
        self.state_dir = Path(os.environ.get("GK_BOT_STATE", DEFAULT_DIR))
        self.current_files = CurrentFileStore(self.state_dir / "current")
        self.data = BotData(self.state_dir)
        self.data_poll_at = float("-inf")
        self.data_ready = False
        for known_chat in self.current_files.chats():
            with self.lock:
                self.epoch[known_chat] = self.epoch.get(known_chat, 0) + 1

    def record_poll(self):
        now = time.monotonic()
        if now - self.data_poll_at < 60:
            return
        self.data_poll_at = now
        try:
            if not self.data_ready:
                self.data.initialize()
            self.data.poll(time.time())
        except (OSError, sqlite3.Error):
            self.data_ready = False
            print("bot data: could not record poll", file=sys.stderr, flush=True)
        else:
            self.data_ready = True

    def count(self, event, label):
        if self.data_ready:
            try:
                self.data.count(event, label, time.time())
            except (OSError, sqlite3.Error):
                print("bot data: could not record usage", file=sys.stderr, flush=True)

    def suggest(self, chat, lang, idea):
        if not idea:
            key = "suggest_prompt"
        elif len(idea) > SUGGESTION_MAX:
            key = "suggest_too_long"
        elif self.data_ready:
            try:
                key = self.data.suggest(idea, time.time())
            except (OSError, sqlite3.Error):
                print("bot data: could not save suggestion", file=sys.stderr, flush=True)
                key = "suggest_unavailable"
        else:
            key = "suggest_unavailable"
        self.say(chat, strings.t(lang, key, limit=SUGGESTION_MAX))

    def api(self, method, fields=None, upload=None, timeout=120):
        # The token goes to curl on stdin, so it never shows in the process list.
        cmd = ["curl", "-sS", "--max-time", str(timeout), "-K", "-"]
        for key, value in (fields or {}).items():
            cmd += ["--form-string", f"{key}={value}"]
        if upload:
            cmd += ["-F", f"{upload[0]}=@{upload[1]}"]
        url = f'url = "{API_BASE or "https://api.telegram.org"}/bot{self.token}/{method}"\n'
        try:
            p = subprocess.run(cmd, input=url, capture_output=True, text=True)
        except OSError as e:
            raise Refused("telegram_error", method=method, description=f"curl: {e.strerror}") from e
        try:
            reply = json.loads(p.stdout or "{}")
        except ValueError:
            raise Refused("telegram_error", method=method, description="bad reply") from None
        if not reply.get("ok"):
            # The transport's own words when there is no Telegram answer (curl error on stderr, empty body).
            detail = reply.get("description") or (p.stderr or "").strip()[-200:] or "no answer"
            raise Refused("telegram_error", method=method, description=detail)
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
            raise Refused("file_too_big")
        path = self.api("getFile", {"file_id": meta["file_id"]})["file_path"]
        dest = work / "src.bin"
        if API_BASE:  # the local server stores the file and returns its path: copy it, then delete the server's copy
            try:
                shutil.copyfile(path, dest)
                os.unlink(path)
            except OSError:
                raise Refused("fetch_failed")
            return dest
        url = f'url = "https://api.telegram.org/file/bot{self.token}/{path}"\n'
        p = subprocess.run(["curl", "-sSf", "--max-time", "300", "-o", str(dest), "-K", "-"],
                           input=url, capture_output=True, text=True)
        if p.returncode:
            raise Refused("fetch_failed")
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
            if chat in self.last:
                return self.last[chat][1]
        # Durable file survives restarts and the remember window: once a chat
        # has a current file, it always has one until replaced.
        if self.current_files.path_for(chat) is not None:
            return {"message_id": 0, "chat": {"id": chat}}
        return None

    def remember_profile(self, chat, epoch, profile):
        with self.lock:
            if self.epoch.get(chat, 0) != epoch:
                return
            self.profiles.pop(chat, None)
            if profile:
                if len(self.profiles) >= 512:
                    self.profiles.pop(next(iter(self.profiles)))
                self.profiles[chat] = (time.monotonic(), profile)

    def how(self, chat, lang, request):
        key = suggestions.direction(request)
        if key is None:
            text = strings.t(lang, "how_prompt" if not request else "how_unknown")
            rows = [[{"text": strings.t(lang, "try_" + name), "callback_data": "how:" + name}]
                    for name in suggestions.DIRECTIONS]
        else:
            with self.lock:
                at, profile = self.profiles.get(chat, (0, None))
                if time.monotonic() - at >= REMEMBER_SECONDS:
                    profile = None
                    self.profiles.pop(chat, None)
            scripts = suggestions.explorations(key, profile)
            intro = strings.t(lang, "how_sample" if profile else "how_general")
            text = "\n\n".join([intro, strings.t(lang, "how_" + key), *scripts,
                                  strings.t(lang, "how_copy")])
            rows = [[copy_button(script, script)] for script in scripts]
        self.say(chat, text, markup=json.dumps({"inline_keyboard": rows}))

    def on_message(self, msg):
        chat = msg.get("chat", {})
        if chat.get("type") != "private":
            return
        chat = chat["id"]
        lang = strings.lang_of(msg.get("from"))
        text = msg.get("text") or msg.get("caption") or ""
        if not text.startswith("/") and suggestions.direction(text) and not any(self.source_of(msg)):
            # A plain phrase request ("shuffle phrases") gets the scripts, like /how: no source needed.
            # With a file or link attached the text is a caption: the upload is queued for analysis below.
            self.how(chat, lang, text)
            return
        if text.startswith("/"):
            command = text.split(maxsplit=1)
            name = command[0].split("@")[0].lower()
            if name == "/how":
                self.how(chat, lang, command[1] if len(command) == 2 else "")
                return
            if name == "/suggest" and msg.get("text"):
                self.suggest(chat, lang, command[1].strip() if len(command) == 2 else "")
                return
            if name in ("/commands", "/command"):
                self.say(chat, self.guide(lang))
                self.count("entry", "commands")
            elif name == "/clear":
                dropped = self.clear_queue(chat)
                self.say(chat, strings.t(lang, "queue_cleared", count=dropped), reply_to=msg.get("message_id"))
            elif name == "/styles":
                source = self.remembered(chat)
                if source:
                    self.say(chat, strings.t(lang, "pick_style"), reply_to=source["message_id"],
                             markup=style_keyboard(lang))
                else:
                    self.say(chat, strings.t(lang, "no_longer_have"))
            elif name != "/amc":
                self.say(chat, strings.t(lang, "help" if name == "/help" else "welcome"))
                if name == "/start":
                    self.count("entry", "welcome")
            if name != "/amc":
                return
        kind, link = self.source_of(msg)
        said = words_of(text)
        command = without_audio_word(said)
        multi = commands.rounds(command)
        detect = None if multi else commands.single_detect(command)
        script = None if (multi or detect is not None) else commands.script_words(command)
        if detect is not None:
            words = [f"detect:{detect[0]}:{detect[1]}"] if detect[0] else []
            dropped, mode = [], "detect"
        elif script:
            words, dropped, mode = script[0], script[1], "script"
        else:
            words, dropped, mode = commands.read_script(command.replace("/amc", " "))
            bad_script = commands.script_dropped(command)
            if not words and bad_script:
                dropped = bad_script
        if (kind or link) and not commands.explicit_script(command) and not commands.looks_like_command(command):
            # A prose caption ("Grid of 9", "slow groove") is not a command: queue the upload for analysis.
            words, dropped, mode, multi, detect = [], [], "suggest", None, None
        if not words and dropped and (kind or link or self.remembered(chat)):
            if not (kind or link) or commands.looks_like_command(command):
                self.say(chat, strings.t(lang, "not_understood")
                         + strings.t(lang, "skipped", words=" ".join(dropped)[:200]))
                return
            # A plain caption on a new upload ("great track") is not a script: queue the source for analysis.
            dropped = []
        if kind or link:
            self.count("source", kind or "link")
            with self.lock:
                self.last[chat] = (time.time(), msg)
                self.profiles.pop(chat, None)
                self.epoch[chat] = self.epoch.get(chat, 0) + 1
            self.output_cache.drop(chat)
            if multi:
                self.enqueue_rounds(chat, msg, multi, wants_audio_only(text), lang, first_is_follow=False)
            elif detect is not None:
                self.enqueue(chat, msg, words, "detect", wants_audio_only(text), [], lang, "analyse")
            elif words or mode == "lib":
                self.enqueue(chat, msg, words, mode, wants_audio_only(text), dropped, lang, "amc_" + mode)
            else:
                self.enqueue(chat, msg, [], "suggest", True, [], lang, None)
            return
        replied = msg.get("reply_to_message")
        source = replied if replied and any(self.source_of(replied)) else self.remembered(chat)
        if multi:
            if source or self.remembered(chat):
                self.enqueue_rounds(chat, source, multi, wants_audio_only(text), lang, first_is_follow=True)
            else:
                self.say(chat, strings.t(lang, "nice_command"))
        elif detect is not None or words or wants_audio_only(text) or mode == "lib":
            if source or self.remembered(chat):
                choice = "analyse" if detect is not None else "amc_" + mode
                self.enqueue_follow(chat, source, words, mode, wants_audio_only(text), dropped, lang, choice)
            else:
                self.say(chat, strings.t(lang, "nice_command"))
        else:
            note = strings.t(lang, "skipped", words=" ".join(dropped)[:200]) if dropped else ""
            self.say(chat, strings.t(lang, "not_understood") + note)

    def on_button(self, press):
        self.quietly("answerCallbackQuery", {"callback_query_id": press["id"]})
        shown, data = press.get("message", {}), press.get("data")
        chat = shown.get("chat", {})
        if chat.get("type") != "private":
            return
        chat = chat["id"]
        lang = strings.lang_of(press.get("from"))
        if data == "how" or (data or "").startswith("how:"):
            aliases = suggestions.DIRECTIONS.get(data.removeprefix("how:"))
            self.how(chat, lang, aliases[0] if aliases else "")
            return
        if data == "cq":
            dropped = self.clear_queue(chat)
            self.say(chat, strings.t(lang, "queue_cleared", count=dropped))
            return
        if data == "cm":
            self.say(chat, self.guide(lang))
            self.count("entry", "commands")
            return
        use_result = (data or "").startswith("next:")
        if use_result:
            data = data.removeprefix("next:")
        bound_source = shown if use_result else (shown.get("reply_to_message") or self.remembered(chat))
        if data == "reshape":
            anchor = bound_source if use_result else (bound_source or self.remembered(chat))
            if not anchor or not any(self.source_of(anchor)):
                self.say(chat, strings.t(lang, "no_longer_have"))
                return
            self.enqueue_rounds(chat, anchor, reshape_rounds(), "video" not in shown, lang,
                                first_is_follow=use_result or self._has_chain(chat))
            return
        if data == "analyse":  # fresh detection on whatever pass renders next
            anchor = bound_source if use_result else (bound_source or self.remembered(chat))
            if not anchor or not any(self.source_of(anchor)):
                self.say(chat, strings.t(lang, "no_longer_have"))
                return
            self.enqueue_follow(chat, anchor, [], "detect", "video" not in shown, [], lang, "analyse")
            return
        if data == "styles" or (data or "").startswith(("more:", "recipe:", "ideas:", "g:", "edit:")):
            kind, link = self.source_of(bound_source or {})
            if not (kind or link):
                self.say(chat, strings.t(lang, "no_longer_have"))
                return
            if data == "styles" or data.startswith(("more:", "recipe:")):
                self.enqueue_follow(chat, bound_source, [], "suggest", True, [], lang, None)
                return
            if data.startswith("ideas:"):
                found = suggestions.decode_button(data)
                if not found:
                    return
                profile, page = found
                self.say(chat, strings.t(lang, "more_ideas"), reply_to=bound_source["message_id"],
                         markup=recipe_keyboard(lang, profile, page, result_kind="audio" if use_result else None))
                self.count("entry", "more")
                return
            if data.startswith("g:"):
                found = commands.script_words("gk: " + data[2:])
                if found and not found[1]:
                    is_bot = (bound_source.get("from") or {}).get("is_bot")
                    choice = "gk_chain" if is_bot else "gk_intro"
                    if is_bot or self._has_chain(chat):
                        self.enqueue_follow(chat, bound_source, found[0], "script", False, [], lang, choice)
                    else:
                        self.enqueue(chat, bound_source, found[0], "script", False, [], lang, choice)
                return
            first = (shown.get("caption") or "").split("\n")[0]
            found = commands.script_words(first)
            edit = script_edit(found[0]) if found and first.startswith("gk: ") else None
            if edit and data == "edit:" + edit[0]:
                self.enqueue_follow(chat, bound_source, [*found[0], edit[1]], "script", "video" not in shown,
                             [], lang, "gk_edit")
            return
        anchor = bound_source or self.remembered(chat)
        if not anchor:
            self.say(chat, strings.t(lang, "no_longer_have"))
            return
        first = (shown.get("caption") or "").split("\n")[0]
        if data in ("rn", "au", "ag") and not first.startswith("gk: "):
            return
        if data in STYLES:
            words = STYLES[data] or surprise()
            self.enqueue_follow(chat, anchor, words, "script", "video" not in shown, [], lang, data)
            return
        if not first.startswith("gk: "):
            return
        found = commands.script_words(first)
        if not found:
            self.say(chat, strings.t(lang, "no_longer_have"))
            return
        if data == "au":
            words, audio_only = found[0], True
        elif data == "ag":  # repeat the same script, seed included, so the draw is the same
            words, audio_only = found[0], "video" not in shown
        elif data == "rn":
            words = [w for w in found[0] if w.split()[0].lower() != "seed"]
            audio_only = False
        else:
            return
        self.enqueue_follow(chat, anchor, words, "script", audio_only, [], lang, data)

    def guide(self, lang):
        return strings.t(lang, "guide", patterns=" · ".join(commands.PATTERNS[:12]))

    def _has_chain(self, chat):
        with self.lock:
            return bool(self.output_cache._peek(chat)) or chat in self.last

    def enqueue(self, chat, msg, words, mode, audio_only, dropped, lang, choice, follow=False):
        with self.lock:
            total = self.pending
            self.pending += 1
            epoch = self.epoch.get(chat, 0)
        note = strings.t(lang, "skipped", words=" ".join(dropped)[:200]) if dropped else ""
        waiting = (strings.t(lang, "in_queue", ahead=total) if total else strings.t(lang, "starting"))
        try:
            status = self.say(chat, waiting + note)["message_id"]
        except Exception:
            self.finish_job()
            raise
        requested = time.time()
        with self.lock:
            self.last[chat] = (requested, msg)
        self.jobs.put((chat, msg, words, mode, audio_only, dropped, status, lang, requested, epoch, follow))
        if choice:
            self.count("choice", choice)

    def enqueue_follow(self, chat, msg, words, mode, audio_only, dropped, lang, choice):
        """Queue a pass after this chat's latest mix, whatever message was tapped."""
        self.enqueue(chat, msg, words, mode, audio_only, dropped, lang, choice, follow=True)

    def enqueue_rounds(self, chat, anchor, rounds, audio_only, lang, first_is_follow):
        """Queue each `;;` round in order; rounds after the first chain onward."""
        for index, entry in enumerate(rounds):
            follow = first_is_follow if index == 0 else True
            kind = entry[0]
            if kind == "detect":
                name, page = entry[1]
                marker = [f"detect:{name}:{page}"] if name else []
                if follow:
                    self.enqueue_follow(chat, anchor, marker, "detect", audio_only, [], lang, "analyse")
                else:
                    self.enqueue(chat, anchor, marker, "detect", audio_only, [], lang, "analyse")
            else:
                _, payload, dropped = entry
                choice = "amc_script"
                if follow:
                    self.enqueue_follow(chat, anchor, payload, "script", audio_only, dropped, lang, choice)
                else:
                    self.enqueue(chat, anchor, payload, "script", audio_only, dropped, lang, choice)

    def finish_job(self):
        with self.lock:
            self.pending -= 1

    def clear_queue(self, chat):
        """Cancel this chat's pending jobs (the running one finishes).

        Pending jobs are drained from the shared queue; their status
        messages are deleted and the pending count is corrected.
        Returns how many jobs were cancelled.
        """
        cancelled = 0
        kept = []
        try:
            while True:
                job = self.jobs.get_nowait()
                if job[0] == chat:
                    cancelled += 1
                    self.quietly("deleteMessage", {"chat_id": chat, "message_id": job[6]})
                    self.finish_job()
                else:
                    kept.append(job)
        except Exception:
            pass
        for job in kept:
            self.jobs.put(job)
        return cancelled

    def work(self, chat, msg, words, mode, audio_only, dropped, status_id, lang, requested, epoch=0, follow=False):
        def status(key):  # a strings.TEXT key: the job's progress line, in the sender's language
            self.quietly("editMessageText", {"chat_id": chat, "message_id": status_id,
                                             "text": strings.t(lang, key)})

        kind, link = self.source_of(msg)
        with tempfile.TemporaryDirectory(prefix="gkbot-") as tmp:
            work = Path(tmp)
            status("getting_file" if kind or follow else "downloading_link")
            src = None
            if follow and not link:
                # A job carrying its own link always downloads that link —
                # never chain a fresh link onto the stored file.
                # Sequential chain: previous pass's output (queued ahead, so it
                # already ran), then the durable current file, then Telegram.
                src = self.output_cache.get(chat, work / "previous.bin")
                if src is None:
                    src = self.current_files.get(chat, work / "previous.bin")
            if src is None and kind:
                src = self.fetch_file(msg[kind], work)
                if not follow:
                    try:
                        self.current_files.put(chat, src)
                    except OSError:
                        print("bot current-file: could not keep the upload", file=sys.stderr, flush=True)
            if src is None:
                src = fetch_link(link, work, audio_only)
            if mode == "suggest":
                status("analysing_source")
                profile = source_profile(src)
                self.remember_profile(chat, epoch, profile)
                self.say(chat, strings.t(lang, "got_it_pick"),
                         reply_to=msg["message_id"], markup=recipe_keyboard(lang, profile))
                self.quietly("deleteMessage", {"chat_id": chat, "message_id": status_id})
                return "ideas"
            if mode == "detect":  # fresh rhythm detection on this pass's actual input
                status("analysing_source")
                words = resolve_detect(src, words)
                mode = "script"
            out, as_kind, used, notes = make_mix(src, words, mode, not audio_only, kind == "voice", work, status)
            if out.stat().st_size > OUT_LIMIT:
                raise Refused("too_big_result")
            caption = (f"gk: {' | '.join(used)}" if mode == "script"
                       else "gk lib " + " ".join(used))
            if dropped:
                notes.append(("skipped_short", {"words": " ".join(dropped)[:150]}))
            if notes:
                caption += "\n(" + "; ".join(strings.t(lang, key, **names) for key, names in notes) + ")"
            try:  # labels only: tapping re-detects on that pass's actual input
                out_profile = source_profile(out)
            except (Refused, subprocess.TimeoutExpired):
                out_profile = None
            status("sending")
            delivered = self.api(
                "send" + as_kind.capitalize(),
                {"chat_id": chat, "caption": caption[:1000], "reply_to_message_id": msg["message_id"],
                "allow_sending_without_reply": "true", "reply_markup": recipe_keyboard(lang, out_profile, result_kind=as_kind, edit_words=used if mode == "script" else None)},
                (as_kind, out), timeout=600,
            )
            self.remember_profile(chat, epoch, out_profile)
            if self.epoch.get(chat, 0) == epoch:
                try:
                    self.output_cache.put(chat, out)
                except OSError:
                    print("bot cache: could not keep the last result", file=sys.stderr, flush=True)
                try:
                    self.current_files.put(chat, out)
                except OSError:
                    print("bot current-file: could not keep the last result", file=sys.stderr, flush=True)
            with self.lock:
                current = self.last.get(chat)
                if current is None or current[0] == requested:
                    self.last[chat] = (time.time(), delivered)
        self.quietly("deleteMessage", {"chat_id": chat, "message_id": status_id})
        return as_kind

    def report(self, chat, error, lang="en"):
        import traceback
        # Only the refusal key, or the failed tool/exception type: no ids, links, captions or file names in logs.
        if isinstance(error, Refused):
            reason = f" {error.key}"
        elif isinstance(error, CommandError):
            reason = f" {error.tool}"
        else:
            reason = ""
        print(f"job error: {type(error).__name__}{reason}", file=sys.stderr, flush=True)
        if not isinstance(error, Refused):
            # Frames only: an exception message can carry a path, link or file name from the user.
            frames = traceback.extract_tb(error.__traceback__)[-6:]
            where = " <- ".join(f"{Path(f.filename).name}:{f.lineno} {f.name}" for f in frames)
            print(f"job trace: {where}", file=sys.stderr, flush=True)
        if chat:
            text = error.text(lang) if isinstance(error, Refused) else strings.t(lang, "failed")
            self.quietly("sendMessage", {"chat_id": chat, "text": "😕 " + text})

    def worker(self):
        while True:
            job = self.jobs.get()
            with self.lock:
                self._running = True
            try:
                result = self.work(*job)
            except Exception as e:  # one bad job must not stop the bot
                result = "failed"
                self.report(job[0], e, job[7])
            finally:
                with self.lock:
                    self._running = False
                self.finish_job()
            self.count("outcome", result)

    def introduce(self):
        """Bot profile and command menu, once per start: English by default, Russian for ru-language clients."""
        for lang, code in (("en", None), ("ru", "ru")):
            menu = [(c, strings.t(lang, "menu_" + c)) for c in ("start", "how", "styles", "commands", "clear", "help", "suggest")]
            extra = {"language_code": code} if code else {}
            self.quietly("setMyCommands", {"commands": json.dumps([{"command": c, "description": d} for c, d in menu]),
                                           **extra})
            self.quietly("setMyShortDescription", {"short_description": strings.t(lang, "short_description"), **extra})
            self.quietly("setMyDescription", {"description": strings.t(lang, "description"), **extra})

    def serve(self):
        self.introduce()
        threading.Thread(target=self.worker, daemon=True).start()
        offset = 0
        while True:
            self.output_cache.expire()
            try:
                updates = self.api("getUpdates", {"offset": offset, "timeout": 50,
                                                  "allowed_updates": '["message","callback_query"]'}, timeout=70)
            except (Refused, json.JSONDecodeError) as e:
                # Only the Telegram error description (no user content), capped.
                detail = str(e.names.get("description", ""))[:200] if isinstance(e, Refused) else ""
                print(f"poll error: {type(e).__name__} {detail}".rstrip(), file=sys.stderr, flush=True)
                time.sleep(10)
                continue
            self.record_poll()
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
                    who = press.get("from") if press else (msg or {}).get("from")
                    self.report(source.get("chat", {}).get("id"), e, strings.lang_of(who))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--local"]:  # test without Telegram: bot.py --local "FILE_OR_LINK words" OUTDIR
        text, outdir = sys.argv[2], Path(sys.argv[3])
        outdir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="gkbot-") as tmp:
            first, link, words, dropped, mode, audio_only = local_request(text)
            if not words and mode not in ("detect", "lib"):
                print("nothing to run | dropped", dropped)
                raise SystemExit(0)
            src = fetch_link(link, Path(tmp), audio_only) if link else Path(first)
            if mode == "detect":
                words = resolve_detect(src, words)
                mode = "script"
            out, kind, used, notes = make_mix(src, words, mode, not audio_only, False, Path(tmp))
            dest = outdir / out.name
            dest.write_bytes(out.read_bytes())
            print(kind, dest.name, dest.stat().st_size, "|", "script" if mode == "script" else mode,
                  " | ".join(used), "| dropped", dropped, "|", notes)
    else:
        Bot().serve()
