# gk-bot: @grainneukeln_bot

Public Telegram bot around `gk`. Local only: not part of the CC0 repository (it uses ffmpeg and yt-dlp).

- Service: `systemctl --user {status,restart} gk-bot` (unit file copied here as `gk-bot.service`).
- Rules: private chats only; nothing stored; no user ids, links or captions in logs; one job at a time;
  2 queued per chat, 20 in all; 10 min audio, 5 min video; never print or commit `token`.
- Isolation: `sandbox.sh` (bwrap). systemd's ProtectHome/PrivateTmp do nothing in user units here; do not
  replace the sandbox with them, and check `./sandbox.sh ls /home` fails after any change.
- Test without Telegram: `./sandbox.sh python3 /app/bot.py --local "https://youtu.be/jNQXAC9IVRw amc seed 7" /tmp/o`
- `gk` is a copy of the Linux x64 binary from release rust-rc4.
- Video follows the audio cuts only where `gk --dump-grains` writes a log (default rework mode).
