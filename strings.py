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
        "   gk: slice *2 | euclid 3 8 | pick random\n"
        "   gk: slice *2 | grid 2 | pick random | backwards 0.5 @ 25..50\n"
        "Ranges: add `@ A..B` after a statement to touch only that part (percent, or s seconds / b beats); material operators can add `from C..D` to read another part. A bad range drops that whole statement with a note.\n"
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
        "   gk: slice *2 | euclid 3 8 | pick random\n"
        "   gk: slice *2 | grid 2 | pick random | backwards 0.5 @ 25..50\n"
        "Диапазоны: добавьте `@ A..B` после шага, чтобы затронуть только эту часть (проценты, или s — секунды, b — доли); операторы материала могут добавить `from C..D`, чтобы читать из другой части. Плохой диапазон отбрасывает весь этот шаг с пояснением.\n"
        "3. Нажмите кнопку под результатом, чтобы обработать его ещё раз. Каждая кнопка и команда продолжает последний микс чата по порядку — четыре нажатия дадут четыре прохода подряд на одном последнем аудио. Можно также ответить на результат скриптом. Новый файл начинает цепочку заново.\nКнопка 🎲 «Случайная команда» копирует свежий скрипт gk: в буфер обмена — отредактируйте его, вставьте сюда и отправьте как обычную следующую команду. Пока что ничего не ставится в очередь.\n\n"
        "Видео возвращается видео; нажмите 🎧, чтобы получить только звук.\n\n"
        "Ограничения: источники до 25 минут. Беру первые 5 минут видео и первые 10 минут аудио. "
        "Я принимаю файлы до @MB@ МБ (ссылки без такого ограничения). Делаю по одному миксу за раз. "
        "Если бот перезапустился, пока вы ждали, отправьте запрос ещё раз.\n\n"
        "Конфиденциальность: файлы удаляются после каждой задачи. Я веду общую статистику типов "
        "источников, стилей и результатов. Последний файл хранится на этом сервере до отправки нового, поэтому работа продолжается после перезапусков. /suggest передаёт вашу идею команде GK на срок до 30 дней.\nКод: github.com/genaforvena/grainneukeln",
    ),
    "guide": (
        "How GK works\nTry /how shuffle phrases for two scripts to play with.\n"
        "GK listens to your file, finds its beat, cuts it into grains (short slices of sound and picture), then rearranges those grains into a new rhythm. You describe the rearrangement with a script — a chain of steps separated by | :\n\n"
        "gk: slice /3 env 44 | grid 1 fill | pick random\n\n"
        "Read it left to right:\n"
        "• slice /3 — cut the track into pieces a third of a beat long (slice *2 = two beats per piece)\n"
        "• env 44 — fade each piece's edges (32–50; higher = smoother)\n"
        "• grid 1 fill — lay one piece on every beat, filling the beat completely\n"
        "• pick random — take the pieces from anywhere in the track, shuffled\n\n"
        "Change one thing at a time and listen:\n\n"
        "Softer, longer phrases\n"
        "gk: slice *2 env 50 | grid 2 fill | pick random\n\n"
        "Let the sound linger (slower, following the attacks)\n"
        "gk: slice *2 env 44 | grid 2 fill | pick onset | speed 0.85\n\n"
        "Turn some cuts around\n"
        "gk: slice *2 env 44 | grid 2 fill | pick random | backwards 0.5\n"
        "(backwards alone = every cut reversed; backwards 0.25 = a quarter of them)\n\n"
        "Different grinds in different parts (ranges)\n"
        "Add @ A..B after a statement to touch only that part of the track: percent by default, or s for seconds (30s..45s) and b for beats (16b..32b). Edges snap to the beat grid.\n"
        "gk: slice *2 env 44 | grid 2 fill | pick random | backwards 0.5 @ 25..50\n"
        "Material operators can add from C..D to read another part:\n"
        "gk: grid 1 @ 0..25 from 50..75 | pick random\n"
        "The rest of the track stays as it was; a bad range drops that whole statement with a note.\n\n"
        "A named rhythm instead of a plain grid\n"
        "gk: slice *2 | euclid 3 8 | pick random\n"
        "Patterns you can name: {patterns} …\n\n"
        "Several rounds in one message — separate them with ;; . Each round renders in order on the latest mix, and a round starting with detect re-measures the rhythm first, so it wobbles:\n"
        "gk: slice *2 | grid 2 fill ;; detect slower ;; slice /3 | backwards 0.25\n\n"
        "Don't want to type? Every button copies a ready script — paste, tweak a number, send. The 🌀 Reshape button runs twelve re-detecting rounds at once. /clear cancels queued mixes.\n\n"
        "Shortcuts (plain words)\n"
        "Just type everyday words — slow · fast · reverse · chop · glitch · hypnotic · grid · polyrhythm. Unrecognized words are skipped and named in the reply. Legacy amc-style words such as `bembe slow` are translated to scripts.\n\n"
        "Useful script statements\n"
        "slice /2 env 44 shorter grains (slice *2 longer, slice 300 = 300 ms) · speed 0.9 slower/longer grains (speed 1.1 faster/shorter)\n"
        "stretch 0.8 slower/longer whole mix (stretch 2 = twice as fast, half length) · backwards 0.3 chance of backwards · gain 0.5 quieter grains (also inside mix \"...\")\n\n"
        "Grid rhythm\n"
        "grid 1 | pat bembe · grid 1 | pat x..x..x. · grid 1 | euclid 5 8 (five hits in eight) · snap\n\n"
        "Polyrhythm\n"
        "grid 1 | poly 5 against 4 against 3\n\n"
        "Same source + same script + seed = same result (e.g. seed 42). Each script you send continues from the chat's latest mix, so the same script sent again processes the previous result. To replay from the original audio, send the file again with the script.\n\n"
        "More examples to copy:\n"
        "gk: grid 1 | pat bembe | stretch 0.8\n"
        "gk: grid 1 | poly 7 against 4 | speed 0.8\n"
        "gk: slice /2 | grid 2 | pick random | backwards 0.5",
        "Как работает GK\nПопробуйте /how перемешать фразы для двух вариантов скрипта.\n"
        "GK слушает ваш файл, находит его долю, режет его на зёрна (короткие кусочки звука и картинки), а потом переставляет эти зёрна в новый ритм. Перестановку вы описываете скриптом — цепочкой шагов через |:\n\n"
        "gk: slice /3 env 44 | grid 1 fill | pick random\n\n"
        "Читайте слева направо:\n"
        "• slice /3 — резать трек на кусочки в треть доли (slice *2 = два бита на кусочек)\n"
        "• env 44 — сгладить края кусочков (от 32 до 50; выше = мягче)\n"
        "• grid 1 fill — положить по одному кусочку на каждую долю, заполняя долю целиком\n"
        "• pick random — брать кусочки из любого места трека, вперемешку\n\n"
        "Меняйте по одной вещи и слушайте:\n\n"
        "Мягче, длиннее фразы\n"
        "gk: slice *2 env 50 | grid 2 fill | pick random\n\n"
        "Пусть звук тянется (медленнее, следуя атакам)\n"
        "gk: slice *2 env 44 | grid 2 fill | pick onset | speed 0.85\n\n"
        "Развернуть часть нарезок\n"
        "gk: slice *2 env 44 | grid 2 fill | pick random | backwards 0.5\n"
        "(backwards одно = все кусочки задом наперёд; backwards 0.25 = четверть из них)\n\n"
        "Разные части трека по-разному (диапазоны)\n"
        "Добавьте @ A..B после шага, чтобы затронуть только эту часть трека: по умолчанию проценты, или s — секунды (30s..45s), b — доли (16b..32b). Края привязываются к сетке долей.\n"
        "gk: slice *2 env 44 | grid 2 fill | pick random | backwards 0.5 @ 25..50\n"
        "Операторы материала могут добавить from C..D, чтобы читать из другой части:\n"
        "gk: grid 1 @ 0..25 from 50..75 | pick random\n"
        "Остальная часть трека остаётся как была; плохой диапазон отбрасывает весь этот шаг с пояснением.\n\n"
        "Именованный ритм вместо ровной сетки\n"
        "gk: slice *2 | euclid 3 8 | pick random\n"
        "Имена ритмов: {patterns} …\n\n"
        "Несколько проходов одним сообщением — разделяйте их ;;. Каждый проход рендерится по порядку на последнем миксе, а проход со слова detect сначала перемеряет ритм, поэтому он «плавает»:\n"
        "gk: slice *2 | grid 2 fill ;; detect slower ;; slice /3 | backwards 0.25\n\n"
        "Не хотите печатать? Каждая кнопка копирует готовый скрипт — вставьте, поправьте число, отправьте. Кнопка 🌀 «Переформировать» запускает двенадцать проходов с перемером. /clear отменяет микс в очереди.\n\n"
        "Короткие команды (обычные слова)\n"
        "Пишите повседневные слова — slow · fast · reverse · chop · glitch · hypnotic · grid · polyrhythm. Незнакомые слова пропускаются и называются в ответе. Старые слова вроде `bembe slow` переводятся в скрипт.\n\n"
        "Полезные команды скрипта\n"
        "slice /2 env 44 короче зёрна (slice *2 длиннее, slice 300 = 300 мс) · speed 0.9 медленнее/длиннее зерно (speed 1.1 быстрее/короче)\n"
        "stretch 0.8 медленнее/длиннее весь микс (stretch 2 = вдвое быстрее, вдвое короче) · backwards 0.3 шанс задом наперёд · gain 0.5 тише зёрна (можно внутри mix \"...\")\n\n"
        "Сеточный ритм\n"
        "grid 1 | pat bembe · grid 1 | pat x..x..x. · grid 1 | euclid 5 8 (пять ударов в восьми) · snap\n\n"
        "Полиритм\n"
        "grid 1 | poly 5 against 4 against 3\n\n"
        "Один источник + один скрипт + seed = тот же результат (например, seed 42). Каждый отправленный скрипт продолжает последний микс чата, поэтому тот же скрипт, отправленный снова, обрабатывает предыдущий результат. Чтобы повторить с исходного аудио, пришлите файл заново вместе со скриптом.\n\n"
        "Ещё примеры для копирования:\n"
        "gk: grid 1 | pat bembe | stretch 0.8\n"
        "gk: grid 1 | poly 7 against 4 | speed 0.8\n"
        "gk: slice /2 | grid 2 | pick random | backwards 0.5",
    ),
    "pick_style": ("Pick a style:", "Выберите стиль:"),
    "got_it_pick": ("I sampled your audio. Tap to copy an idea, then paste, change it or send it. Try /how shuffle phrases for two ways in.",
                    "Я послушал начало записи. Нажмите на идею, вставьте скрипт, измените или отправьте его. Попробуйте /how перемешать фразы."),
    "menu_how": ("find scripts to try", "подобрать скрипты для эксперимента"),
    "how_prompt": ("What would you like to try? Send /how shuffle phrases or tap an idea for two scripts.",
                   "Что хочется попробовать? Отправьте /how перемешать фразы или выберите идею, чтобы получить два скрипта."),
    "how_unknown": ("I don’t know that one yet. Try one of these directions.",
                    "Пока не знаю, что тут предложить. Попробуйте одну из этих идей."),
    "how_sample": ("Two experiments based on the last audio I sampled here.",
                   "Два эксперимента с учётом последнего звука, который я здесь анализировал."),
    "how_general": ("Two starting points you can try on any track.",
                    "Две отправные точки для эксперимента с любым треком."),
    "how_copy": ("Tap to copy. Paste, tweak and send to try it on your latest mix. Each run can surprise you.",
                 "Нажмите, чтобы скопировать. Вставьте, измените и отправьте для следующего прохода. Каждый раз может получиться что-то новое."),
    "try_shuffle": ("shuffle phrases", "перемешать фразы"),
    "how_shuffle": ("Try treating a few beats as a phrase. Change slice and grid together. Listen for where pick random lands, even mid-word.",
                    "Представьте, что фраза длится несколько долей. Меняйте slice и grid вместе. Послушайте, куда попадёт pick random, хоть на середину слова."),
    "try_smooth": ("less choppy", "плавнее"),
    "how_smooth": ("Give each cut more time. Try longer slices with faded edges. Turn env down to hear the joins.",
                   "Дайте фрагментам больше времени. Попробуйте длинные зёрна с плавными краями. Уменьшите env, чтобы услышать стыки."),
    "try_chop": ("shorter grains", "короче зёрна"),
    "how_chop": ("Keep the grid. Try filling it with half-beat cuts, then quarter beats. What survives?",
                 "Оставьте сетку. Заполните её половинками доли, потом четвертями. Что останется узнаваемым?"),
    "try_reverse": ("sometimes backwards", "иногда задом наперёд"),
    "how_reverse": ("Give each cut a chance to turn around. Try one chance in four, then one in two.",
                    "У каждого фрагмента есть шанс зазвучать наоборот. Попробуйте сначала один шанс из четырёх, потом один из двух."),
    "try_slow": ("slow down", "медленнее"),
    "how_slow": ("Slow the sound inside each grain with speed. Listen to the pitch against the steady grid.",
                 "Замедлите звук внутри каждого зерна с помощью speed. Послушайте, как меняется высота звука на той же сетке."),
    "try_stretch": ("stretch", "растянуть"),
    "how_stretch": ("Stretch lengthens the whole mix without changing pitch the way speed does. Try 0.8 for a slower, longer result, then 1.25 for a shorter one.",
                    "stretch растягивает весь микс, не меняя высоту звука, как speed. Попробуйте 0.8 — медленнее и длиннее, потом 1.25 — короче."),
    "try_mirror": ("mirror the hits", "отзеркалить порядок"),
    "how_mirror": ("Mirror flips the order of the hits, not the sound inside each grain. Compare with backwards, which turns each grain's sound around.",
                   "mirror переворачивает порядок попаданий, а не звук внутри зерна. Сравните с backwards: он разворачивает сам звук."),
    "try_ranges": ("different parts", "разные части"),
    "how_ranges": ("Give different parts of the track different grinds. Add @ A..B (percent, or s seconds / b beats) to touch only that part, and from C..D on a placement or pick to read another part. Edges snap to the beat grid; a bad range drops that statement with a note.",
                   "Обработайте разные части трека по-разному. Добавьте @ A..B (проценты или s — секунды / b — доли), чтобы затронуть только эту часть, и from C..D у расстановки или выбора, чтобы читать из другой части. Края привязываются к сетке долей; плохой диапазон отбрасывает этот шаг с пояснением."),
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
    "link_blocked": ("YouTube is asking for a sign-in or bot check for this server right now, so I cannot take that video. Try another link or send the file.",
                     "YouTube сейчас требует вход или проверку на бота для этого сервера, поэтому я не могу взять это видео. Попробуйте другую ссылку или пришлите файл."),
    "link_private": ("That video is private, age-restricted or members-only, so I cannot open it.",
                     "Это видео закрытое, с возрастным ограничением или только для участников — я не могу его открыть."),
    "link_live": ("That is a live stream or premiere. Send a finished video.",
                  "Это прямой эфир или премьера. Пришлите готовое видео."),
    "link_region": ("That video is blocked in this country.",
                    "Это видео заблокировано в этой стране."),
    "link_format": ("I could not find a format I can take from that video.",
                    "Не нашёл подходящего формата у этого видео."),
    "link_gone": ("That video is gone: removed, unavailable or does not exist.",
                  "Этого видео больше нет: удалено, недоступно или не существует."),
    "too_long": ("That is longer than 25 minutes. Send something shorter.",
                 "Это длиннее 25 минут. Пришлите что-нибудь короче."),
    "no_mix": ("I could not make a mix from this one. Try another file.",
               "Не смог сделать микс из этого. Попробуйте другой файл."),
    "no_mix_reason": ("I could not make a mix: {reason}",
                      "Не смог сделать микс: {reason}"),
    "used_first": ("used the first {minutes} minutes", "взял первые {minutes} мин."),
    "simplified": ("some of the command did not work here, so I simplified it",
                   "часть команды здесь не сработала, поэтому я упростил её"),
    "video_too_big": ("the video was too big for Telegram, so here is the sound",
                      "видео слишком большое для Telegram, поэтому вот звук"),
    "video_failed": ("the video did not work, so here is the sound", "видео не получилось, поэтому вот звук"),
    "skipped_short": ("skipped: {words}", "пропущено: {words}"),
    "gk_note": ("gk: {note}", "gk: {note}"),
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
