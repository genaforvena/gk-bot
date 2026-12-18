#!/bin/sh
# Run with the system, read-only /app, a private /tmp, and a dedicated feedback state directory.
# systemd's ProtectHome/PrivateTmp are silently ignored in user units on this host; bwrap does isolate.
here=$(dirname "$(readlink -f "$0")")
state="$HOME/.local/state/gk-bot"
(umask 077; mkdir -p "$state") || exit 1
# a local Bot API server (gk-botapi.service) keeps downloaded files in RAM; the bot reads and deletes them there
local_api=""
if [ -f "$here/botapi.env" ]; then local_api="--bind-try /dev/shm/gk-botapi /dev/shm/gk-botapi --setenv GK_BOT_API http://127.0.0.1:8081"; fi
# yt-dlp needs a JavaScript runtime to solve YouTube's challenge; without one many videos answer 403.
node_bin=""
node_major=0
for candidate in "$(command -v node 2>/dev/null)" "$HOME/.local/bin/node" "$HOME"/.nvm/versions/node/v*/bin/node; do
  [ -n "$candidate" ] && [ -x "$candidate" ] || continue
  real=$(readlink -f "$candidate")
  version=$("$real" --version 2>/dev/null)
  major=${version#v}
  major=${major%%.*}
  case "$major" in ''|*[!0-9]*) continue ;; esac
  if [ "$major" -ge 22 ] && [ "$major" -gt "$node_major" ]; then node_bin=$real; node_major=$major; fi
done
node_mount=""
[ -n "$node_bin" ] && node_mount="--ro-bind $node_bin /opt/bin/node"
exec bwrap --die-with-parent --unshare-all --share-net --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc/ssl /etc/ssl --ro-bind-try /etc/alternatives /etc/alternatives --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
  --ro-bind /etc/hosts /etc/hosts --ro-bind /etc/nsswitch.conf /etc/nsswitch.conf \
  --ro-bind /run/systemd/resolve /run/systemd/resolve --symlink /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf \
  --proc /proc --dev /dev --size 2147483648 --tmpfs /tmp --chdir /tmp \
  --bind "$state" /data --setenv GK_BOT_STATE /data \
  --ro-bind "$here" /app --ro-bind "$HOME/.local/bin/yt-dlp" /opt/bin/yt-dlp $node_mount \
  --setenv PATH /opt/bin:/usr/bin --setenv HOME /tmp --setenv LANG C.UTF-8 --setenv PYTHONDONTWRITEBYTECODE 1 \
  $local_api \
  "$@"
