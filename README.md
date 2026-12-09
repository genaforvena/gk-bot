# gk-bot: @grainneukeln_bot

Public Telegram bot around `gk`. Local only: not part of the CC0 repository (it uses ffmpeg and yt-dlp).

- Service: `systemctl --user {status,restart} gk-bot` (unit file copied here as `gk-bot.service`).
- Rules: private chats only; nothing stored; no user ids, links or captions in logs; one job at a time;
  2 queued per chat, 20 in all; sources up to 25 min, first 5 min of video / 10 of audio; never print or commit `token`.
- `commands.py` is the forgiving amc reader (the only words that reach gk; no file arguments). `video.py` builds
  the picture frame by frame from `gk --dump-grains`. `art.py` draws avatar.jpg and card.jpg.
- Isolation: `sandbox.sh` (bwrap). systemd's ProtectHome/PrivateTmp do nothing in user units here; do not
  replace the sandbox with them, and check `./sandbox.sh ls /home` fails after any change.
- Test without Telegram: `./sandbox.sh python3 /app/bot.py --local "https://youtu.be/jNQXAC9IVRw amc seed 7" /tmp/o`
- `gk` is a release build of the grainneukeln repo (master 4025644, 2026-12-09): grid modes and
  `m lib rv` need its grain log, and it decodes WAVs with odd-sized chunks;
  `gk.1f54546.bak` is the previous binary.
- Sources with more than 2 channels are downmixed to stereo by ffmpeg before gk: gk's MP3 export is mono or
  stereo only, so a 5.1 file would otherwise fail every job.
- Cost of slowed inputs (measured on the 1f54546 build, a 10-minute 16-bit WAV): `s 0.25` takes about 90 s
  (51 s CPU); `l 5000 w 64` took over 300 s. The bot kills gk after 420 s (`bot.py`, `timeout=420`) and runs one
  job at a time, so one such job delays the queue. Raising the timeout or the limits is an owner decision.
