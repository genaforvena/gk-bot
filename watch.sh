#!/bin/sh
# Tell the porter when the bot is down or jobs keep failing. At most one message per problem per 6 hours.
site=/home/mesh-home/grainneukeln/.mishe-tauftauf
stamp=${XDG_RUNTIME_DIR:-/tmp}/gk-bot-watch.sent
state=$(systemctl --user is-active gk-bot.service)
errors=$(journalctl --user -u gk-bot.service --since -1h --no-pager | grep -cE 'job error: [A-Za-z]*(Error|Expired)|poll error|Traceback')
[ "$state" = active ] && [ "$errors" -lt 5 ] && exit 0
[ -n "$(find "$stamp" -mmin -360 2>/dev/null)" ] && exit 0
env -u MISHE_TAUFTAUF_HOME "$site/bin/mishe" wall dm --source operator --to porter \
  --text "gk-bot needs attention: service=$state, errors in the last hour=$errors. See journalctl --user -u gk-bot and /home/mesh-home/gk-bot/README.md." && touch "$stamp"
