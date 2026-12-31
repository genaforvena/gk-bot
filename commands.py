"""Forgiving reader for typed commands: map plain words and legacy amc keys to gk scripts; drop the rest with a note.

Only the words listed here ever reach gk (so no file arguments such as src2), and numbers are clamped.
"""
import re

PATTERNS = ("tresillo", "cinquillo", "bembe", "bell6", "clave32", "clave23", "rumba32", "shiko", "soukous",
            "bossa", "aksak9", "maqsum", "adi", "aksak5", "aksak7", "buleria", "colotomic", "dadra", "freylekhs",
            "gnawa", "habanera", "huayno", "jajinmori", "jhaptal", "jig", "keherwa", "khandachapu", "misrachapu",
            "polka2", "polska", "reel", "rupak", "sesquialtera", "sheshohasht", "surdo", "tarantella", "teental",
            "waltz3")
NUMBERS = {  # key: (lowest, highest, whole number)
    "s": (0.25, 4, False), "ss": (0.25, 4, False), "env": (0, 50, False), "rv": (0, 1, False), "w": (1, 64, True),
    "sw": (0, 90, False), "cyc": (0.5, 16, False), "rot": (-64, 64, True), "ek": (1, 32, True),
    "en": (2, 32, True), "fg": (-60, 6, False), "lk": (2, 16, True), "seed": (0, 2**31 - 1, True),
}
FLAGS = ("snap", "nofill", "sim", "con")
MODES = ("rw", "q", "poly", "lib")
PLAIN_WORDS = {  # everyday words people type
    "slow": ["s", "0.8"], "fast": ["s", "1.25"], "reverse": ["rv", "0.5"], "backwards": ["rv", "1"],
    "chop": ["l", "/2"], "glitch": ["l", "/3", "env", "32", "rv", "0.25"],
    "hypnotic": ["l", "*2", "env", "50"], "grid": ["m", "q"],
    "polyrhythm": ["m", "poly"], "quantize": ["m", "q"], "rework": ["m", "rw"],
}


def number(text, low, high, whole):
    try:
        value = float(text)
    except ValueError:
        return None
    if value != value or value in (float("inf"), float("-inf")):
        return None
    value = min(max(value, low), high)
    return str(int(value)) if whole else f"{value:g}"


def shaped(key, text):
    """Checked argument for the keys that are not plain numbers, or None."""
    if key == "l":
        m = re.fullmatch(r"([/*]?)(\d{1,5})(ms)?", text)
        # `250ms` is the script/gk-lib spelling of a millisecond slice; `/2ms` is not a length.
        if not m or (m.group(3) and m.group(1)):
            return None
        op, n = m.group(1), int(m.group(2))
        return op + str(min(max(n, 1), 16)) if op else str(min(max(n, 40), 5000))
    if key == "pat":
        if text.lower() in PATTERNS:
            return text.lower()
        if re.fullmatch(r"\+\d{1,2}(,\d{1,2}){1,11}", text):
            return text
        ok = re.fullmatch(r"[xX1#o.\-_0|,;]{2,64}", text) and re.search(r"[xX1#o]", text)
        return text if ok else None
    if key == "c":
        return text if re.fullmatch(r"\d{1,5},\d{1,5}(;\d{1,5},\d{1,5}){0,3}", text) else None
    if key == "acc":
        return text if re.fullmatch(r"-?\d{1,2}(,-?\d{1,2}){0,15}", text) else None
    if key == "pr":
        stream = r"([1-9]|1[0-6])(@\d{2,4})?(:\d{1,5}-\d{1,5})?"
        return text if re.fullmatch(stream + "(;" + stream + "){0,3}", text) else None
    return None


def read(text):
    """Return (amc words, dropped words, mode). Empty words and no drops means nothing was said."""
    words = [w.strip() for w in text.split() if w.strip()][:60]
    queue = []
    i = 0
    while i < len(words):
        w = words[i]
        low = w.lower()
        if low in ("backwards", "reverse") and i + 1 < len(words):
            value = number(words[i + 1], *NUMBERS["rv"])
            if value is not None:
                queue += ["rv", value]
                i += 2
                continue
        if low in PLAIN_WORDS:
            queue += PLAIN_WORDS[low]
        elif low in PATTERNS and (not queue or queue[-1].lower() != "pat"):
            queue += ["pat", low]
        elif low not in ("amc", "audio", "/amc", "and", "with", "please"):
            queue.append(w)
        i += 1
    kept, dropped, mode, i = {}, [], None, 0
    while i < len(queue):
        key, arg = queue[i].lower(), queue[i + 1] if i + 1 < len(queue) else None
        if key == "m" and arg and arg.lower() in MODES:
            mode, i = arg.lower(), i + 2
        elif key in ("q", "poly", "lib", "rw"):
            mode, i = key, i + 1
        elif key in FLAGS:
            kept[key], i = None, i + 1
        else:
            value = None
            if arg is not None:
                # `8%` is the script/gk-lib spelling of an envelope percent.
                text_arg = arg[:-1] if key == "env" and arg.endswith("%") else arg
                value = number(text_arg, *NUMBERS[key]) if key in NUMBERS else shaped(key, arg)
            if value is None:
                dropped.append(queue[i])
                i += 1
            else:
                kept[key], i = value, i + 2
    if mode is None:  # a key that only one style understands picks that style
        if "pr" in kept:
            mode = "poly"
        elif {"pat", "ek", "en", "nofill", "cyc"} & kept.keys():
            mode = "q"
        elif {"sim", "con", "lk"} & kept.keys():
            mode = "lib"
    if "ek" in kept and int(kept["ek"]) > int(kept.get("en", 8)):
        kept["ek"] = kept.get("en", "8")
    out = ["m", mode] if mode else []  # keep an explicit "m rw" too
    for key, value in kept.items():
        out += [key] if value is None else [key, value]
    return out, dropped, mode or "rw"


def to_script(words, mode):
    """Translate canonical amc words from read() into gk script statements.

    Returns (statements, dropped). Unknown or non-v1 settings are dropped with a note.
    """
    opts = {}
    i = 0
    if words[:1] == ["m"] and len(words) > 1:
        mode, i = words[1], 2
    while i < len(words):
        key = words[i]
        if key in FLAGS:
            opts[key] = None
            i += 1
        elif i + 1 < len(words):
            opts[key] = words[i + 1]
            i += 2
        else:
            return [], [key]
    statements, dropped = [], []
    seed = opts.pop("seed", None)
    if mode == "lib":
        # The library mixer is the separate `gk lib` tool, not a script operator (docs/language.md).
        # Map the legacy m lib flags onto its CLI so the bot can render it (and cut video from its log).
        args, policy = [], None
        if "sim" in opts:
            policy = "sim"
        if "con" in opts:
            policy = "con"
        opts.pop("sim", None)
        opts.pop("con", None)
        if policy is not None:
            args += ["--policy", policy]
        if "lk" in opts:
            args += ["--clusters", opts.pop("lk")]
        if seed is not None:
            args += ["--seed", seed]
        # --speed/--tempo are left out: gk lib logs the pre-speed, pre-tempo slot grid (docs/language.md),
        # so a video cut from that log would drift; drop them with a note instead of shipping bad timing.
        for key, flag in (("l", "--slice"), ("env", "--env"), ("rv", "--backwards")):
            if key in opts:
                value = opts.pop(key)
                if value is None:
                    dropped.append(f"m lib {key}")
                else:
                    args += [flag, value]
        for key in ("nofill", "fg"):  # legacy grid fill switches, meaningless for lib
            opts.pop(key, None)
        for key, value in opts.items():
            dropped.append(key if value is None else f"{key} {value}")
        return args, dropped
    if seed is not None:
        statements.append(f"seed {seed}")
    if mode == "rw":
        length = opts.pop("l", "*1")
        env = opts.pop("env", None)
        statements.append(f"slice {length}" + (f" env {env}" if env is not None else ""))
        statements.append(f"grid {opts.pop('w', '2')}")
        statements.append("pick random")
    elif mode in ("q", "poly"):
        length, env = opts.pop("l", None), opts.pop("env", None)
        if length is not None or env is not None:
            statements.append(f"slice {length or '*1'}" + (f" env {env}" if env is not None else ""))
        statements.append(f"grid {opts.pop('w', '1')}")
        pat, cyc = opts.pop("pat", None), opts.pop("cyc", None)
        if pat is not None:
            statements.append(f"pat {pat}" + (f" cyc {cyc}" if cyc is not None else ""))
        ek, en = opts.pop("ek", None), opts.pop("en", None)
        if mode == "q" and ek is not None:
            statements.append(f"euclid {ek} {en or '8'}")
        elif mode == "q" and en is not None:
            dropped.append(f"en {en}")
        if mode == "poly":
            pr = opts.pop("pr", None)
            if pr is None:
                pr = "4;3"  # docs/language.md: default pr is 4;3
            if pr:
                streams = pr.split(";")
                if len(streams) >= 2 and all(stream.isdigit() for stream in streams):
                    statements.append("poly " + " against ".join(streams))
                else:
                    dropped.append(f"pr {pr}")
    else:
        dropped.append(f"m {mode}")
    opts.pop("nofill", None)
    opts.pop("fg", None)
    for key in ("rv", "ss", "snap"):
        if key in opts:
            value = opts.pop(key)
            if key == "rv":
                statements.append(f"backwards {value}" if value is not None else "backwards")
            elif key == "ss":
                statements.append(f"speed {value}")
            else:
                statements.append("snap")
    stretch = opts.pop("s", None)
    if stretch is not None:
        statements.append(f"stretch {stretch}")
    for key, value in opts.items():
        dropped.append(key if value is None else f"{key} {value}")
    return statements, dropped


def read_script(text):
    """Forgiving reader returning (script statements or lib flags, dropped, mode)."""
    words, dropped, mode = read(text)
    if not words:
        return [], dropped, "lib" if mode == "lib" else "script"
    statements, extra = to_script(words, mode)
    if mode == "lib":
        return statements, dropped + extra, "lib"
    return statements, dropped + extra, "script"


# A script is a message that starts with `gk:` or has `|` between statements that start with an operator.
# Only these words start a statement; the bot sends the kept statements to `gk -e` (gk checks them again).
SCRIPT_OPERATORS = ("grid", "slice", "pick", "euclid", "pat", "poly", "mute", "backwards", "mirror", "mix",
                    "speed", "ss", "snap", "stretch", "band", "gain", "seed")
SCRIPT_MAX_STATEMENTS = 12
SCRIPT_MAX_CHARS = 300
SCRIPT_TEXT = re.compile(r'[A-Za-z0-9 ./*+,%_#\-"|;\\@]+')

def _split_statements(body):
    """Split a script body into statements as gk-lang does (docs/language.md Syntax):
    `|` or a newline outside quotes, ignoring `#` comments outside quotes; a `#` inside
    a quoted slot string (`pat "x#x#"`) is a hit."""
    parts, cur, in_quotes, in_comment = [], [], False, False
    i = 0
    while i < len(body):
        ch = body[i]
        if in_comment:
            if ch in "\r\n":
                in_comment = False
                parts.append("".join(cur))
                cur = []
                if ch == "\r" and i + 1 < len(body) and body[i + 1] == "\n":
                    i += 1
            i += 1
            continue
        if in_quotes and ch == "\\" and i + 1 < len(body) and body[i + 1] in ('"', "\\"):
            cur.append(ch)
            cur.append(body[i + 1])
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
            cur.append(ch)
        elif ch == "#" and not in_quotes:
            in_comment = True
        elif ch in "|\r\n" and not in_quotes:
            parts.append("".join(cur))
            cur = []
            if ch == "\r" and i + 1 < len(body) and body[i + 1] == "\n":
                i += 1
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    return parts


def _head(raw):
    words = raw.split()
    return words[0].lower() if words else ""


def _strip_comments(body):
    """Drop `#` comments outside double quotes as gk-lang does; `pat "x#x#"` keeps its hits."""
    out, in_quotes, i = [], False, 0
    while i < len(body):
        ch = body[i]
        if in_quotes and ch == "\\" and i + 1 < len(body) and body[i + 1] in ('"', "\\"):
            out.append(ch)
            out.append(body[i + 1])
            i += 2
            continue
        if ch == '"':
            in_quotes = not in_quotes
            out.append(ch)
        elif ch == "#" and not in_quotes:
            while i < len(body) and body[i] not in "\r\n":
                i += 1
            continue
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _unquoted_semicolon(statement):
    """As gk-lang's unquoted_semicolon: `;` here is never a separator, so the statement is dropped.
    Inside quotes `\"` and `\\` are escaped, as in `_split_statements`; toggling on the escaped
    quote would call a `;` after the real closing quote unquoted and drop a valid statement."""
    in_quotes = False
    escaped = False
    for ch in statement:
        if escaped:
            escaped = False
            continue
        if in_quotes and ch == "\\":
            escaped = True
        elif ch == '"':
            in_quotes = not in_quotes
        elif ch == ";" and not in_quotes:
            return True
    return False


def _script_parts(body):
    """Split a script body (the gk: prefix already removed) into (kept, dropped) statements.

    The 300-character budget is measured on the joined script gk receives, and an overflowing
    statement is dropped whole: slicing the message text at 300 used to cut a statement
    mid-word (`slice 250` became `slice 25`) or hide everything after a long comment.
    """
    kept, dropped = [], []
    for raw in _split_statements(body):
        statement = " ".join(raw.split())
        if not statement:
            continue
        fits = len(" | ".join([*kept, statement])) <= SCRIPT_MAX_CHARS
        if (_head(statement) in SCRIPT_OPERATORS and SCRIPT_TEXT.fullmatch(statement)
                and not _unquoted_semicolon(statement) and len(kept) < SCRIPT_MAX_STATEMENTS
                and fits):
            kept.append(statement)
        else:
            dropped.append(statement[:40])
    return kept, dropped


def script_words(text):
    """(statements, dropped) for a message that is a script, or None when it is not one (or no statement is kept).

    Statements the bot drops are returned so the reply can say so; their text is shown in the reply only, never logged.
    """
    body = text.strip()
    if body.lower().startswith("gk:"):
        body = body[3:]
    elif any(sep in body for sep in "|\r\n"):
        if not any(_head(raw) in SCRIPT_OPERATORS for raw in _split_statements(body)):
            return None
    else:
        body = _strip_comments(body)
        words = body.split()
        # `slice`/`grid N` shorthand, or any single operator statement with arguments
        # (`stretch 0.8`, `gain 0.5`, `pat bembe` — the words the result buttons append).
        # A bare one-word operator ("mirror") stays out so it can still be a file caption.
        single_operator = len(words) > 1 and _head(body) in SCRIPT_OPERATORS
        if not ((words[:1] == ["slice"] and len(words) > 1) or (words[:1] == ["grid"] and len(words) > 1
                                          and (words[1].isdigit() or words[1] == "fill"))
                or single_operator):
            return None
        if not _command_words(body):
            return None
    kept, dropped = _script_parts(body)
    return (kept, dropped) if kept else None


COMMAND_WORDS = (set(PLAIN_WORDS) | set(PATTERNS) | set(NUMBERS) | set(FLAGS) | set(MODES) | set(SCRIPT_OPERATORS)
                 | {"l", "pat", "c", "acc", "pr", "m", "amc", "/amc", "audio", "and", "with", "please", "detect", "fill",
                    "against", "@", "from", "random", "onset", "raw"})

# A gk number: `250`, `0.5`, `.5`, `1.`, `5e-1`. gk parses these everywhere a number is
# expected, so a leading dot or exponent must stay in the script words instead of falling
# through to the legacy reader (where `backwards .5` became a whole `slice *1 | grid 2 | pick
# random | backwards 0.5` preset and `grid 2 @ .25..50` lost its range and ran `grid 1`).
_NUM = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
RANGE_TOKEN = re.compile(rf"@?{_NUM}(?:s|b|%)?\.\.{_NUM}(?:s|b|%)?")


def _command_token(token):
    """A word that could appear in a typed command, not prose: a known word, a number, or an argument shape."""
    # Inside a quoted `mix` script, inner quotes are escaped (`mix "pat \"x..\""`); gk
    # unescapes them, so a single-statement mix with a quoted inner argument must pass the
    # token check too instead of falling through to the legacy reader as prose.
    word = token.replace('\\"', '"').replace("\\\\", "\\").strip("\"'").lower()
    # `pat list` is a documented statement gk answers with the built-in pattern table; keep it
    # out of COMMAND_WORDS so a prose caption starting with "list" is still a caption.
    if not word or word in COMMAND_WORDS or word == "list" or RANGE_TOKEN.fullmatch(word):
        return True
    if (re.fullmatch(rf"{_NUM}(?:ms|%|s|b)?", word) or re.fullmatch(rf"[/*]{_NUM}", word)
            or re.fullmatch(r"[-+]?\d[\d.,:;@\-]*", word)
            or word in ("ms", "%")):
        # A detached suffix (`slice 250 ms`, `slice 250 env 8 %`) is kept as a script token so
        # gk's own hint ("write the 'ms' suffix attached: slice 250ms") reaches the user.
        return True
    # A slot-string token may hold only rests (`...`, `.-`): spaces separate groups inside a
    # quoted pattern (`pat "x.. ..."`), and gk ignores spaces between slots, so the rest-only
    # group must stay in the script words too (not only tokens carrying a hit glyph).
    return bool(re.fullmatch(r"[xX1#o0.\-_|,;]+", word))


def _command_words(body):
    return all(_command_token(token) for token in body.split())


def explicit_script(text):
    """True when the text is marked as a script: `gk:` prefix, or a `|`/newline between operator statements."""
    body = text.strip()
    if body.lower().startswith("gk:"):
        return True
    if not any(sep in body for sep in "|\r\n"):
        return False
    return any(_head(raw) in SCRIPT_OPERATORS for raw in _split_statements(body))


def looks_like_command(text):
    """True when text is trying to be a script or command even though read()/script_words() kept nothing.

    A plain caption on a new upload ("great track", "Pick me up") is not a script: the bot queues the source
    for analysis. Prose containing a word outside the command vocabulary is a caption even if it starts with
    an operator word ("Slice of life").
    """
    body = text.strip()
    if not body:
        return False
    if body.lower().startswith("gk:"):
        return True
    body = _strip_comments(body)
    words = body.split()
    if not words or not _command_words(body):
        return False
    # A bare one-word operator ("mirror", "stretch", "slice") stays a prose caption on an upload,
    # matching script_words(); a plain-word command such as "slow" or "grid" still runs.
    if len(words) == 1 and words[0].lower() in SCRIPT_OPERATORS and words[0].lower() not in PLAIN_WORDS:
        return False
    if any(_head(raw) in SCRIPT_OPERATORS for raw in _split_statements(body)):
        return True
    return words[0].lower() in COMMAND_WORDS


def script_dropped(text):
    """Dropped statements when a message explicitly starts with `gk:` and every statement was dropped.

    Lets the reply name the whole dropped statements instead of the legacy token reader's fragments.
    """
    body = text.strip()
    if not body.lower().startswith("gk:"):
        return []
    kept, dropped = _script_parts(body[3:])
    return [] if kept else dropped


# Rounds: `;;` separates passes in one message. Each round is a normal script
# (or amc line); a round starting with `detect` re-measures the rhythm from
# that round's actual input before rendering, so the rhythm wobbles round
# to round. The `;` inside amc values (pr 5;4, c 1,250;5000) is a single
# semicolon and never splits; a `;;` inside double quotes is data too,
# as gk-lang treats a quoted `;` (lib.rs unquoted_semicolon), never a separator.
ROUNDS_MAX = 12
ROUNDS_MAX_CHARS = 1200
ROUND_SEP = ";;"


def _split_rounds(body):
    """Rounds split on `;;` outside double quotes and `#` comments; quoted `;;` stays in its round."""
    parts, cur, in_quotes, in_comment = [], [], False, False
    i = 0
    while i < len(body):
        ch = body[i]
        if in_comment:
            cur.append(ch)
            if ch in "\r\n":
                in_comment = False
            i += 1
            continue
        if in_quotes and ch == "\\" and i + 1 < len(body) and body[i + 1] in ('"', "\\"):
            cur.append(ch)
            cur.append(body[i + 1])
            i += 2
        elif ch == '"':
            in_quotes = not in_quotes
            cur.append(ch)
            i += 1
        elif ch == "#" and not in_quotes:
            in_comment = True
            cur.append(ch)
            i += 1
        elif not in_quotes and body[i:i + 2] == ROUND_SEP:
            parts.append("".join(cur))
            cur = []
            i += 2
        else:
            cur.append(ch)
            i += 1
    parts.append("".join(cur))
    return parts


def detect_round(part):
    """(name, page) when the text is a detect marker `detect [name] [page]`, else None."""
    low = part.strip().lower()
    if low != "detect" and not low.startswith("detect "):
        return None
    bits = low.split()
    name = bits[1] if len(bits) > 1 else ""
    page = 0
    if len(bits) > 2 and bits[2].isdigit():
        page = int(bits[2])
    return (name, page)


def single_detect(text):
    """(name, page) when a whole message is one detect pass (`detect ...` or `gk: detect ...`), else None."""
    body = text.strip()
    if body.lower().startswith("gk:"):
        body = body[3:].strip()
    if len(body) > ROUNDS_MAX_CHARS or any(ch in body for ch in "|\r\n;"):
        return None
    return detect_round(body)


def rounds(text):
    """Split a multi-round message into round texts, or None when it is single-round.

    Returns a list of entries where kind is "script", "detect" or "amc";
    script entries are ("script", statements, dropped) from
    script_words()/_script_parts(), detect entries are ("detect", (name, page)).
    """
    body = text.strip()
    # A script message may carry the `gk:` prefix before its rounds; strip it first so a
    # first round of `detect` (not a script operator) still parses as a detect pass.
    if body.lower().startswith("gk:"):
        body = body[3:].strip()
    if len(body) > ROUNDS_MAX_CHARS:
        return None
    parts = [part.strip() for part in _split_rounds(body)]
    if len(parts) < 2 or len(parts) > ROUNDS_MAX:
        return None
    if any(not part for part in parts):
        return None
    out = []
    for part in parts:
        found_detect = detect_round(part)
        if found_detect is not None:
            out.append(("detect", found_detect))
            continue
        if _head(part) in SCRIPT_OPERATORS:
            kept, dropped = _script_parts(part)
            if kept:
                out.append(("script", kept, dropped))
                continue
        found = script_words(part)
        if found:
            out.append(("script", found[0], found[1]))
            continue
        words, dropped, mode = read(part)
        if not words or mode == "lib":
            return None
        statements, extra = to_script(words, mode)
        if statements:
            out.append(("script", statements, dropped + extra))
            continue
        if dropped or extra:
            return None
        return None
    return out


def fill_grids(statements):
    """A plain Telegram grid uses the whole window, including one with a range suffix."""
    for statement in statements:
        words = statement.split()
        if words[0].lower() != "grid" or any(w.lower() == "fill" for w in words):
            yield statement
            continue
        # The placement arguments end at a `@` range or a `from` clause; any other
        # wording leaves the statement to gk's own parser.
        cut = next((i for i, w in enumerate(words[1:], start=1)
                    if w.startswith("@") or w.lower() == "from"), len(words))
        head = words[1:cut]
        if len(head) == 0 or (len(head) == 1 and head[0].isdigit()):
            words.insert(cut, "fill")
            yield " ".join(words)
        else:
            yield statement
