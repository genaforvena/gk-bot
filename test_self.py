"""Self-test for the forgiving command reader and the video timelines. Pure: no ffmpeg, no network.

Run: python3 -m unittest test_self
"""
import unittest

import bot
import commands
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


if __name__ == "__main__":
    unittest.main()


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
        for key in ("start", "styles", "commands", "help"):
            self.assertIn("menu_" + key, strings.TEXT)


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
