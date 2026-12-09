#!/bin/sh
# One-time switch of the bot from Telegram's cloud Bot API to the local server. Needs botapi.env (api id + hash).
# After logOut the bot cannot use the cloud API again for about 10 minutes: this is the whole downtime.
set -eu
cd "$(dirname "$0")"
[ -f botapi.env ] || { echo "botapi.env missing (TELEGRAM_API_ID, TELEGRAM_API_HASH)"; exit 2; }
chmod 600 botapi.env
cp gk-botapi.service gk-botapi-clean.service gk-botapi-clean.timer gk-bot.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user stop gk-bot.service
printf 'url = "https://api.telegram.org/bot%s/logOut"\n' "$(cat token)" | curl -sS -K - -m 30 | head -c 200; echo
systemctl --user enable --now gk-botapi.service gk-botapi-clean.timer
sleep 8
printf 'url = "http://127.0.0.1:8081/bot%s/getMe"\n' "$(cat token)" | curl -sS -K - -m 30 | head -c 200; echo
systemctl --user restart gk-bot.service
