"""Every sentence the bot says, in English and Russian, in one table.

The language follows the sender's Telegram `language_code`: Russian when it starts with "ru", English otherwise.
Nothing about the user is stored or logged here; the language is read per message and used once.
Run the self-test: python3 -m unittest test_self
"""
import os


TEXT = {
    # key: (English, Russian). {names} are filled by t().
    "welcome": (
        "👋 I cut sound into new rhythms, and video along with it.\n\n"
        "Send me:\n• an audio file or voice note\n• a video\n• a YouTube or SoundCloud link\n\n"
        "Tap a suggested GK command to hear what it does.\n\n/commands to write your own · /help for limits",
        "👋 Я режу звук на новые ритмы, а видео режу вместе с ним.\n\n"
        "Пришлите мне:\n• аудиофайл или голосовое\n• видео\n• ссылку на YouTube или SoundCloud\n\n"
        "Нажмите предложенную команду GK, чтобы услышать результат.\n\n/commands — написать свою · /help — ограничения",
    ),
    "help": (
        "How it works\n1. Send audio, a voice note, a video, or a YouTube / SoundCloud link.\n"
        "2. Tap a suggested GK command. The result shows the script, which you can copy and change. For example:\n"
        "   gk: slice *2 env 44 | grid 2 | pick random\n"
        "3. Tap a button under a result to work on it again. Every button and command continues the chat's latest mix in order — tap four and you get four passes, one after another, on the single latest audio. Reply to a result with a script to do the same. Send a new file to start over.\nThe 🎲 Random command button copies a fresh gk: script to your clipboard — edit it, paste it here, and send it as a normal follow command. Nothing is queued until you send.\n\n"
        "A video comes back as video; tap 🎧 to get sound only.\n\n"
        "Limits: sources up to 25 minutes. I use the first 5 minutes of a video and the first 10 of audio. "
        "I can receive files up to @MB@ MB (links have no such limit). I render one job at a time. "
        "If the bot restarts while you are waiting, send your request again.\n\n"
        "Privacy: your files are deleted after each job. I count source types, style choices and mix outcomes in aggregate. "
        "Your latest file is kept on this server until you send a new one, so work continues after restarts. /suggest shares your idea with the GK team for up to 30 days.\nCode: github.com/genaforvena/grainneukeln",
        "Как это работает\n1. Пришлите аудио, голосовое, видео или ссылку на YouTube / SoundCloud.\n"
        "2. Нажмите предложенную команду GK. Скрипт из подписи к результату можно скопировать и изменить. Например:\n"
        "   gk: slice *2 env 44 | grid 2 | pick random\n"
        "3. Нажмите кнопку под результатом, чтобы обработать его ещё раз. Каждая кнопка и команда продолжает последний микс чата по порядку — четыре нажатия дадут четыре прохода подряд на одном последнем аудио. Можно также ответить на результат скриптом. Новый файл начинает цепочку заново.\nКнопка 🎲 «Случайная команда» копирует свежий скрипт gk: в буфер обмена — отредактируйте его, вставьте сюда и отправьте как обычную следующую команду. Пока что ничего не ставится в очередь.\n\n"
        "Видео возвращается видео; нажмите 🎧, чтобы получить только звук.\n\n"
        "Ограничения: источники до 25 минут. Беру первые 5 минут видео и первые 10 минут аудио. "
        "Я принимаю файлы до @MB@ МБ (ссылки без такого ограничения). Делаю по одному миксу за раз. "
        "Если бот перезапустился, пока вы ждали, отправьте запрос ещё раз.\n\n"
        "Конфиденциальность: файлы удаляются после каждой задачи. Я веду общую статистику типов "
        "источников, стилей и результатов. Последний файл хранится на этом сервере до отправки нового, поэтому работа продолжается после перезапусков. /suggest передаёт вашу идею команде GK на срок до 30 дней.\nКод: github.com/genaforvena/grainneukeln",
    ),
    "guide": (
        "Send a source, then reply with a GK script or put it in the caption. The bars separate the steps.\n"
        "gk: slice /3 env 44 | grid 1 fill | pick random\n"
        "GK finds the beat in your source. grid 1 fill fits the short grains across every beat. "
        "pick random shuffles where they come from. Try slice /3 | slice *2 to double the third-beat cuts.\n\n"
        "You can also use shortcuts or amc commands. Unrecognized words are skipped.\n\n"
        "Easy words\nslow · fast · reverse · chop · glitch · hypnotic · grid · polyrhythm\n"
        "Rhythm names: {patterns} …\n\n"
        "Everywhere\ns 0.8  speed of the whole mix\nss 0.9  speed of each grain\nl /2  shorter grains (l *2 longer, "
        "l 300 = ms)\nrv 0.3  chance of playing backwards\nc 1,250;5000,15000  frequency bands\n\n"
        "Grid (m q)\npat bembe · pat x..x..x.\nek 5 en 8  five hits in eight\nsw 66  swing · snap · nofill\n\n"
        "Polyrhythm (m poly)\npr 5;4;3\n\nLibrary (m lib)\nsim calm · con jumpy · lk 8 groups\n\n"
        "Repeat a result\nseed 42\n\nExamples\nbembe slow\nm poly pr 7;4 ss 0.8\nchop reverse fast\n\nSeveral rounds in one message: separate them with ;; — each round renders in order on the latest mix, and a round starting with detect re-measures the rhythm first, so it wobbles:\ngk: slice *2 | grid 2 fill ;; detect slower ;; slice /3 | backwards 0.25",
        "Пришлите источник, затем ответьте на него скриптом GK или добавьте скрипт в подпись. Знак | разделяет шаги.\n"
        "gk: slice /3 env 44 | grid 1 fill | pick random\n"
        "GK находит доли в исходном звуке. grid 1 fill заполняет каждую долю короткими зёрнами. "
        "pick random берёт их из случайных мест. Попробуйте slice /3 | slice *2, чтобы удвоить длину зёрен.\n\n"
        "Можно также использовать простые слова или команды amc. Незнакомые слова пропускаются.\n\n"
        "Простые слова\nslow · fast · reverse · chop · glitch · hypnotic · grid · polyrhythm\n"
        "Названия ритмов: {patterns} …\n\n"
        "Везде\ns 0.8  скорость всего микса\nss 0.9  скорость каждого зерна\nl /2  короче зёрна (l *2 длиннее, "
        "l 300 = мс)\nrv 0.3  шанс проиграть назад\nc 1,250;5000,15000  полосы частот\n\n"
        "Сетка (m q)\npat bembe · pat x..x..x.\nek 5 en 8  пять ударов из восьми\nsw 66  свинг · snap · nofill\n\n"
        "Полиритм (m poly)\npr 5;4;3\n\nБиблиотека (m lib)\nsim calm · con jumpy · lk 8 groups\n\n"
        "Повтор результата\nseed 42\n\nПримеры\nbembe slow\nm poly pr 7;4 ss 0.8\nchop reverse fast\n\nНесколько проходов одним сообщением: разделяйте их ;; — каждый проход рендерится по порядку на последнем миксе, а проход, начинающийся со слова detect, сначала перемеряет ритм, поэтому он «плавает»:\ngk: slice *2 | grid 2 fill ;; detect slower ;; slice /3 | backwards 0.25",
    ),
    "pick_style": ("Pick a style:", "Выберите стиль:"),
    "got_it_pick": ("I sampled your audio and chose {beats}-beat grains with faded edges. Tap an idea to hear it. You can copy the script from the result and change it.",
                    "Я проанализировал начало записи и подобрал зёрна со сглаженными краями. Длина зерна в долях — {beats}. Нажмите на идею, чтобы её услышать. Скрипт из результата можно скопировать и изменить."),
    "more_ideas": ("A few more scripts to try on this source.", "Ещё несколько скриптов для этого источника."),
    "nice_command": ("Nice command. Now send me the audio, video or link to use it on.",
                     "Хорошая команда. Теперь пришлите аудио, видео или ссылку, к которым её применить."),
    "not_understood": ("I did not understand that. Send audio, video or a link, or see /commands.",
                       "Не понял. Пришлите аудио, видео или ссылку, или посмотрите /commands."),
    "no_longer_have": ("I no longer have that one. Please send it again.",
                       "Я уже не храню этот файл. Пришлите его снова."),
    "in_queue": ("⏳ In the queue, {ahead} ahead of you.", "⏳ В очереди, перед вами {ahead}."),
    "starting": ("⏳ Starting…", "⏳ Начинаю…"),
    "getting_file": ("⬇️ Getting your file…", "⬇️ Получаю ваш файл…"),
    "downloading_link": ("⬇️ Downloading the link…", "⬇️ Скачиваю по ссылке…"),
    "mixing": ("🎛 Mixing…", "🎛 Смешиваю…"),
    "analysing_source": ("Listening to a short excerpt…", "Анализирую короткий отрывок…"),
    "quiet_sample": ("The opening sounds very quiet. Send a clip starting where the sound comes in.",
                     "В начале почти ничего не слышно. Пришлите отрывок с того места, где начинается звук."),
    "cutting_video": ("🎬 Cutting the video…", "🎬 Режу видео…"),
    "sending": ("⬆️ Sending…", "⬆️ Отправляю…"),
    "failed": ("That one failed. Try another file or style.",
               "Не получилось. Попробуйте другой файл или стиль."),
    "skipped": ("\nSkipping what I do not know: {words} (/commands)",
                "\nПропускаю, что не знаю: {words} (/commands)"),
    "too_big_result": ("The result is bigger than Telegram allows. Try a shorter source.",
                       "Результат больше, чем разрешает Telegram. Попробуйте более короткий источник."),
    "file_too_big": ("I can only receive files up to @MB@ MB. Trim it, or send a link.",
                     "Я принимаю файлы только до @MB@ МБ. Обрежьте его или пришлите ссылку."),
    "fetch_failed": ("I could not fetch the file from Telegram. Please send it again.",
                     "Не смог получить файл из Telegram. Пришлите его снова."),
    "unknown_type": ("I cannot read that file type. Audio or video files work.",
                     "Не могу прочитать этот тип файла. Подходят аудио- и видеофайлы."),
    "no_sound": ("There is no sound in that one, and I work from the sound.",
                 "В этом файле нет звука, а я работаю со звуком."),
    "only_links": ("I only open YouTube and SoundCloud links. Or send the file itself.",
                   "Я открываю только ссылки на YouTube и SoundCloud. Или пришлите сам файл."),
    "link_failed": ("I could not take that link: longer than 25 minutes, live, private or a playlist?",
                    "Не смог взять эту ссылку: длиннее 25 минут, прямой эфир, закрытое видео или плейлист?"),
    "too_long": ("That is longer than 25 minutes. Send something shorter.",
                 "Это длиннее 25 минут. Пришлите что-нибудь короче."),
    "no_mix": ("I could not make a mix from this one. Try another file.",
               "Не смог сделать микс из этого. Попробуйте другой файл."),
    "used_first": ("used the first {minutes} minutes", "взял первые {minutes} мин."),
    "simplified": ("some of the command did not work here, so I simplified it",
                   "часть команды здесь не сработала, поэтому я упростил её"),
    "video_too_big": ("the video was too big for Telegram, so here is the sound",
                      "видео слишком большое для Telegram, поэтому вот звук"),
    "video_failed": ("the video did not work, so here is the sound", "видео не получилось, поэтому вот звук"),
    "skipped_short": ("skipped: {words}", "пропущено: {words}"),
    "tool_failed": ("{tool} could not handle this one.", "{tool} не смог обработать это."),
    "telegram_error": ("Telegram {method}: {description}", "Telegram {method}: {description}"),
    # buttons and style labels
    "btn_clear": ("🧹 Clear queue", "🧹 Очистить очередь"),
    "queue_cleared": ("Cleared {count} queued job(s). The one already rendering will finish.", "Очищено задач в очереди: {count}. Та, что уже рендерится, закончится."),
    "btn_again": ("🔁 Repeat this mix", "🔁 Повторить этот микс"),
    "btn_sound": ("🎧 Sound only", "🎧 Только звук"),
    "btn_commands": ("📖 Commands", "📖 Команды"),
    "btn_more": ("More GK ideas", "Ещё идеи GK"),
    "btn_next_more": ("More for this mix", "Ещё идеи для этого микса"),
    "next_pass": ("Next pass · {idea}", "Следующий проход · {idea}"),
    "btn_edit_backwards": ("↩ Reverse part", "↩ Развернуть часть"),
    "btn_edit_stretch": ("Stretch a bit", "Тянуть чуть-чуть"),
    "btn_reshape": ("🌀 Reshape ×12 — re-detect every round", "🌀 Переформировать ×12 — перемерять каждый проход"),
    "btn_random": ("🎲 Random command — copy & edit", "🎲 Случайная команда — скопируй и правь"),
    "random_draft": ("Here's a random command. Copy it, tweak it, then send it as your next message — nothing was queued.", "Вот случайная команда. Скопируй её, поправь и пришли следующим сообщением — ничего не поставлено в очередь."),
    "idea_shuffle": ("Shuffle phrases · {script}", "Перемешать фразы · {script}"),
    "idea_slower": ("Let the sound linger · {script}", "Растянуть звук · {script}"),
    "idea_reverse": ("Play phrases backwards · {script}", "Фразы задом наперёд · {script}"),
    "idea_partial_reverse": ("Shuffle and turn some cuts around · {script}", "Перемешать и развернуть часть фрагментов · {script}"),
    "style_rw": ("🔀 Rework", "🔀 Переделка"),
    "style_hs": ("🐢 Half and slow", "🐢 Вдвое медленнее"),
    "style_tr": ("🥁 Tresillo", "🥁 Тресильо"),
    "style_bm": ("🔔 Bembe", "🔔 Бембе"),
    "style_py": ("🌀 4 against 3", "🌀 4 против 3"),
    "style_ls": ("🌊 Hypnotic", "🌊 Гипнотический"),
    "style_lc": ("⚡ Glitch", "⚡ Глитч"),
    "style_rn": ("🎲 Surprise me", "🎲 Удиви меня"),
    "style_own": ("🎚 Your command", "🎚 Ваша команда"),
    # bot profile (Telegram shows it on the bot's page)
    "short_description": ("Cuts your audio or video into new rhythms. Send a file or a YouTube / SoundCloud link.",
                          "Режет ваш звук или видео на новые ритмы. Пришлите файл или ссылку YouTube / SoundCloud."),
    "description": ("I cut sound into new rhythms, and video along with it.\n\nSend me audio, a voice note, a video, "
                    "or a YouTube / SoundCloud link, then tap a suggested GK command. Copy the script from "
                    "the result and try changing it.\n\nFree and open source. To send the GK team an idea, use /suggest.",
                    "Я режу звук на новые ритмы, а видео режу вместе с ним.\n\nПришлите аудио, голосовое, видео "
                    "или ссылку YouTube / SoundCloud, затем нажмите предложенную команду GK. Скопируйте скрипт "
                    "из подписи к результату и попробуйте изменить его.\n\nБесплатно, с открытым кодом. Предложить идею команде GK можно через /suggest."),
    "menu_clear": ("cancel queued mixes", "отменить микс в очереди"),
    "menu_start": ("what I do", "что я делаю"),
    "menu_styles": ("classic presets for your last source", "классические пресеты для последнего источника"),
    "menu_commands": ("steer it yourself", "управлять самому"),
    "suggest_prompt": ("Send /suggest followed by your idea. The GK team can read it for up to 30 days. "
                       "Please leave out personal information. Limit: {limit} characters.",
                       "Напишите /suggest, а после команды — вашу идею. Команда GK сможет прочитать её "
                       "в течение 30 дней. Не указывайте личные данные. Лимит: {limit} символов."),
    "suggest_too_long": ("Please shorten your idea to {limit} characters and send it again with /suggest.",
                         "Сократите идею до {limit} символов и отправьте её снова через /suggest."),
    "suggest_saved": ("Thanks! Your idea is in the GK team's inbox.", "Спасибо! Ваша идея в списке команды GK."),
    "suggest_busy": ("The suggestion inbox is full. Try again later.", "Список предложений переполнен. Попробуйте позже."),
    "suggest_unavailable": ("I couldn't save your idea right now. Try again later.",
                            "Сейчас не удалось сохранить идею. Попробуйте позже."),
    "menu_suggest": ("suggest a feature", "предложить улучшение"),
    "menu_help": ("limits and privacy", "ограничения и приватность"),
}

STYLE_KEYS = ("rw", "hs", "tr", "bm", "py", "ls", "lc", "rn")


def lang_of(user):
    """'ru' for a Russian-language sender, 'en' otherwise (also for no language at all)."""
    code = (user or {}).get("language_code") or ""
    return "ru" if code.lower().startswith("ru") else "en"


LIMIT_MB = 200 if os.environ.get("GK_BOT_API") else 20  # a local Bot API server lifts the cloud limit


def t(lang, key, **names):
    """The text for `key` in `lang`, with {names} filled. Unknown languages fall back to English."""
    english, russian = TEXT[key]
    text = russian if lang == "ru" else english
    text = text.replace("@MB@", str(LIMIT_MB))
    return text.format(**names) if names else text
