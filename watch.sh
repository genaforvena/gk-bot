#!/bin/sh
# Tell the porter about a down bot, repeated job errors, or a process failure.
site=/home/mesh-home/grainneukeln/.mishe-tauftauf
stamp=${XDG_RUNTIME_DIR:-/tmp}/gk-bot-watch.sent
unit=gk-bot.service
if [ "${1:-}" = --observe ]; then unit=${2:-$unit}; fi
load=$(systemctl --user show "$unit" -p LoadState --value) || exit 3
[ "$load" = loaded ] || exit 3
state=$(systemctl --user show "$unit" -p ActiveState --value) || exit 3
[ -n "$state" ] || exit 3
recent=$(journalctl --user -u "$unit" --since -1h --no-pager) || exit 3
errors=$(printf '%s\n' "$recent" | grep -cE 'job error: [A-Za-z]*(Error|Expired)|poll error|Traceback')
failure=$(printf '%s\n' "$recent" | sed -n "s/.*: Failed with result '\([a-z-]*\)'.*/\1/p" | tail -n 1)
if [ "${1:-}" = --observe ]; then
  printf 'service=%s, errors in the last hour=%s, last service failure=%s\n' "$state" "$errors" "${failure:-none}"
  [ "$state" = active ] && [ "$errors" -lt 5 ] && [ -z "$failure" ] && exit 0
  exit 2
fi
[ "$state" = active ] && [ "$errors" -lt 5 ] && [ -z "$failure" ] && exit 0
[ -z "$failure" ] || stamp="$stamp.$failure"
[ -n "$(find "$stamp" -mmin -360 2>/dev/null)" ] && exit 0
env -u MISHE_TAUFTAUF_HOME "$site/bin/mishe" wall dm --source operator --to porter \
  --text "gk-bot needs attention: service=$state, errors in the last hour=$errors, last service failure=${failure:-none}. If the process restarted, its in-memory queue was discarded. See journalctl --user -u gk-bot and /home/mesh-home/gk-bot/README.md." && touch "$stamp"
