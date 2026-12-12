# gk-bot: @grainneukeln_bot

Public Telegram bot around [`gk`](https://github.com/genaforvena/grainneukeln): send audio, video or a YouTube/SoundCloud link, get a mix back. CC0, like `gk` — but standalone: it shells out to `gk`, `ffmpeg`, `ffprobe`, `yt-dlp` and `curl`.

Run your own: put a BotFather token in `./token` (gitignored, never commit it) and the `gk` binary beside `bot.py`, then `python3 bot.py`. The service units in this repo are the author's deployment (bwrap sandbox, optional local Bot API server for >20 MB files); they are a starting point, not a requirement.

- Service: `systemctl --user {status,restart} gk-bot` (unit file copied here as `gk-bot.service`).
- Rules: private chats only; one job at a time;
  sources up to 25 min, first 5 min of video / 10 of audio; never print or commit `token`.
  The queue lives in memory. Systemd restarts the process after failure, and the watcher reports service
  failures even if the restart succeeded. A restart loses pending jobs. Their sources can be submitted again.
- Scripts: a message that starts with `gk:` or has `|` between statements that start with an operator (grid, slice, pick, euclid, pat, poly, mute, backwards, mirror, mix, speed, snap, stretch, seed) runs through `gk -e`. `commands.script_words` keeps the statements it can send and says which it dropped (the caption shows `gk: ...`); gk drops anything else with a note. Video uses the edit list (`--dump-grains`), like the grid modes.
- A source sent without a script is queued for analysis. The bot measures activity, attacks and sustained spans in up to 24 seconds of audio. The result determines how many beats each grain spans, its edge fade and how some scripts choose or space grains. Songs and ordinary clips start with multi-beat phrases. GK derives the placement grid from the source at render time. The bot keeps no analysis audio or individual profiles after a job. **More GK ideas** carries just the parameters it needs in the button. Older recipe buttons continue the chat's latest mix. `/styles` opens the classic presets. Every result shows fresh **Next pass** suggestions measured from that render — grind by tapping them. Labels come from the render you see, but execution re-detects on that pass's actual input (the chain's latest output), so a new render can reveal a new rhythm instead of inheriting a stale detection. **More for this mix** re-detects and renders the first suggestion.
- Suggested buttons show the scripts they run. A result can offer one edit while keeping the seed for comparison. Daily aggregate counts track successful menus, recipe taps and edit taps separately from typed scripts. A **🎲 Random command** copy button puts a fresh random `gk:` script on the clipboard without queueing anything — paste it, edit it, send it as a normal follow command. (Telegram cannot write into a private chat's input field directly; `copy_text` is the closest built-in.)
- Telegram treats plain script grids as filled grids and prints `fill` in the resulting script. Explicit pattern rests stay available when typed. A bare `slice /3 | slice *2` composes the lengths over a default filled grid.
- Every tap and typed command **follows** the chat's latest mix: jobs run one at a time in queue order, and each pass reads the previous pass's output from the cache, so four taps give four sequential mixes on a single chain — never four branches off the original upload. **More for this mix** re-detects on that input and renders a fresh suggestion. **Repeat this mix** reruns the same statements. Sending a new file starts a new chain. Telegram supplies smaller delivered files by ID (cache miss falls back to the tapped file). The bot keeps each chat's last output only, in a private temporary cache for about 15 minutes, capped at 120 MB in total; a new result replaces the previous one. It is cleared on restart. The bot keeps no mix history on disk.
- `commands.py` is the forgiving amc reader (the only words that reach gk; no file arguments). `video.py` builds
  the picture frame by frame from `gk --dump-grains`. `art.py` draws avatar.jpg and card.jpg.
- Isolation: `sandbox.sh` (bwrap). systemd's ProtectHome/PrivateTmp do nothing in user units here; do not
  replace the sandbox with them, and check `./sandbox.sh ls /home` fails after any change.
- Languages: every sentence is in `strings.py`, English and Russian (one table, `t(lang, key)`). The language is the sender's Telegram `language_code` (Russian when it starts with `ru`, English otherwise), read per message and never stored. Add a sentence by adding both texts; `python3 -m unittest test_self` checks that every key the bot uses exists in both.
- Product input: /suggest followed by an idea puts its text in the private GK inbox (800 characters,
  200 pending at a time, repeated identical text counted once during retention). The bot keeps daily
  aggregate counts of source types, queued choices, delivered output types, failed jobs, and queue
  rejections. The private state directory is ~/.local/state/gk-bot, writable in the sandbox as /data.
  Polling prunes usage after 7 UTC calendar days and suggestions after 30. The producer checks
  are `python3 bot_data.py usage` and `python3 bot_data.py feedback`. To review, run
  `python3 bot_data.py inbox` and `python3 bot_data.py review NUMBER` after triage. The signals
  carry counts only. Suggestion text is untrusted user input and stays in the local inbox.
- Video size: the x264 maxrate is sized to the length (`video.video_maxrate_k`): 1100 kbit/s for short clips, about 900 kbit/s for 5 minutes, so the worst case stays near 40 MB under Telegram's 50 MB. Measured 2026-12-09: a 300 s high-motion test clip (640x480, 24 fps, white-noise picture and sound) with these x264 settings encodes to 39,976,653 bytes in about 34 s. A video still over OUT_LIMIT comes back as sound, with a note.
- Test without Telegram: `./sandbox.sh python3 /app/bot.py --local "https://youtu.be/jNQXAC9IVRw amc seed 7" /tmp/o`
- `python3 -m unittest test_recipe_audio` checks that the generated starters work through the bundled binary, move grains and keep the peaks intact on a synthetic phrase.
- First-use exercises use `guest.py SESSION` with `start`, `send audio|voice|video`, `tap NUMBER`, or `say "TEXT"`. This runs the regular message, button and render handlers against a local Telegram substitute with generated media. `finish PASS|STUCK "OBSERVATION"` saves a verdict alongside the transcript. The live bot counts welcome, exploration and command-guide events in aggregate. It keeps no individual conversation transcripts.
- `gk` is the GK release build from `0e92a1f` (master, 2026-12-12 07:15Z). Filled slots keep their coverage through speed and stretch changes; `gk -e` writes into an existing OUT directory; a script `speed` quantises before the whole-track stretch.
- Sources with more than 2 channels are downmixed to stereo by ffmpeg before gk: gk's MP3 export is mono or
  stereo only, so a 5.1 file would otherwise fail every job.
- Cost of slowed inputs (measured on the 1f54546 build, a 10-minute 16-bit WAV): `s 0.25` takes about 90 s
  (51 s CPU); `l 5000 w 64` took over 300 s. The bot kills gk after 420 s (`bot.py`, `timeout=420`) and runs one
  job at a time, so one such job delays the queue. Raising the timeout or the limits is an owner decision.
