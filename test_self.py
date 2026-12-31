"""Self-test for the forgiving command reader and the video timelines. Pure: no ffmpeg, no network.

Run: python3 -m unittest test_self
"""
from contextlib import redirect_stderr, redirect_stdout
import random
import re
import io
import json
from pathlib import Path
import tempfile
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import Mock, patch

import bot
from bot_data import BotData, POLL_MAX_AGE, SUGGESTION_DAYS, SUGGESTION_MAX, USAGE_DAYS, main
import commands
from current_file import CurrentFileStore
from output_cache import OutputCache
import suggestions
import strings
import video


class ReadTests(unittest.TestCase):
    def test_nothing_said(self):
        self.assertEqual(commands.read(""), ([], [], "rw"))

    def test_plain_words_map_to_amc_keys(self):
        self.assertEqual(commands.read("chop reverse"), (["l", "/2", "rv", "0.5"], [], "rw"))

    def test_pattern_word_picks_quantized_grid_and_keeps_speed(self):
        self.assertEqual(commands.read("bembe slow"), (["m", "q", "pat", "bembe", "s", "0.8"], [], "q"))

    def test_unknown_key_is_dropped_and_said(self):
        out, dropped, mode = commands.read("src2 seed 7 rv 9")
        self.assertEqual(dropped, ["src2"])
        self.assertEqual(out, ["seed", "7", "rv", "1"])  # rv clamped to 1, seed kept
        self.assertEqual(mode, "rw")

    def test_edit_count_never_exceeds_grain_count(self):
        out, _, mode = commands.read("ek 9 en 4")
        self.assertEqual(out, ["m", "q", "ek", "4", "en", "4"])
        self.assertEqual(mode, "q")

    def test_long_length_is_clamped_not_dropped(self):
        out, dropped, _ = commands.read("l 5000")
        self.assertEqual((out, dropped), (["l", "5000"], []))

    def test_overlong_length_number_is_dropped(self):
        self.assertEqual(commands.read("l 999999")[1], ["l", "999999"])  # the value is dropped too, not read as a key

    def test_number_rejects_nan_and_infinity(self):
        self.assertIsNone(commands.number("nan", 0, 1, False))
        self.assertIsNone(commands.number("inf", 0, 1, False))
        self.assertIsNone(commands.number("abc", 0, 1, False))
        self.assertEqual(commands.number("9", 0, 1, False), "1")

    def test_mode_word_is_honoured(self):
        self.assertEqual(commands.read("m poly pr 1@120")[2], "poly")

    def test_plain_backwards_takes_an_optional_rv_value(self):
        # bot-novice: "backwards 0.5" used to reverse everything and report 0.5 skipped
        self.assertEqual(commands.read("backwards 0.5"), (["rv", "0.5"], [], "rw"))
        self.assertEqual(commands.read("reverse 0.25"), (["rv", "0.25"], [], "rw"))
        self.assertEqual(commands.read("backwards 9"), (["rv", "1"], [], "rw"))
        self.assertEqual(commands.read("backwards please"), (["rv", "1"], [], "rw"))
        self.assertEqual(commands.read_script("backwards 0.5"),
                         (["slice *1", "grid 2", "pick random", "backwards 0.5"], [], "script"))


class ReadScriptTests(unittest.TestCase):
    def test_legacy_words_become_gk_scripts(self):
        self.assertEqual(commands.read_script("chop reverse"),
                         (["slice /2", "grid 2", "pick random", "backwards 0.5"], [], "script"))
        self.assertEqual(commands.read_script("bembe slow"),
                         (["grid 1", "pat bembe", "stretch 0.8"], [], "script"))
        self.assertEqual(commands.read_script("m poly pr 4;3"),
                         (["grid 1", "poly 4 against 3"], [], "script"))
        self.assertEqual(commands.read_script("ek 9 en 4"),
                         (["grid 1", "euclid 4 4"], [], "script"))
        self.assertEqual(commands.read_script("seed 7 rv 0.25"),
                         (["seed 7", "slice *1", "grid 2", "pick random", "backwards 0.25"], [], "script"))
        # bare polyrhythm / m poly use the default pr 4;3 (docs/language.md)
        self.assertEqual(commands.read_script("polyrhythm"),
                         (["grid 1", "poly 4 against 3"], [], "script"))
        self.assertEqual(commands.read_script("m poly"),
                         (["grid 1", "poly 4 against 3"], [], "script"))
        self.assertEqual(commands.read_script("rework"),
                         (["slice *1", "grid 2", "pick random"], [], "script"))

    def test_lib_maps_to_gk_lib_flags(self):
        self.assertEqual(commands.read_script("m lib sim lk 6"),
                         (["--policy", "sim", "--clusters", "6"], [], "lib"))
        self.assertEqual(commands.read_script("m lib con lk 8"),
                         (["--policy", "con", "--clusters", "8"], [], "lib"))
        self.assertEqual(commands.read_script("m lib"),
                         ([], [], "lib"))
        self.assertEqual(
            commands.read_script("m lib sim seed 7 l 250 env 8 rv 0.5"),
            (["--policy", "sim", "--seed", "7", "--slice", "250", "--env", "8",
              "--backwards", "0.5"], [], "lib"))
        # ss/s are dropped: gk lib's log is the pre-speed/pre-tempo slot grid, so video would drift.
        self.assertEqual(commands.read_script("m lib sim ss 0.9 s 1.3"),
                         (["--policy", "sim"], ["ss 0.9", "s 1.3"], "lib"))
        self.assertEqual(commands.read_script("m lib sim w 4"),
                         (["--policy", "sim"], ["w 4"], "lib"))
        # the attached spellings gk lib and scripts accept map to the same flags
        self.assertEqual(commands.read_script("m lib sim l 250ms env 8%"),
                         (["--policy", "sim", "--slice", "250", "--env", "8"], [], "lib"))
        self.assertEqual(commands.read_script("m lib l 250ms"),
                         (["--slice", "250"], [], "lib"))
        self.assertEqual(commands.read_script("m lib l /2ms l 250ms"),
                         (["--slice", "250"], ["l", "/2ms"], "lib"))
        self.assertEqual(commands.read_script("m lib l 999999ms"),
                         ([], ["l", "999999ms"], "lib"))
        statements, dropped, _ = commands.read_script("m poly pr 4:1-2000;3")
        self.assertEqual(statements, ["grid 1"])
        self.assertEqual(dropped, ["pr 4:1-2000;3"])

    def test_nothing_said_stays_nothing(self):
        self.assertEqual(commands.read_script(""), ([], [], "script"))
        self.assertEqual(commands.read_script("hello there"), ([], ["hello", "there"], "script"))
        self.assertEqual(commands.read_script("m lib sim"), (["--policy", "sim"], [], "lib"))

    def test_every_style_is_a_valid_gk_script(self):
        for style_id, words in bot.STYLES.items():
            if words is None:
                continue
            with self.subTest(style_id=style_id):
                self.assertEqual(commands.script_words(bot.style_command(style_id)),
                                 (words, []))
        for kind in range(40):
            with patch.object(bot.random, "choice", side_effect=lambda seq: seq[kind % len(seq)]):
                words = bot.surprise()
            self.assertEqual(commands.script_words("gk: " + " | ".join(words)), (words, []))

    def test_ranges_show_up_in_styles_suggestions_how_and_help(self):
        self.assertIn("@ 50..100", bot.style_command("lc"))
        for seed in range(40):
            rng = random.Random(seed)
            if any("@" in script for _, script in suggestions.scripts(suggestions.Profile(2, 44, 0), rng=rng)):
                break
        else:
            self.fail("suggestions never use ranges")
        ranged = suggestions.explorations("ranges", suggestions.Profile(2, 44, 0))
        self.assertEqual(len(ranged), 2)
        self.assertTrue(any("@" in script for script in ranged))
        self.assertTrue(any(" from " in script for script in ranged))
        for script in ranged:
            self.assertEqual(commands.script_words(script)[1], [])
        for key in suggestions.DIRECTIONS:
            for script in suggestions.explorations(key, suggestions.Profile(2, 44, 0)):
                self.assertEqual(commands.script_words(script)[1], [], script)
        self.assertEqual(suggestions.direction("different parts"), "ranges")
        self.assertEqual(suggestions.direction("разные части"), "ranges")
        for lang in ("en", "ru"):
            for key in ("help", "guide"):
                text = strings.t(lang, key)
                self.assertIn("@ A..B", text)
                self.assertIn("from C..D", text)
                self.assertIn("@ 25..50", text)

    def test_suggested_scripts_keep_an_unranged_grid(self):
        # `grid` is the only placement in suggested and exploration scripts; a range on it can
        # snap empty on a short source (1.2 s) and drop the statement, so the script places no
        # grains and the suggested button fails. Ranges belong on pick/backwards instead.
        for profile in (suggestions.Profile(1, 47, 0, 3, 1), suggestions.Profile(2, 44, 0)):
            for seed in range(40):
                for page in (0, 1):
                    for _, script in suggestions.scripts(profile, page, rng=random.Random(seed)):
                        grid = [p for p in script.split(" | ") if p.startswith("grid ")]
                        self.assertTrue(grid, script)
                        for stmt in grid:
                            self.assertNotIn("@", stmt, script)
        for profile in (None, suggestions.Profile(1, 47, 0, 3, 1)):
            for key in suggestions.DIRECTIONS:
                for script in suggestions.explorations(key, profile):
                    grid = [p for p in script.split(" | ") if p.startswith("grid ")]
                    self.assertTrue(grid and all("@" not in p for p in grid), script)


class ScriptTests(unittest.TestCase):
    def test_gk_prefix_or_bars_with_operators_make_a_script(self):
        self.assertEqual(commands.script_words("gk: grid 1 | pat tresillo | snap"),
                         (["grid 1", "pat tresillo", "snap"], []))
        self.assertEqual(commands.script_words("grid 2 | pick random | backwards 0.2"),
                         (["grid 2", "pick random", "backwards 0.2"], []))

    def test_escaped_quotes_keep_pipes_inside_one_statement(self):
        self.assertEqual(
            commands.script_words('gk: mix "grid 1 | mix \\"pat bembe\\"" | backwards 0.250'),
            (['mix "grid 1 | mix \\"pat bembe\\""', "backwards 0.250"], []))
        self.assertEqual(commands._split_rounds('mix "a \\" b";; grid 1'),
                         ['mix "a \\" b"', " grid 1"])

    def test_plain_words_and_bars_without_operators_are_not_a_script(self):
        self.assertIsNone(commands.script_words("slow down please"))
        self.assertIsNone(commands.script_words("rumba | samba"))
        self.assertIsNone(commands.script_words("gk: "))

    def test_fill_and_slice_shorthand_run_as_scripts(self):
        self.assertEqual(commands.script_words("grid 1 fill"), (["grid 1 fill"], []))
        self.assertEqual(commands.script_words("slice /3"), (["slice /3"], []))
        self.assertEqual(commands.script_words("slice /3 | slice *2"), (["slice /3", "slice *2"], []))
        self.assertIsNone(commands.script_words("grid"))
        # A single statement copied from a script or result button runs on its own.
        self.assertEqual(commands.script_words("stretch 0.8"), (["stretch 0.8"], []))
        self.assertEqual(commands.script_words("gain 0.5"), (["gain 0.5"], []))
        self.assertEqual(commands.script_words("pat bembe"), (["pat bembe"], []))
        self.assertEqual(commands.script_words("poly 4 against 3"), (["poly 4 against 3"], []))
        # gk's attached suffix forms: a single-statement script such as `slice 250ms env 8%`
        # must stay a script, not fall through to the legacy reader and lose the slice.
        self.assertEqual(commands.script_words("slice 250ms"), (["slice 250ms"], []))
        self.assertEqual(commands.script_words("slice 250ms env 8%"), (["slice 250ms env 8%"], []))
        self.assertEqual(commands.script_words("slice 400ms env 12%"), (["slice 400ms env 12%"], []))
        self.assertTrue(commands.looks_like_command("slice 250ms env 8%"))
        # A detached suffix is still a script, not a caption or fragmented legacy words:
        # gk drops the statement with its attach-it hint, which the bot shows the user.
        self.assertEqual(commands.script_words("slice 250 ms"), (["slice 250 ms"], []))
        self.assertEqual(commands.script_words("slice 250 ms env 8 %"), (["slice 250 ms env 8 %"], []))
        self.assertTrue(commands.looks_like_command("slice 250 ms"))
        self.assertFalse(commands.looks_like_command("250 ms"))
        # A bare one-word caption stays prose.
        self.assertIsNone(commands.script_words("mirror"))
        self.assertIsNone(commands.script_words("stretch"))
        self.assertIsNone(commands.script_words("slice"))
        self.assertIsNone(commands.script_words("Slice of life"))
        for word in ("mirror", "stretch", "slice"):
            self.assertFalse(commands.looks_like_command(word), word)
        self.assertTrue(commands.looks_like_command("slow"))
        self.assertTrue(commands.looks_like_command("grid"))

    def test_ranges_stay_in_the_script(self):
        # gk scripts with `@ A..B` and `from C..D` (docs/language.md Ranges) must reach gk
        # whole; the allowlist used to drop every ranged statement.
        self.assertEqual(
            commands.script_words("gk: grid 1 | pat tresillo | grid 4 @ 75..100 | backwards 0.5 @ 25..50"),
            (["grid 1", "pat tresillo", "grid 4 @ 75..100", "backwards 0.5 @ 25..50"], []))
        self.assertEqual(commands.script_words("grid 1 | band 300 4000 @ 25..50"),
                         (["grid 1", "band 300 4000 @ 25..50"], []))
        self.assertEqual(commands.script_words("grid 1 @ 0..25 from 50..75"),
                         (["grid 1 @ 0..25 from 50..75"], []))
        self.assertEqual(commands.script_words("grid 4 @ 30s..45s"), (["grid 4 @ 30s..45s"], []))
        self.assertEqual(commands.script_words("grid 4 @ 16b..32b"), (["grid 4 @ 16b..32b"], []))
        self.assertEqual(commands.script_words("grid 4 @25..50"), (["grid 4 @25..50"], []))
        self.assertEqual(commands.script_words("backwards 0.5 @ 25..50"),
                         (["backwards 0.5 @ 25..50"], []))
        self.assertTrue(commands.looks_like_command("grid 1 @ 0..25 from 50..75"))
        self.assertTrue(commands.looks_like_command("slice 250 @ 25..50"))
        # A single statement with a range and no `|` must reach gk too; "random", "onset" and
        # "raw" were missing from the command vocabulary, so the bot called them not understood.
        for script in ("pick random @ 25..50", "pick onset @ 0..50", "band raw @ 0..50",
                       "pick random @ 0..25 from 50..75"):
            self.assertEqual(commands.script_words(script), ([script], []))
        self.assertEqual(commands.script_words("pick random"), (["pick random"], []))
        self.assertEqual(commands.script_words("band raw"), (["band raw"], []))

    def test_decimal_and_exponent_numbers_stay_in_the_script(self):
        # gk accepts `.5`, `1.`, `5e-1` wherever it takes a number. The bot's command token check
        # only matched digits-then-dot, so a standalone `backwards .5` fell through to the legacy
        # reader and became `slice *1 | grid 2 | pick random | backwards 0.5`, and
        # `grid 2 @ .25..50` became `grid 1` with its range dropped.
        for script in ("backwards .5", "speed .9", "stretch .8", "gain .5",
                       "backwards 5e-1", "grid 2 @ .25..50", "grid 2 @ 2.5e1..50",
                       "grid 2 @ +5..+10", "slice /2.5", "slice /.5", "slice *2.5"):
            self.assertEqual(commands.script_words(script), ([script], []), script)
            self.assertTrue(commands.looks_like_command(script), script)

    def test_zero_rest_slot_patterns_stay_in_the_script(self):
        # `0` is a rest in a slot string (docs/language.md: rests `. - _ 0`). The command token
        # check omitted it, so a standalone `pat x0.. @ 25..50` fell through to the legacy reader,
        # which kept `pat x0..` and silently dropped the range (a whole-track run).
        for script in ("pat x0..", "pat 0x..", "pat x0.. @ 25..50", "pat x0.. cyc 2",
                       'pat "x0.. x..0"', 'pat "x0.. x..0" @ 0..25 from 50..75'):
            self.assertEqual(commands.script_words(script), ([script], []), script)
            self.assertTrue(commands.looks_like_command(script), script)

    def test_rest_only_slot_groups_stay_in_the_script(self):
        # gk ignores spaces and separators inside a slot string (docs/language.md; pattern.rs
        # IGNORE_CHARS), so `pat "x.. ..."` is a valid quoted pattern. The command token check
        # required a hit glyph in every slot token, so the rest-only group `...` made a
        # single-statement script fall through to the legacy reader and lose the statement
        # (and any range on it).
        for script in ('pat "x.. ..."', 'pat "x... ."', 'pat "x.. ..." @ 25..50',
                       'pat "x.. ..." cyc 2', 'pat "x..,.."', 'pat "x.. ..." from 0..25'):
            self.assertEqual(commands.script_words(script), ([script], []), script)
            self.assertTrue(commands.looks_like_command(script), script)

    def test_single_mix_with_escaped_quotes_stays_in_the_script(self):
        # gk accepts a quoted mix script with inner quotes escaped, e.g.
        # `mix "pat \"x..\""`; the command token check saw the backslash and treated the lone
        # statement as prose, so the bot queued the audio instead of rendering the mix.
        for script in ('mix "pat \\"x..\\""', 'mix "grid 2 | mix \\"grid 4\\""',
                       'mix "pat \\"x;x\\"" @ 25..50'):
            self.assertEqual(commands.script_words(script), ([script], []), script)
            self.assertTrue(commands.looks_like_command(script), script)
        self.assertIsNone(commands.script_words('"hello \\"world\\""'))

    def test_pat_list_reaches_gk_for_the_pattern_table(self):
        # docs/language.md: `pat list` is dropped with the built-in pattern table as its note.
        # The command token check lacked `list`, so the bot treated it as a caption and never ran gk.
        self.assertEqual(commands.script_words("pat list"), (["pat list"], []))
        self.assertTrue(commands.looks_like_command("pat list"))
        # A prose caption starting with "list" is still a caption.
        self.assertFalse(commands.looks_like_command("list of tracks"))

    def test_bare_telegram_grid_fills_and_explicit_patterns_stay_as_written(self):
        self.assertEqual(list(commands.fill_grids(["slice /3", "grid 6", "pick random"])),
                         ["slice /3", "grid 6 fill", "pick random"])
        self.assertEqual(list(commands.fill_grids(["grid 1 fill", "pat x.x."])),
                         ["grid 1 fill", "pat x.x."])

    def test_ranged_plain_grids_fill_too(self):
        self.assertEqual(list(commands.fill_grids(["grid 4 @ 75..100",
                                                   "grid 2 @ 0..25 from 50..75",
                                                   "grid @25..50",
                                                   "grid 4 fill @ 75..100",
                                                   "grid 2 @ 25..50 fill"])),
                         ["grid 4 fill @ 75..100",
                          "grid 2 fill @ 0..25 from 50..75",
                          "grid fill @25..50",
                          "grid 4 fill @ 75..100",
                          "grid 2 @ 25..50 fill"])

    def test_underscore_pattern_keeps_the_script_and_later_statements(self):
        # docs/language.md Syntax: rests are `. - _ 0`; `_` must pass the statement allowlist,
        # not fall through to the legacy reader (which rewrote `grid 2 | pat x__x` to `grid 1 | pat x__x`).
        self.assertEqual(commands.script_words("gk: pat x__x"),
                         (["pat x__x"], []))
        self.assertEqual(commands.script_words("gk: grid 2 | pat x__x | snap"),
                         (["grid 2", "pat x__x", "snap"], []))
        self.assertEqual(commands.script_words("gk: pat x-_-0 | backwards"),
                         (["pat x-_-0", "backwards"], []))

    def test_hash_inside_quoted_pattern_is_a_hit_not_a_comment(self):
        # docs/language.md Syntax: `pat "x#x#"` is four hits; unquoted `#` is a comment gk strips,
        # which would swallow later statements the bot joins with `|` on one line.
        self.assertEqual(commands.script_words('gk: pat "x#x#" | snap'),
                         (['pat "x#x#"', "snap"], []))
        self.assertEqual(commands.script_words('gk: grid 2 # note | snap'),
                         (["grid 2"], []))
        # A single statement with an inline comment (no `gk:`, no `|`) is still a script; the
        # comment must not send it to the legacy reader (`grid 4 @ 25..50 # last quarter` used
        # to drop the statement and fall back to `grid 1 fill`).
        self.assertEqual(commands.script_words("grid 4 @ 25..50 # last quarter"),
                         (["grid 4 @ 25..50"], []))
        self.assertEqual(commands.script_words('pat "x#x#" # four hits'),
                         (['pat "x#x#"'], []))
        self.assertTrue(commands.looks_like_command("grid 4 @ 25..50 # last quarter"))
        self.assertIsNone(commands.script_words("Slice of life # caption"))
        # A caption that is only a `#` comment has no words left after stripping; it must be a
        # plain caption, not an IndexError in the upload handler (`# icon` on a file).
        for caption in ("# icon", "#", "  # just a comment"):
            self.assertFalse(commands.looks_like_command(caption), caption)
            self.assertIsNone(commands.script_words(caption))

    def test_newlines_and_comments_separate_script_statements(self):
        self.assertEqual(commands.script_words("gk: grid 2\npat x__x | snap"),
                         (["grid 2", "pat x__x", "snap"], []))
        self.assertEqual(commands.script_words("grid 2\npat x__x\nsnap"),
                         (["grid 2", "pat x__x", "snap"], []))
        self.assertEqual(commands.script_words("gk: grid 2 # pick one\r\npat x__x\n# done\nsnap"),
                         (["grid 2", "pat x__x", "snap"], []))

    def test_bad_statements_are_dropped_and_the_rest_kept(self):
        kept, dropped = commands.script_words("gk: nosuch 3 | grid 1 | evil /etc/passwd")
        self.assertEqual(kept, ["grid 1"])
        self.assertEqual(dropped, ["nosuch 3", "evil /etc/passwd"])

    def test_every_gk_operator_starts_a_statement(self):
        # docs/language.md "Operators": the bot drops a statement whose first word is not listed,
        # so `band` (a v1 operator) was silently dropped from gk: scripts (found 2026-12-12), and
        # `ss` (gk's legacy alias for `speed`, in OPERATORS) was dropped too (found 2026-12-13).
        operators = ["grid", "slice", "pick", "euclid", "pat", "poly", "mute", "backwards", "mirror",
                     "mix", "speed", "ss", "snap", "stretch", "band", "gain", "seed"]
        self.assertEqual(commands.script_words("gk: band 200 3000 | grid 1"),
                         (["band 200 3000", "grid 1"], []))
        self.assertEqual(commands.script_words("gk: ss 0.8 | grid 1"), (["ss 0.8", "grid 1"], []))
        self.assertEqual(commands.script_words('gk: grid 1 | pat tresillo | gain 0.5 | mix "pat bembe | gain 0.8"'),
                         (["grid 1", "pat tresillo", "gain 0.5", 'mix "pat bembe | gain 0.8"'], []))
        for op in operators:
            self.assertIn(op, commands.SCRIPT_OPERATORS, op)

    def test_pipe_inside_quotes_does_not_split_a_statement(self):
        # gk-lang: a `|` inside double quotes is literal (docs/language.md Syntax), so a quoted
        # mix script or slot string is one statement; a naive split garbled both (found 2026-12-16).
        self.assertEqual(commands.script_words('gk: mix "grid 1 | pat bembe"'),
                         (['mix "grid 1 | pat bembe"'], []))
        self.assertEqual(commands.script_words('gk: pat "x..x | x.x."'),
                         (['pat "x..x | x.x."'], []))
        self.assertEqual(commands.script_words('grid 1 | mix "grid 2 | pick random" | backwards 0.5'),
                         (["grid 1", 'mix "grid 2 | pick random"', "backwards 0.5"], []))

    def test_a_long_script_drops_whole_statements_instead_of_cutting_them(self):
        # The 300-char budget used to slice the message text, so `slice 250` at the boundary
        # was sent as `slice 25` with nothing reported dropped, and a long comment hid later
        # statements entirely.
        pat = "pat " + "x." * 142  # 288 chars; with "gk: " and " | " the slice starts at 292
        kept, dropped = commands.script_words("gk: " + pat + " | slice 250")
        self.assertEqual(kept, [pat, "slice 250"])
        self.assertEqual(dropped, [])
        # When the joined script really exceeds 300 chars, the overflowing statement is dropped
        # whole and named, not truncated (288 + 3 + 9 + 3 + 6 = 309 chars here).
        kept, dropped = commands.script_words("gk: " + pat + " | slice 250 | grid 1")
        self.assertEqual(kept, [pat, "slice 250"])
        self.assertEqual(dropped, ["grid 1"])
        # An oversized single statement is dropped whole and named.
        longer = "pat " + "x." * 150  # 304 chars
        kept, dropped = commands.script_words("gk: " + longer + " | grid 1")
        self.assertEqual(kept, ["grid 1"])
        self.assertEqual(dropped, [longer[:40]])
        # A long comment does not hide statements after it.
        self.assertEqual(commands.script_words("gk: # " + "n" * 400 + "\ngrid 2"),
                         (["grid 2"], []))

    def test_rounds_split_on_double_semicolon_only(self):
        self.assertEqual(commands.rounds("gk: slice *2 | grid 2 fill ;; detect slower ;; slice /3"),
                         [("script", ["slice *2", "grid 2 fill"], []), ("detect", ("slower", 0)),
                          ("script", ["slice /3"], [])])
        # single semicolons inside legacy values never split; legacy rounds become scripts
        self.assertEqual(commands.rounds("m poly pr 5;4 ;; detect"),
                         [("script", ["grid 1", "poly 5 against 4"], []), ("detect", ("", 0))])
        self.assertIsNone(commands.rounds("plain words no rounds at all"))
        # a `gk:` prefix before the first round must not swallow a leading `detect` round
        self.assertEqual(commands.rounds("gk: detect ;; grid 2"),
                         [("detect", ("", 0)), ("script", ["grid 2"], [])])
        self.assertEqual(commands.rounds("gk: detect grinder 1 ;; pat tresillo"),
                         [("detect", ("grinder", 1)), ("script", ["pat tresillo"], [])])
        self.assertEqual(commands.rounds("GK: detect ;; grid 2"),
                         [("detect", ("", 0)), ("script", ["grid 2"], [])])
        self.assertIsNone(commands.rounds("gk: grid 1 ;; foo"))
        self.assertIsNone(commands.rounds("gk: slice *2 ;; ;; slice /3"))
        self.assertIsNone(commands.rounds(" ;; ".join(["slice *2"] * 13)))

    def test_single_detect_marker(self):
        self.assertEqual(commands.single_detect("gk: detect"), ("", 0))
        self.assertEqual(commands.single_detect("detect slower"), ("slower", 0))
        self.assertEqual(commands.single_detect("GK: detect reverse 1"), ("reverse", 1))
        self.assertEqual(commands.single_detect("  detect  partial_reverse  0  "), ("partial_reverse", 0))
        # a multi-round or pipe message is not a lone detect marker
        self.assertIsNone(commands.single_detect("gk: detect ;; grid 2"))
        self.assertIsNone(commands.single_detect("detect | grid 2"))
        self.assertIsNone(commands.single_detect("gk: grid 1"))
        self.assertIsNone(commands.single_detect("detective"))

    def test_single_operator_round_is_a_script_statement(self):
        # A round of a `;;` message may be one operator statement without a `|`; parsing it
        # through the legacy amc reader dropped `euclid 3 8`/`mix`/`mute` or expanded `snap`
        # into a fresh random mix instead of running the statement (found 2026-12-19).
        self.assertEqual(commands.rounds("grid 2 ;; euclid 3 8"),
                         [("script", ["grid 2"], []), ("script", ["euclid 3 8"], [])])
        self.assertEqual(commands.rounds('gk: grid 2 ;; mix "pat bembe"'),
                         [("script", ["grid 2"], []), ("script", ['mix "pat bembe"'], [])])
        self.assertEqual(commands.rounds("gk: grid 2 ;; snap ;; mute 2 ;; seed 7"),
                         [("script", ["grid 2"], []), ("script", ["snap"], []),
                          ("script", ["mute 2"], []), ("script", ["seed 7"], [])])
        self.assertEqual(commands.rounds("gk: grid 2 ;; backwards 0.5"),
                         [("script", ["grid 2"], []), ("script", ["backwards 0.5"], [])])
        # legacy amc rounds that do not start with a script operator still convert
        self.assertEqual(commands.rounds("m poly pr 5;4 ;; m q pat tresillo"),
                         [("script", ["grid 1", "poly 5 against 4"], []),
                          ("script", ["grid 1", "pat tresillo"], [])])
        # each round keeps its own dropped statements so the bot can report them
        self.assertEqual(commands.rounds("gk: grid 2 ;; grid 4 | bogus"),
                         [("script", ["grid 2"], []), ("script", ["grid 4"], ["bogus"])])

    def test_round_dropped_statements_reach_their_own_round(self):
        calls = []
        b = bot.Bot.__new__(bot.Bot)
        b.enqueue = lambda *a, **k: calls.append(("queue", a))
        b.enqueue_follow = lambda *a, **k: calls.append(("follow", a))
        rounds = commands.rounds("gk: grid 2 ;; grid 4 | bogus")
        b.enqueue_rounds(1, "anchor", rounds, False, "en", first_is_follow=True)
        self.assertEqual([c[0] for c in calls], ["follow", "follow"])
        # enqueue_follow(chat, msg, words, mode, audio_only, dropped, lang, choice)
        self.assertEqual(calls[0][1][5], [])
        self.assertEqual(calls[1][1][2], ["grid 4"])
        self.assertEqual(calls[1][1][5], ["bogus"])

    def test_double_semicolon_inside_quotes_does_not_split_a_round(self):
        # gk-lang treats a quoted `;` as data (quoted_semicolon_is_data), so a quoted
        # `;;` inside mix/pat is never a round separator; a naive split garbled the round
        # into script/amc fragments or dropped the message (found 2026-12-16).
        self.assertEqual(commands.rounds('gk: mix "a;;b" | grid 1 ;; slice *2'),
                         [("script", ['mix "a;;b"', "grid 1"], []), ("script", ["slice *2"], [])])
        self.assertEqual(commands.rounds('gk: grid 1 ;; mix "a;;b | grid 1"'),
                         [("script", ["grid 1"], []), ("script", ['mix "a;;b | grid 1"'], [])])
        # a quoted `;;` alone is not a round separator at all, so single-round script path applies
        self.assertIsNone(commands.rounds('gk: mix "a;;b"'))
        self.assertEqual(commands.script_words('gk: mix "a;;b"'), (['mix "a;;b"'], []))
        # `;;` inside a `#` comment to end of line is not a round separator; after the newline it is
        self.assertIsNone(commands.rounds('gk: grid 1 # note ;; grid 2'))
        self.assertEqual(commands.script_words('gk: grid 1 # note ;; grid 2'), (['grid 1'], []))
        self.assertEqual(commands.rounds('gk: grid 1 # note\n;; grid 2'),
                         [("script", ["grid 1"], []), ("script", ["grid 2"], [])])
        self.assertEqual(commands.rounds('m poly pr 5;4 ;; mix "a;;b" | grid 1'),
                         [("script", ["grid 1", "poly 5 against 4"], []),
                          ("script", ['mix "a;;b"', "grid 1"], [])])

    def test_unquoted_semicolon_drops_the_statement_like_gk(self):
        # gk-lang rejects an unquoted `;` anywhere in a statement; keeping it let gk exit 2 with
        # no output (bot make_mix raised Refused no_mix, found 2026-12-16).
        self.assertIsNone(commands.script_words("gk: grid 1 ;; foo"))
        self.assertEqual(commands.script_words("gk: grid 1 ;; foo | slice *2"),
                         (["slice *2"], ["grid 1 ;; foo"]))
        self.assertEqual(commands.script_words('gk: mix "a;b" | grid 1'),
                         (['mix "a;b"', "grid 1"], []))
        # An escaped quote inside quotes does not close them: `;` after it is still quoted data,
        # as gk-lang's unquoted_semicolon sees it, so the valid statement is kept.
        self.assertEqual(
            commands.script_words('gk: grid 2 | mix "pat \\"x;x\\""'),
            (["grid 2", 'mix "pat \\"x;x\\""'], []))
        self.assertEqual(commands.script_words('gk: grid 2 | pat tresillo; grid 1'),
                         (["grid 2"], ["pat tresillo; grid 1"]))

    def test_explicit_script_with_nothing_kept_reports_whole_dropped_statement(self):
        self.assertEqual(commands.script_words('gk: acc "0, -6"'), None)
        self.assertEqual(commands.script_dropped('gk: acc "0, -6"'), ['acc "0, -6"'])
        self.assertEqual(commands.script_dropped('gk: grid 1 | acc "0, -6"'), [])
        self.assertEqual(commands.script_dropped('acc "0, -6"'), [])
        bot_obj = bot.Bot.__new__(bot.Bot)
        bot_obj.lock = bot.threading.Lock()
        bot_obj.last = {}
        bot_obj.epoch = {}
        bot_obj.profiles = {}
        bot_obj.current_files = CurrentFileStore(Path(tempfile.gettempdir()) / "gk-test-current")
        bot_obj.output_cache = OutputCache(ttl=60, limit=1000)
        bot_obj.count = Mock()
        bot_obj.say = Mock()
        bot_obj.enqueue = Mock()
        bot_obj.on_message({"chat": {"type": "private", "id": 123}, "text": 'gk: acc "0, -6"',
                            "from": {"language_code": "en"}})
        body = bot_obj.say.call_args.args[1]
        self.assertIn('acc "0, -6"', body)

    def test_statement_limit_and_length_limit(self):
        kept, _ = commands.script_words("gk: " + " | ".join(["snap"] * 40))
        self.assertEqual(len(kept), commands.SCRIPT_MAX_STATEMENTS)
        kept, dropped = commands.script_words("gk: snap | " + "x" * 400)
        self.assertEqual(kept, ["snap"])


class RecipeMenuTests(unittest.TestCase):
    def setUp(self):
        self.chat = {"type": "private", "id": 123}
        self.source = {"chat": self.chat, "message_id": 42, "audio": {"duration": 180}}
        self.bot = bot.Bot.__new__(bot.Bot)
        self.bot.lock = bot.threading.Lock()
        self.bot.last = {}
        self.bot.epoch = {}
        self.bot.profiles = {}
        self.bot.current_files = CurrentFileStore(Path(tempfile.gettempdir()) / "gk-test-current")
        self.bot.output_cache = OutputCache(ttl=60, limit=1000)
        self.bot.count = Mock()
        self.bot.say = Mock()
        self.bot.quietly = Mock()
        self.bot.enqueue = Mock()

    def press(self, callback, **fields):
        self.bot.on_button({"id": "test", "data": callback, "message": {"chat": self.chat, **fields}})

    def test_suggestions_and_explorations_stay_within_gk_env_range(self):
        profile = suggestions.Profile(4, 56, 1)
        texts = [script for _, script in suggestions.scripts(profile, 0)]
        for key in suggestions.DIRECTIONS:
            texts.extend(suggestions.explorations(key, profile))
        for text in texts:
            for env in re.findall(r"\benv (\d+)", text):
                self.assertLessEqual(int(env), suggestions.ENV_MAX, text)

    def test_equal_duration_inputs_generate_different_commands(self):
        loud = (1000).to_bytes(2, "little", signed=True)
        silence = bytes(2)
        sustained = suggestions.analyse(loud * suggestions.RATE * 4)
        pulse = suggestions.analyse((loud * 800 + silence * 3200) * 8)
        self.assertGreater(sustained.beats, pulse.beats)
        self.assertNotEqual(suggestions.scripts(sustained), suggestions.scripts(pulse))
        self.assertIsNone(suggestions.analyse(silence * suggestions.RATE))

    def test_menu_buttons_are_copy_paste_commands(self):
        for profile in (suggestions.Profile(1, 32, 0), suggestions.Profile(4, 56, 1)):
            for page in (0, 1):
                rows = json.loads(bot.recipe_keyboard("en", profile, page))["inline_keyboard"]
                flat = [b for row in rows for b in row]
                copies = [b["copy_text"]["text"] for b in flat if "copy_text" in b]
                callbacks = [b["callback_data"] for b in flat if "callback_data" in b]
                # every suggestion is a copy button whose text parses cleanly
                self.assertEqual(len(copies), len(suggestions.scripts(profile, page)) + 1)
                for text in copies:
                    self.assertTrue(text.startswith("gk: "))
                    self.assertLessEqual(len(text), 256)
                    found = commands.script_words(text)
                    self.assertIsNotNone(found, text)
                    self.assertEqual(found[1], [], text)
                    for env in re.findall(r"\benv (\d+)", text):
                        self.assertLessEqual(int(env), suggestions.ENV_MAX, text)
                # only control callbacks remain (more-page, commands)
                self.assertTrue(all(len(c.encode()) <= 64 for c in callbacks))
                result = json.loads(bot.recipe_keyboard("en", profile, page, "audio", edit_words=["seed 17", "slice *2 env 44", "grid 2 fill"]))["inline_keyboard"]
                rflat = [b for row in result for b in row]
                rcallbacks = [b["callback_data"] for b in rflat if "callback_data" in b]
                self.assertEqual(rcallbacks, ["ag", "au", "next:analyse", "cm", "how", "next:reshape", "cq"])
                rcopies = [b["copy_text"]["text"] for b in rflat if "copy_text" in b]
                self.assertEqual(len(rcopies), len(suggestions.scripts(profile, page)) + 2)  # + edit + random
                for text in rcopies:
                    self.assertEqual(commands.script_words(text)[1], [], text)

    @patch.object(bot, "make_random_command", return_value="gk: grid 1")
    def test_copy_matches_the_draw_on_each_button(self, random_button):
        for kind in (None, "audio"):
            with patch.object(suggestions, "scripts", side_effect=[
                    (("reverse", "slice *3 | backwards"),)]) as draw:
                rows = json.loads(bot.recipe_keyboard("en", suggestions.Profile(3, 42, 0),
                                                      result_kind=kind))["inline_keyboard"]
                draw.assert_called_once()
                button = next(row[0] for row in rows if "slice *3" in row[0]["text"])
                self.assertEqual(button["copy_text"]["text"], "gk: slice *3 | backwards")

    def test_how_explores_without_queueing_or_saving_feedback(self):
        self.bot.suggest = Mock()
        def ask(text, lang="en", chat=123):
            self.bot.on_message({"chat": dict(self.chat, id=chat), "text": text,
                                 "from": {"language_code": lang}})
            call = self.bot.say.call_args
            return call.args[1], [row[0]["copy_text"]["text"] if "copy_text" in row[0] else row[0]["callback_data"] for row in
                                  json.loads(call.kwargs["markup"])["inline_keyboard"]]
        menu = ask("/how")[1]
        self.assertIn("how:shuffle", menu)
        self.assertIn("how:mirror", menu)
        self.assertIn("how:stretch", menu)
        self.press("how")
        self.assertIn("how:shuffle", self.bot.say.call_args.kwargs["markup"])
        self.press("how:shuffle")
        self.assertIn("pick random", self.bot.say.call_args.args[1])
        for lang in ("en", "ru"):
            for action in ask("/how", lang)[1]:
                example = "/how " + strings.t(lang, "try_" + action.split(":")[1])
                body, copies = ask(example, lang)
                self.assertEqual(len(set(copies)), 2)
                for command in copies:
                    self.assertIn(command, body)
                    self.assertLessEqual(len(command), 256)
                    self.assertEqual(commands.script_words(command)[1], [])
        for unknown in ("do not shuffle phrases", "reverse | seed 90", "???"):
            self.assertEqual(ask("/how " + unknown)[1], menu)
        self.bot.epoch[123] = 2
        profile = suggestions.Profile(4, 50, 0)
        self.bot.remember_profile(123, 2, profile)
        self.bot.remember_profile(123, 1, suggestions.Profile(1, 32, 1))
        question = "/how How do I shuffle phrases?"
        self.assertIn("slice *4 env 50", ask(question)[1][0])
        self.assertNotIn("env 50", ask(question, chat=456)[1][0])
        with patch.object(bot.time, "monotonic", return_value=bot.time.monotonic() + 3601):
            self.assertNotIn("env 50", ask(question)[1][0])
        self.bot.suggest.assert_not_called()
        self.bot.enqueue.assert_not_called()
        self.bot.remember_profile(123, 2, profile)
        self.bot.on_message(self.source)
        self.assertNotIn("env 50", ask(question)[1][0])


    def test_a_plain_phrase_request_answers_like_how(self):
        # Suggestion #1: "shuffle phrases" typed without /how should return gk commands.
        self.bot.on_message({"chat": self.chat, "text": "shuffle phrases", "from": {"language_code": "en"}})
        body = self.bot.say.call_args.args[1]
        self.assertIn("slice", body)
        self.assertIn("pick random", body)
        self.bot.enqueue.assert_not_called()
        self.bot.on_message({"chat": self.chat, "text": "less choppy", "from": {"language_code": "ru"}})
        self.assertIn("grid", self.bot.say.call_args.args[1])
        # Ordinary words are untouched: no direction match, the usual reply stays.
        self.bot.say.reset_mock()
        self.bot.on_message({"chat": self.chat, "text": "hello there", "from": {"language_code": "en"}})
        self.assertTrue(self.bot.say.call_args.args[1].startswith(strings.t("en", "not_understood")))
        self.assertIn("hello there", self.bot.say.call_args.args[1])

    def test_new_source_queues_audio_analysis(self):
        self.bot.on_message(self.source)
        self.bot.enqueue.assert_called_once_with(123, self.source, [], "suggest", True, [], "en", None)
        self.bot.say.assert_not_called()

    def test_source_with_plain_caption_queues_analysis(self):
        for caption in ("great track", "Pick me up", "Mix tape", "Slice of life", "Speed it up",
                        "Grid of 9", "my slow song", "slow down", "shuffle phrases", "less choppy",
                        "mirror", "stretch", "slice"):
            with self.subTest(caption=caption):
                self.bot.enqueue.reset_mock()
                msg = {**self.source, "caption": caption}
                self.bot.on_message(msg)
                self.bot.enqueue.assert_called_once_with(123, msg, [], "suggest", True, [], "en", None)
                self.bot.say.assert_not_called()

    def test_link_with_prose_caption_queues_analysis(self):
        msg = {"chat": self.chat, "message_id": 44, "text": "https://youtu.be/example Pick me up"}
        self.bot.on_message(msg)
        self.bot.enqueue.assert_called_once_with(123, msg, [], "suggest", True, [], "en", None)
        self.bot.say.assert_not_called()

    def test_source_with_command_shorthand_still_runs(self):
        self.bot.on_message({**self.source, "caption": "bembe slow"})
        self.assertEqual(self.bot.enqueue.call_args.args[2], ["grid 1", "pat bembe", "stretch 0.8"])
        self.assertEqual(self.bot.enqueue.call_args.args[3], "script")
        self.bot.enqueue.reset_mock()
        self.bot.on_message({**self.source, "caption": "slice /3 | grid 2"})
        self.assertEqual(self.bot.enqueue.call_args.args[2], ["slice /3", "grid 2"])
        self.assertEqual(self.bot.enqueue.call_args.args[3], "script")
        self.bot.enqueue.reset_mock()
        self.bot.on_message({**self.source, "caption": "slice 250ms env 8%"})
        self.assertEqual(self.bot.enqueue.call_args.args[2], ["slice 250ms env 8%"])
        self.assertEqual(self.bot.enqueue.call_args.args[3], "script")

    def test_source_with_failed_script_caption_reports_dropped(self):
        for caption in ('gk: acc "0, -6"', "l 999999"):
            with self.subTest(caption=caption):
                self.bot.say.reset_mock()
                self.bot.enqueue.reset_mock()
                self.bot.on_message({**self.source, "caption": caption})
                self.bot.enqueue.assert_not_called()
                body = self.bot.say.call_args.args[1]
                self.assertTrue(body.startswith(strings.t("en", "not_understood")), body)

    def test_audio_control_word_is_stripped_before_script_parsing(self):
        cases = {
            "audio grid 4 @ 75..100": ["grid 4 @ 75..100"],
            "grid 4 @ 75..100 audio": ["grid 4 @ 75..100"],
            "gk: audio grid 4 @ 75..100": ["grid 4 @ 75..100"],
            "audio grid 1 | backwards 0.5 @ 25..50": ["grid 1", "backwards 0.5 @ 25..50"],
            "audio slice *2 | grid 2 fill": ["slice *2", "grid 2 fill"],
        }
        for caption, expected in cases.items():
            with self.subTest(caption=caption):
                self.bot.enqueue.reset_mock()
                msg = {**self.source, "caption": caption}
                self.bot.on_message(msg)
                self.bot.enqueue.assert_called_once_with(123, msg, expected, "script", True, [], "en", "amc_script")
                self.bot.say.assert_not_called()
        self.bot.enqueue.reset_mock()
        msg = {**self.source, "caption": "audio gk: detect slower"}
        self.bot.on_message(msg)
        self.bot.enqueue.assert_called_once_with(123, msg, ["detect:slower:0"], "detect", True, [], "en", "analyse")

    def test_local_request_strips_the_audio_control_word(self):
        first, link, words, dropped, mode, audio_only = bot.local_request("clip.mp4 audio grid 4 @ 75..100")
        self.assertEqual((first, link, words, dropped, mode, audio_only),
                         ("clip.mp4", None, ["grid 4 @ 75..100"], [], "script", True))
        first, link, words, dropped, mode, audio_only = bot.local_request(
            "https://youtu.be/jNQXAC9IVRw audio grid 1 | backwards 0.5 @ 25..50")
        self.assertEqual((first, link, words, dropped, mode, audio_only),
                         ("https://youtu.be/jNQXAC9IVRw", "https://youtu.be/jNQXAC9IVRw",
                          ["grid 1", "backwards 0.5 @ 25..50"], [], "script", True))
        first, link, words, dropped, mode, audio_only = bot.local_request("clip.mp4 grid 4 @ 75..100 audio")
        self.assertEqual((words, dropped, mode, audio_only), (["grid 4 @ 75..100"], [], "script", True))
        first, link, words, dropped, mode, audio_only = bot.local_request("clip.mp4 audio detect slower")
        self.assertEqual((words, dropped, mode, audio_only), (["detect:slower:0"], [], "detect", True))

    def test_lone_detect_runs_a_detect_pass_on_the_latest_mix(self):
        self.bot.last[123] = (time.time(), self.source)
        self.bot.on_message({"chat": self.chat, "text": "gk: detect", "from": {"language_code": "en"}})
        self.bot.enqueue.assert_called_once_with(123, self.source, [], "detect", False, [], "en", "analyse", follow=True)
        self.bot.enqueue.reset_mock()
        self.bot.on_message({"chat": self.chat, "text": "detect slower", "from": {"language_code": "en"}})
        self.bot.enqueue.assert_called_once_with(123, self.source, ["detect:slower:0"], "detect", False, [], "en",
                                                 "analyse", follow=True)
        self.bot.enqueue.reset_mock()
        self.bot.on_message({"chat": self.chat, "text": "gk: detect reverse 1 audio", "from": {"language_code": "en"}})
        self.bot.enqueue.assert_called_once_with(123, self.source, ["detect:reverse:1"], "detect", True, [], "en",
                                                 "analyse", follow=True)
        self.bot.say.assert_not_called()

    def test_lone_detect_with_a_fresh_source_renders_that_source(self):
        msg = {**self.source, "caption": "gk: detect"}
        self.bot.on_message(msg)
        self.bot.enqueue.assert_called_once_with(123, msg, [], "detect", False, [], "en", "analyse")
        self.bot.say.assert_not_called()
        self.assertIs(self.bot.last[123][1], msg)

    def test_lone_detect_without_any_source_asks_for_one(self):
        with patch.object(self.bot, "remembered", return_value=None):
            self.bot.on_message({"chat": self.chat, "text": "gk: detect", "from": {"language_code": "en"}})
        self.assertEqual(self.bot.say.call_args.args[1], strings.t("en", "nice_command"))
        self.bot.enqueue.assert_not_called()

    def test_more_ideas_keeps_the_source_and_shows_other_scripts(self):
        profile = suggestions.Profile(3, 48, 0)
        first = json.loads(bot.recipe_keyboard("en", profile))["inline_keyboard"]
        more_button = next(b for row in first for b in row if b.get("callback_data", "").startswith("ideas:"))
        self.press(more_button["callback_data"], reply_to_message=self.source)
        second = json.loads(self.bot.say.call_args.kwargs["markup"])["inline_keyboard"]
        first_ids = {b["callback_data"] for row in first for b in row if "callback_data" in b}
        second_ids = {b["callback_data"] for row in second for b in row if "callback_data" in b}
        self.assertEqual(len(first_ids), 4)
        self.assertEqual(len(second_ids), 4)
        self.assertFalse((first_ids & second_ids) - {"cm", "reshape", "cq", "how"})  # pages differ; chrome shared
        self.assertEqual(self.bot.say.call_args.kwargs["reply_to"], 42)
        self.bot.enqueue.assert_not_called()

    def test_legacy_recipe_and_more_buttons_reanalyse_the_original_source(self):
        for callback in ("styles", "more:pulse", "recipe:3:pulse"):
            with self.subTest(callback=callback):
                self.bot.enqueue.reset_mock()
                self.press(callback, reply_to_message=self.source)
                self.bot.enqueue.assert_called_once_with(123, self.source, [], "suggest", True, [], "en", None, follow=True)

    def test_recipe_targets_its_original_source_after_new_upload(self):
        self.bot.on_message({**self.source, "message_id": 43})
        self.bot.enqueue.reset_mock()
        self.press("g:slice *2 env 44|grid 2|pick random", reply_to_message=self.source)
        self.bot.enqueue.assert_called_once_with(123, self.source, ["slice *2 env 44", "grid 2", "pick random"],
                                                 "script", False, [], "en", "gk_intro", follow=True)

    def test_intro_tap_without_reply_falls_back_to_remembered_source(self):
        self.bot.on_message(self.source)
        self.bot.enqueue.reset_mock()
        self.press("g:slice *2 env 44|grid 2|pick random")
        self.bot.enqueue.assert_called_once_with(123, self.source, ["slice *2 env 44", "grid 2", "pick random"],
                                                 "script", False, [], "en", "gk_intro", follow=True)

    def test_repeat_keeps_the_seed_and_sound_only_keeps_it_too(self):
        words = ["seed 80039", "slice /4 env 36", "grid 3 fill", "pick random", "speed 0.85"]
        for callback, extra, audio_only in (("ag", {}, True),
                                            ("ag", {"video": {"file_id": "v"}}, False),
                                            ("au", {}, True)):
            with self.subTest(callback=callback, extra=bool(extra)):
                self.bot.enqueue.reset_mock()
                self.press(callback, caption="gk: " + " | ".join(words),
                           reply_to_message=self.source, **extra)
                used = self.bot.enqueue.call_args.args
                self.assertEqual(used[2], words)
                self.assertEqual(used[4], audio_only)

    def test_last_generation_edit_button_still_preserves_seed_on_its_previous_input(self):
        words = ["seed 17", "slice *2 env 44", "grid 2 fill"]
        self.press("edit:backwards", caption="gk: " + " | ".join(words), reply_to_message=self.source)
        self.bot.enqueue.assert_called_once_with(123, self.source, [*words, "backwards 0.25"],
                                                 "script", True, [], "en", "gk_edit", follow=True)

    def test_next_pass_detects_fresh_on_the_returned_file(self):
        result = {"audio": {"file_id": "returned"}, "message_id": 45, "from": {"is_bot": True},
                  "reply_to_message": self.source}
        self.press("next:analyse", **result)
        used = self.bot.enqueue.call_args.args
        self.assertEqual(used[1]["audio"]["file_id"], "returned")
        self.assertEqual(used[2:5], ([], "detect", True))
        self.assertEqual(used[-1], "analyse")

    def test_legacy_next_pass_script_still_runs_explicitly(self):
        self.press("next:g:slice /3|grid 1 fill",
                   audio={"file_id": "returned"}, message_id=45, **{"from": {"is_bot": True}})
        used = self.bot.enqueue.call_args.args
        self.assertEqual(used[2:4], (["slice /3", "grid 1 fill"], "script"))

    def test_edit_hidden_when_the_script_is_full(self):
        self.assertIsNone(bot.script_edit(["snap"] * commands.SCRIPT_MAX_STATEMENTS))
        self.assertIsNone(bot.script_edit(["pat tresillo", "backwards 0.25", "stretch 0.8"]))

    def test_edit_is_never_cut_by_the_copy_text_limit(self):
        # A long user script (up to 300 chars) can pass fits_script_menu yet the
        # copy button would cut copy_text at 256, dropping the edit mid-word.
        wide = ["mix \"pat bembe | gain 0.5\""] * 7 + ["grid 1"] * 3 + ["gain 0.5"]
        self.assertLessEqual(len(bot.edit_command(wide, ("stretch", "stretch 0.8"))), 256)
        self.assertGreater(len(bot.edit_command(wide, ("backwards", "backwards 0.25"))), 256)
        self.assertEqual(bot.script_edit(wide), ("stretch", "stretch 0.8"))
        full = ["mix \"pat bembe | gain 0.5\""] * 5 + ["pat tresillo cyc 1"] * 6
        self.assertIsNone(bot.script_edit(full))
        rows = json.loads(bot.recipe_keyboard("en", None, result_kind="audio", edit_words=wide))["inline_keyboard"]
        texts = [b["copy_text"]["text"] for row in rows for b in row if "copy_text" in b]
        self.assertTrue(any(t.endswith("| stretch 0.8") for t in texts))
        self.assertTrue(all(t.count("| stretch 0.8") == 1 for t in texts if t.endswith("| stretch 0.8")))

    def test_link_can_carry_a_script(self):
        source = {"chat": self.chat, "message_id": 44,
                  "text": "https://youtu.be/example\ngk: slice 180 | euclid 3 8"}
        self.bot.on_message(source)
        self.bot.enqueue.assert_called_once_with(123, source, ["slice 180", "euclid 3 8"],
                                                 "script", False, [], "en", "amc_script")


class OutputCacheTests(unittest.TestCase):
    def test_last_result_per_chat_replaces_earlier_and_expires(self):
        now = Mock(return_value=100.0)
        cache = OutputCache(ttl=10, limit=12, now=now)
        with TemporaryDirectory() as temp:
            first, second, out = Path(temp) / "first.mp4", Path(temp) / "second.mp4", Path(temp) / "next.mp4"
            first.write_bytes(b"first"), second.write_bytes(b"second")
            cache.put(123, first)
            cache.put(123, second)
            self.addCleanup(cache.directory.cleanup)
            first.unlink(), second.unlink()
            self.assertEqual(cache.get(123, out), out)
            self.assertEqual(out.read_bytes(), b"second")
            self.assertEqual(len(list(Path(cache.directory.name).iterdir())), 1)
            self.assertIsNone(cache.get(456, out))
            now.return_value = 110
            self.assertIsNone(cache.get(123, out))
            self.assertFalse(list(Path(cache.directory.name).iterdir()))

    def test_bot_result_job_uses_last_cached_output(self):
        harness = bot.Bot.__new__(bot.Bot)
        harness.lock = bot.threading.Lock()
        harness.last = {}
        harness.count = Mock()
        harness.output_cache = OutputCache(ttl=60, limit=100)
        harness.epoch = {}
        harness.profiles = {}
        harness.current_files = CurrentFileStore(Path(tempfile.gettempdir()) / "gk-test-current")
        self.addCleanup(harness.output_cache.directory.cleanup) if harness.output_cache.directory else None
        with TemporaryDirectory() as temp:
            original = Path(temp) / "orig.bin"
            original.write_bytes(b"original")
            cached = Path(temp) / "cached.bin"
            cached.write_bytes(b"cached-result")
            harness.output_cache.put(123, cached)
            self.addCleanup(harness.output_cache.directory.cleanup)
            seen = {}
            harness.fetch_file = Mock(side_effect=AssertionError("telegram fetch must not run"))
            harness.say = Mock(return_value={"message_id": 9})
            harness.quietly = Mock()
            delivered = {"audio": {"file_id": "new"}, "message_id": 50}
            harness.api = Mock(return_value=delivered)
            def fake_mix(src, words, mode, want_video, as_voice, work, status=lambda s: None):
                seen["src_bytes"] = Path(src).read_bytes()
                out = work / "out.mp3"
                out.write_bytes(b"rendered")
                return out, "audio", ["seed 1"], []
            with patch.object(bot, "make_mix", fake_mix), \
                 patch.object(bot, "source_profile", lambda p: None):
                result = harness.work(123, {"message_id": 7, "from": {"is_bot": True},
                                           "audio": {"file_id": "older", "file_size": 999}},
                                      [], "rw", True, [], 1, "en", 0.0, 0, True)
            self.assertEqual(result, "audio")
            self.assertEqual(seen["src_bytes"], b"cached-result")

    def test_detect_pass_profiles_this_pass_input_not_the_output(self):
        harness = bot.Bot.__new__(bot.Bot)
        harness.lock = bot.threading.Lock()
        harness.last = {}
        harness.count = Mock()
        harness.output_cache = OutputCache(ttl=60, limit=100)
        harness.epoch = {}
        harness.profiles = {}
        harness.current_files = CurrentFileStore(Path(tempfile.gettempdir()) / "gk-test-current")
        with TemporaryDirectory() as temp:
            cached = Path(temp) / "cached.bin"
            cached.write_bytes(b"cached-result")
            harness.output_cache.put(123, cached)
            self.addCleanup(harness.output_cache.directory.cleanup)
            profiled, mixed = [], {}
            harness.fetch_file = Mock(side_effect=AssertionError("telegram fetch must not run"))
            harness.say = Mock(return_value={"message_id": 9})
            harness.quietly = Mock()
            harness.api = Mock(return_value={"audio": {"file_id": "new"}, "message_id": 50})
            def fake_profile(path):
                profiled.append(Path(path).read_bytes())
                return suggestions.Profile(3, 44, 1)
            def fake_mix(src, words, mode, want_video, as_voice, work, status=lambda s: None):
                mixed["words"], mixed["mode"] = words, mode
                out = work / "out.mp3"
                out.write_bytes(b"rendered")
                return out, "audio", words, []
            with patch.object(bot, "make_mix", fake_mix), \
                 patch.object(bot, "source_profile", fake_profile):
                result = harness.work(123, {"message_id": 7, "from": {"is_bot": True},
                                           "audio": {"file_id": "older", "file_size": 999}},
                                      [], "detect", True, [], 1, "en", 0.0, 0, True)
            self.assertEqual(result, "audio")
            # execution profiles the input; the result menu profiles the output for labels
            self.assertEqual(profiled, [b"cached-result", b"rendered"])
            self.assertEqual(mixed["mode"], "script")
            self.assertEqual(commands.script_words("gk: " + " | ".join(mixed["words"]))[1], [])


    def test_four_follow_jobs_each_consume_previous_output(self):
        harness = bot.Bot.__new__(bot.Bot)
        harness.lock = bot.threading.Lock()
        harness.last = {}
        harness.epoch = {}
        harness.profiles = {}
        harness.current_files = CurrentFileStore(Path(tempfile.gettempdir()) / "gk-test-current")
        harness.count = Mock()
        harness.output_cache = OutputCache(ttl=60, limit=10_000)
        self.addCleanup(harness.output_cache.directory.cleanup) if harness.output_cache.directory else None
        taps = []
        with TemporaryDirectory() as temp:
            root = Path(temp)
            harness.say = Mock(return_value={"message_id": 9})
            harness.quietly = Mock()
            harness.fetch_file = Mock(side_effect=AssertionError("follow jobs must not fetch"))
            counter = {"n": 0}
            def fake_api(method, fields=None, upload=None, timeout=120):
                counter["n"] += 1
                return {"audio": {"file_id": f"r{counter['n']}"}, "message_id": 50 + counter["n"]}
            harness.api = fake_api
            def fake_mix(src, words, mode, want_video, as_voice, work, status=lambda s: None):
                taps.append(Path(src).read_bytes())
                out = work / "out.mp3"
                out.write_bytes(f"pass-{len(taps)}".encode())
                return out, "audio", ["seed 1"], []
            with patch.object(bot, "make_mix", fake_mix), \
                 patch.object(bot, "source_profile", lambda p: None):
                # first pass anchored to the user upload, then four follows
                first = root / "upload.bin"
                first.write_bytes(b"pass-0")
                harness.output_cache.put(123, first)
                self.addCleanup(harness.output_cache.directory.cleanup)
                for i in range(4):
                    tap = {"message_id": 7 + i, "from": {"is_bot": True},
                           "audio": {"file_id": "older", "file_size": 999}}
                    harness.work(123, tap, [], "rw", True, [], 1, "en", float(i), 0, True)
            self.assertEqual(taps, [b"pass-0", b"pass-1", b"pass-2", b"pass-3"])


    def test_link_follow_job_downloads_link_not_stored_file(self):
        harness = bot.Bot.__new__(bot.Bot)
        harness.lock = bot.threading.Lock()
        harness.last = {}
        harness.epoch = {}
        harness.profiles = {}
        harness.output_cache = OutputCache(ttl=60, limit=1000)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            harness.current_files = CurrentFileStore(root / "current")
            stored = root / "stored.bin"
            stored.write_bytes(b"OLD-STORED")
            harness.current_files.put(123, stored)
            seen = {}
            harness.say = Mock(return_value={"message_id": 9})
            harness.quietly = Mock()
            harness.api = Mock(return_value={"audio": {"file_id": "n"}, "message_id": 50})
            def fake_fetch_link(link, work, audio_only):
                seen["link"] = link
                got = work / "link.bin"
                got.write_bytes(b"FROM-LINK")
                return got
            def fake_mix(src, words, mode, want_video, as_voice, work, status=lambda s: None):
                seen["bytes"] = Path(src).read_bytes()
                out = work / "out.mp3"
                out.write_bytes(b"rendered")
                return out, "audio", ["seed 1"], []
            with patch.object(bot, "make_mix", fake_mix), \
                 patch.object(bot, "source_profile", lambda p: None), \
                 patch.object(bot, "fetch_link", fake_fetch_link):
                harness.work(123, {"message_id": 7, "text": "https://youtu.be/abc gk: slice *2 | grid 2 fill"},
                             ["slice *2", "grid 2 fill"], "script", False, [], 1, "en", 0.0, 0, True)
            self.assertEqual(seen["link"], "https://youtu.be/abc")
            self.assertEqual(seen["bytes"], b"FROM-LINK")


class TimelineTests(unittest.TestCase):
    def test_grain_log_plays_windows_back_to_back(self):
        out, total = video.timeline_from_grains("0 100 50\n1 300 40\n")
        self.assertEqual(out, [(0, 100, 50, False), (50, 300, 40, False)])
        self.assertEqual(total, 90)

    def test_grain_log_orders_by_window(self):
        out, _ = video.timeline_from_grains("1 300 40\n0 100 50\n")
        self.assertEqual([o[1] for o in out], [100, 300])

    def test_edit_list_marks_reversed_cuts(self):
        out, total = video.timeline_from_edits("0 0 0\n100 500 1\n200 900 0\n")
        self.assertEqual(out, [(0, 0, 100, False), (100, 500, 100, True), (200, 900, 100, False)])
        self.assertEqual(total, 300)

    def test_close_layered_hits_share_one_cut(self):
        out, total = video.timeline_from_edits("0 0 0\n10 50 0\n200 900 0\n")
        self.assertEqual(out, [(0, 0, 200, False), (200, 900, 200, False)])
        self.assertEqual(total, 400)

    def test_empty_edit_list(self):
        self.assertEqual(video.timeline_from_edits(""), ([], 0))

    def test_frame_time_is_output_time_not_rescaled_by_estimated_total(self):
        # gk logs place_ms in output time (stretch included); a timeline total shorter than the
        # mix (last grain clipped at the source end) must not speed the picture clock up.
        timeline = [(0, 100, 1000, False), (1000, 5000, 1000, False)]
        frames = list(video.frame_cuts(timeline, 2.0))
        self.assertEqual(len(frames), 48)
        self.assertEqual(frames[0][0], 100)
        self.assertEqual(frames[24][0], 5000)  # exactly at place 1000 ms
        self.assertEqual(frames[47][3], 47 * 1000 / video.FPS - 1000)


class QueueTests(unittest.TestCase):
    def setUp(self):
        self.bot = bot.Bot.__new__(bot.Bot)
        self.bot.lock = bot.threading.Lock()
        self.bot.jobs = bot.queue.Queue()
        self.bot.pending = 0
        self.bot.last = {}
        self.bot.epoch = {}
        self.bot.profiles = {}
        self.bot.current_files = CurrentFileStore(Path(tempfile.gettempdir()) / "gk-test-current")
        self.bot.say = Mock(return_value={"message_id": 1})
        self.bot.count = Mock()

    def test_same_chat_can_queue_past_the_old_caps(self):
        for i in range(24):
            self.bot.enqueue(123, {"message_id": i}, [], "rw", False, [], "en", "rw")
        self.assertEqual(self.bot.pending, 24)
        self.assertEqual(self.bot.jobs.qsize(), 24)
        self.bot.say.assert_called_with(123, strings.t("en", "in_queue", ahead=23))
        for i in range(24):
            job = self.bot.jobs.get_nowait()
            self.assertEqual(job[1]["message_id"], i)
            self.bot.finish_job()
        self.assertEqual(self.bot.pending, 0)

    def test_failed_acknowledgment_releases_pending_count(self):
        self.bot.say.side_effect = OSError("temporary send failure")
        with self.assertRaises(OSError):
            self.bot.enqueue(123, {}, [], "rw", False, [], "en", "rw")
        self.assertEqual(self.bot.pending, 0)
        self.assertTrue(self.bot.jobs.empty())


class LanguageTests(unittest.TestCase):
    """Every sentence has an English and a Russian text; the language follows the sender's language_code."""

    def test_sender_language(self):
        self.assertEqual(strings.lang_of({"language_code": "ru"}), "ru")
        self.assertEqual(strings.lang_of({"language_code": "ru-RU"}), "ru")
        self.assertEqual(strings.lang_of({"language_code": "en"}), "en")
        self.assertEqual(strings.lang_of({}), "en")
        self.assertEqual(strings.lang_of(None), "en")

    def test_every_key_has_both_texts(self):
        for key, (english, russian) in strings.TEXT.items():
            self.assertTrue(english.strip(), key)
            self.assertTrue(russian.strip(), key)

    def test_russian_is_used_only_for_russian(self):
        self.assertEqual(strings.t("en", "failed"), "That one failed. Try another file or style.")
        self.assertIn("Не получилось", strings.t("ru", "failed"))

    def test_names_are_filled_in_both_languages(self):
        self.assertIn("ahead", strings.t("en", "in_queue", ahead=3))
        self.assertIn("3", strings.t("ru", "in_queue", ahead=3))
        self.assertIn("Telegram sendAudio: no", strings.t("en", "telegram_error", method="sendAudio", description="no"))

    def test_every_key_the_bot_uses_exists(self):
        import re
        from pathlib import Path
        source = (Path(__file__).parent / "bot.py").read_text()
        used = set(re.findall(r'Refused\("(\w+)"', source)) | set(re.findall(r'status\("(\w+)"\)', source))
        used |= set(re.findall(r'self\.say\(chat, strings\.t\(lang, "(\w+)"', source))
        used |= set(re.findall(r'strings\.t\(lang, "(\w+)"', source))
        self.assertTrue(used)
        used = {k for k in used if not k.endswith("_")}  # "menu_" and "style_" are built from a suffix; tested below
        self.assertEqual(sorted(k for k in used if k not in strings.TEXT), [])

    def test_style_labels_exist_for_every_button(self):
        for key in bot.STYLES:
            self.assertIn("style_" + key, strings.TEXT)
        for page in (0, 1):
            for key, _ in suggestions.scripts(suggestions.Profile(2, 44, 0), page):
                self.assertIn("idea_" + key, strings.TEXT)
        for key in ("start", "styles", "commands", "help", "suggest"):
            self.assertIn("menu_" + key, strings.TEXT)


class LinkErrorTests(unittest.TestCase):
    """A failed download says why, in words the user can act on, and never echoes the link or a title."""

    def test_yt_dlp_lines_map_to_their_cause(self):
        cases = {
            "ERROR: [youtube] xyz: Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies for the authentication": "link_blocked",
            "ERROR: [youtube] xyz: Private video. Sign in if you've been granted access": "link_private",
            "ERROR: [youtube] xyz: Sign in to confirm your age. This video may be inappropriate": "link_private",
            "ERROR: [youtube] xyz: Video unavailable. This live event will begin in 2 hours": "link_live",
            "ERROR: [youtube] xyz: The uploader has not made this video available in your country": "link_region",
            "ERROR: [youtube] xyz: Requested format is not available. Use --list-formats": "link_format",
            "ERROR: [youtube] xyz: This video is unavailable": "link_gone",
            "ERROR: [youtube] xyz: something new": "link_failed",
        }
        for line, key in cases.items():
            self.assertEqual(bot.link_error_key(line), key, line)

    def test_the_link_itself_is_never_classified_in(self):
        self.assertEqual(bot.link_error_key(""), "link_failed")

    def test_a_link_quoted_in_a_sentence_is_trimmed_to_the_url(self):
        """Users paste a link with a period, comma or bracket around it; yt-dlp needs the bare URL."""
        cases = {
            "https://youtu.be/jNQXAC9IVRw.": ("https://youtu.be/jNQXAC9IVRw", " "),
            "<https://youtu.be/jNQXAC9IVRw>": ("https://youtu.be/jNQXAC9IVRw", " "),
            "(https://youtu.be/jNQXAC9IVRw)": ("https://youtu.be/jNQXAC9IVRw", " "),
            "«https://youtu.be/jNQXAC9IVRw»": ("https://youtu.be/jNQXAC9IVRw", " "),
            "https://youtu.be/jNQXAC9IVRw, grid 2": ("https://youtu.be/jNQXAC9IVRw", "  grid 2"),
            "listen https://youtu.be/jNQXAC9IVRw. slow down": ("https://youtu.be/jNQXAC9IVRw",
                                                                   "listen   slow down"),
            "https://www.youtube.com/watch?v=jNQXAC9IVRw&t=10s": (
                "https://www.youtube.com/watch?v=jNQXAC9IVRw&t=10s", " "),
        }
        for text, (link, words) in cases.items():
            self.assertEqual(bot.find_link(text), link, text)
            self.assertEqual(bot.words_of(text), words, text)
            self.assertEqual(bot.local_request(text)[1], link, text)
        with self.assertRaises(bot.Refused) as caught:
            bot.find_link("https://example.com/x.")
        self.assertEqual(caught.exception.key, "only_links")

    def test_local_request_keeps_the_whole_script_after_a_link(self):
        first, link, words, dropped, mode, audio_only = bot.local_request(
            "https://youtu.be/jNQXAC9IVRw gk: seed 7 | slice /2 | grid 2 fill | pick random")
        self.assertEqual(first, "https://youtu.be/jNQXAC9IVRw")
        self.assertEqual(link, "https://youtu.be/jNQXAC9IVRw")
        self.assertEqual(words, ["seed 7", "slice /2", "grid 2 fill", "pick random"])
        self.assertEqual(dropped, [])
        self.assertEqual(mode, "script")
        self.assertFalse(audio_only)
        first, link, words, dropped, mode, audio_only = bot.local_request(
            "https://youtu.be/jNQXAC9IVRw gk: detect slower")
        self.assertEqual((link, words, dropped, mode, audio_only),
                         ("https://youtu.be/jNQXAC9IVRw", ["detect:slower:0"], [], "detect", False))
        first, link, words, dropped, mode, audio_only = bot.local_request("https://youtu.be/jNQXAC9IVRw detect")
        self.assertEqual((words, dropped, mode), ([], [], "detect"))

    def test_fetch_link_refuses_with_the_cause_and_hides_the_output(self):
        link = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        detail = "ERROR: [youtube] dQw4w9WgXcQ: Private video. Sign in if you've been granted access"
        with TemporaryDirectory() as tmp, patch("bot.run", side_effect=bot.CommandError("yt-dlp", detail)):
            with self.assertRaises(bot.Refused) as caught:
                bot.fetch_link(link, Path(tmp), False)
        self.assertEqual(caught.exception.key, "link_private")
        self.assertNotIn("dQw4w9WgXcQ", caught.exception.text("en"))

    def test_run_keeps_only_the_last_diagnostic_line(self):
        failed = Mock(returncode=1, stdout="", stderr="WARNING: old\nERROR: first\nERROR: the reason\n")
        with patch("bot.subprocess.run", return_value=failed):
            with self.assertRaises(bot.CommandError) as caught:
                bot.run(["yt-dlp", "x"])
        self.assertEqual(caught.exception.tool, "yt-dlp")
        self.assertEqual(caught.exception.detail, "ERROR: the reason")


class VideoBitrateTests(unittest.TestCase):
    """The video's maxrate keeps a worst-case 5-minute result under the 49 MB output limit."""

    def test_short_clips_keep_the_ceiling(self):
        self.assertEqual(video.video_maxrate_k(60), 1100)
        self.assertEqual(video.video_maxrate_k(0), 1100)

    def test_five_minutes_worst_case_is_under_40_mb(self):
        k = video.video_maxrate_k(300)
        self.assertTrue(850 <= k <= 950, k)
        worst_bytes = (k + video.AUDIO_KBPS) * 1000 / 8 * 300  # maxrate is a ceiling: this is the worst case
        self.assertLess(worst_bytes, 41_000_000)

    def test_never_below_the_floor(self):
        self.assertEqual(video.video_maxrate_k(10_000), 300)


class BotDataTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.data = BotData(self.directory)
        self.now = int(time.time())
        with patch.object(Path, "read_text", return_value="fake-token"):
            self.bot = bot.Bot()
        self.bot.data = self.data
        self.bot.say = Mock(return_value={"message_id": 1})
        with patch("bot.time.time", return_value=self.now):
            self.bot.record_poll()

    def observe(self, method, now):
        out = io.StringIO()
        with redirect_stdout(out):
            code = method(now)
        return code, out.getvalue()

    def message(self, text, chat_type="private"):
        return {"chat": {"id": 42424242, "type": chat_type}, "text": text, "message_id": 2,
                "from": {"language_code": "ru"}}

    def test_suggestion_routes_opaque_text_and_counts_without_exposing_it(self):
        idea = "Добавьте эффект https://example.org/link\nnext line"
        self.bot.on_message(self.message("/suggest"))
        self.assertIn("Напишите /suggest", self.bot.say.call_args.args[1])
        self.bot.on_message(self.message("/suggest " + "x" * (SUGGESTION_MAX + 1)))
        self.assertIn("Сократите", self.bot.say.call_args.args[1])
        self.bot.on_message(self.message("/suggest group post", "group"))
        self.bot.on_message(self.message("/suggest@gk_bot " + idea))
        self.bot.on_message(self.message("/suggest " + idea))
        self.assertIn("Спасибо", self.bot.say.call_args.args[1])
        self.assertTrue(self.bot.jobs.empty())
        code, evidence = self.observe(self.data.inbox, self.now)
        self.assertEqual(code, 2)
        self.assertEqual(evidence.strip(), "1 GK bot suggestions pending review.")
        _, private = self.observe(lambda now: self.data.inbox(now, show=True), self.now)
        self.assertIn("Добавьте эффект", private)
        self.assertIn(r"\nnext line", private)
        self.assertNotIn("42424242", private)
        self.assertEqual(self.data.review(1), 0)
        self.assertEqual(self.observe(self.data.inbox, self.now)[0], 0)

    def test_inbox_full_and_retention(self):
        with patch("bot_data.INBOX_MAX", 1):
            self.assertEqual(self.data.suggest("first", self.now), "suggest_saved")
            self.assertEqual(self.data.suggest("second", self.now), "suggest_busy")
        later = self.now + SUGGESTION_DAYS * 86400
        self.data.poll(later)
        self.assertEqual(self.observe(self.data.inbox, later)[0], 0)
        self.assertEqual(self.data.suggest("second", later), "suggest_saved")
        self.assertEqual(self.data.review(2), 0)

    def test_usage_keeps_only_categories_and_expires(self):
        with patch("bot.time.time", return_value=self.now):
            self.bot.on_message(self.message("https://youtu.be/private-source amc bembe"))
        job = self.bot.jobs.get_nowait()
        self.bot.work = Mock(return_value="audio")
        self.bot.jobs = Mock()
        self.bot.jobs.get.side_effect = [job, StopIteration]
        with patch("bot.time.time", return_value=self.now), self.assertRaises(StopIteration):
            self.bot.worker()
        code, summary = self.observe(self.data.usage, self.now)
        self.assertEqual(code, 0)
        for metric in ("link=1", "amc_script=1", "audio=1"):
            self.assertIn(metric, summary)
        self.assertNotIn("private-source", summary)
        self.assertNotIn("42424242", summary)
        later = self.now + USAGE_DAYS * 86400
        self.data.poll(later)
        self.assertIn("amc_script=0", self.observe(self.data.usage, later)[1])
        self.assertEqual(self.observe(self.data.usage, later + POLL_MAX_AGE + 1)[0], 3)

    def test_broken_store_preserves_normal_chat_and_does_not_acknowledge_suggestion(self):
        self.data.path.write_text("broken database")
        self.bot.on_message(self.message("/suggest unavailable"))
        self.assertIn("не удалось сохранить", self.bot.say.call_args.args[1])
        self.bot.on_message(self.message("https://youtu.be/private-source amc bembe"))
        self.assertFalse(self.bot.jobs.empty())
        for command in ("usage", "feedback"):
            with patch("sys.argv", ["bot_data", "--state-dir", str(self.directory), command]), redirect_stdout(io.StringIO()):
                self.assertEqual(main(), 3)
        self.data.path.unlink()
        with patch("sys.argv", ["bot_data", "--state-dir", str(self.directory), "feedback"]), redirect_stdout(io.StringIO()):
            self.assertEqual(main(), 3)
        self.assertFalse(self.data.path.exists())

    def test_state_dir_from_environment_like_the_bot(self):
        with patch.dict("os.environ", {"GK_BOT_STATE": str(self.directory)}):
            with patch("sys.argv", ["bot_data", "usage"]), redirect_stdout(io.StringIO()) as out:
                self.assertEqual(main(), 0)
        self.assertIn("GK bot usage", out.getvalue())



class ApiTests(unittest.TestCase):
    """A poll error keeps the transport's own words (never the token, which goes to curl on stdin)."""

    def bot(self):
        with patch.object(Path, "read_text", return_value="fake-token"):
            b = bot.Bot()
        b.token = "123:fake-token"
        return b

    @staticmethod
    def run_curl(stdout, stderr=""):
        return Mock(stdout=stdout, stderr=stderr, returncode=1)

    def test_job_error_log_names_refusal_key_or_failed_tool_never_user_content(self):
        b = self.bot()
        b.quietly = Mock()
        cases = [
            (bot.Refused("link_gone"), "job error: Refused link_gone"),
            (bot.gk_refusal("secret script rejected"), "job error: Refused no_mix_reason"),
            (bot.CommandError("yt-dlp", detail="/home/secret/link-title"), "job error: CommandError yt-dlp"),
            (ValueError("secret user text"), "job error: ValueError"),
        ]
        for error, expected in cases:
            err = io.StringIO()
            with redirect_stderr(err):
                b.report(1, error, "en")
            line = err.getvalue().splitlines()[0]
            self.assertEqual(line, expected)
            self.assertNotIn("secret", err.getvalue())
            self.assertNotIn("link-title", err.getvalue())

    def test_curl_stderr_is_kept_when_telegram_does_not_answer(self):
        b = self.bot()
        p = self.run_curl("", "curl: (28) Operation timed out after 70001 milliseconds")
        with patch("bot.subprocess.run", return_value=p) as run:
            with self.assertRaises(bot.Refused) as caught:
                b.api("getUpdates", {"offset": 0})
        self.assertEqual(caught.exception.names["description"],
                         "curl: (28) Operation timed out after 70001 milliseconds")
        self.assertNotIn("fake-token", str(run.call_args.args))  # stdin only, never the process list

    def test_telegram_description_wins_over_stderr(self):
        b = self.bot()
        p = self.run_curl('{"ok": false, "description": "Conflict: terminated by other getUpdates request"}',
                          "curl: something")
        with patch("bot.subprocess.run", return_value=p):
            with self.assertRaises(bot.Refused) as caught:
                b.api("getUpdates")
        self.assertEqual(caught.exception.names["description"], "Conflict: terminated by other getUpdates request")

    def test_missing_curl_is_a_refused_not_a_crash(self):
        b = self.bot()
        with patch("bot.subprocess.run", side_effect=FileNotFoundError(2, "No such file or directory", "curl")):
            with self.assertRaises(bot.Refused) as caught:
                b.api("getUpdates")
        self.assertEqual(caught.exception.names["description"], "curl: No such file or directory")

    def test_gk_notes_keep_only_note_lines_capped_for_the_caption(self):
        stderr = "wrote out.wav\nnote: 'layer' (dropped); use 'mix \"...\"'\nnote: 'slice 250%' (dropped)\n"
        notes = bot.gk_notes(stderr)
        self.assertEqual([strings.t("en", k, **n) for k, n in notes],
                         ["gk: 'layer' (dropped); use 'mix \"...\"'", "gk: 'slice 250%' (dropped)"])
        self.assertEqual(bot.gk_notes(""), [])
        long_note = "x " * 300
        clipped = bot.gk_notes("note: " + long_note)[0][1]["note"]
        self.assertTrue(clipped.endswith("…"))
        self.assertLessEqual(len(clipped), bot.NOTE_LIMIT + 1)
        self.assertEqual(clipped[:-1], long_note[:bot.NOTE_LIMIT].rsplit(" ", 1)[0])
        # the slice note that once lost "unchanged (dropped)" stays whole
        slice_note = ("slice takes a length in ms (slice 250), or /N or *N beats (slice /4), "
                      "with an optional env PCT 0-50 (slice 250 env 8), got extra word '1' "
                      "(write slice 1); the slice is unchanged (dropped)")
        self.assertEqual(bot.gk_notes("note: " + slice_note)[0][1]["note"], slice_note)

    def test_gk_refusal_keeps_the_reason_on_one_line(self):
        # a failed script must tell the user why gk refused it, not just "try another file"
        error = bot.gk_refusal("mute removed every grain: nothing to write\n")
        self.assertEqual(error.key, "no_mix_reason")
        self.assertEqual(error.text("en"), "I could not make a mix: mute removed every grain: nothing to write")
        self.assertIn("Не смог сделать микс:", error.text("ru"))
        self.assertEqual(len(bot.gk_refusal("a\nb" + "x" * 500).names["reason"]), 500)
        self.assertEqual(bot.gk_refusal("  ").key, "no_mix")
        detail = ("the script placed no grains: add a placement; nothing written "
                  "(the grain log /var/tmp/tmp.abc/grains.txt was not written)\n")
        self.assertEqual(bot.gk_refusal(detail).names["reason"],
                         "the script placed no grains: add a placement; nothing written")
        self.assertEqual(bot.gk_refusal("(the grain log /tmp/x was not written)").key, "no_mix")

    def test_gk_refusal_names_dropped_statements_before_the_reason(self):
        # #2812: a failed script kept only gk's last line, hiding why the statement was dropped.
        lines = [
            "note: 'slice /2 grid 2' (statement 1): slice is one statement: separate statements with '|' or a newline (e.g. 'slice /2 | grid 2'); the slice is unchanged (dropped)",
            "note: 'slice /2 grid 2' (statement 1): slice is one statement: separate statements with '|' or a newline (e.g. 'slice /2 | grid 2'); the slice is unchanged (dropped)",
            "the script placed no grains: add a placement (grid, euclid, pat, poly, ...); nothing written",
        ]
        error = bot.gk_refusal(lines[-1], lines)
        self.assertTrue(error.names["reason"].startswith("'slice /2 grid 2' (statement 1): "))
        self.assertIn("separate statements with '|'", error.names["reason"])
        self.assertTrue(error.names["reason"].endswith("the script placed no grains: add a placement (grid, euclid, pat, poly, ...); nothing written"))
        self.assertEqual(error.names["reason"].count("'slice /2 grid 2'"), 1)
        self.assertNotIn("note:", error.names["reason"])

    def test_failed_process_keeps_its_note_lines(self):
        p = Mock(returncode=2, stdout="",
                 stderr="note: 'slice /2 grid 2' (statement 1): dropped\nthe script placed no grains: add a placement\n")
        with patch("bot.subprocess.run", return_value=p):
            with self.assertRaises(bot.CommandError) as caught:
                bot.run_process(["gk", "-e", "slice /2 grid 2", "in.wav", "out.wav"])
        self.assertEqual(caught.exception.tool, "gk")
        self.assertEqual(caught.exception.detail, "the script placed no grains: add a placement")
        self.assertEqual(caught.exception.lines, (
            "note: 'slice /2 grid 2' (statement 1): dropped",
            "the script placed no grains: add a placement",
        ))

if __name__ == "__main__":
    unittest.main()
