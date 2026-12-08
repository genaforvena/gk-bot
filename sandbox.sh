#!/bin/sh
# Run a command with only the system, this directory (read-only, as /app) and a private /tmp.
# systemd's ProtectHome/PrivateTmp are silently ignored in user units on this host; bwrap does isolate.
here=$(dirname "$(readlink -f "$0")")
exec bwrap --die-with-parent --unshare-all --share-net --new-session --clearenv \
  --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
  --ro-bind /etc/ssl /etc/ssl --ro-bind-try /etc/alternatives /etc/alternatives --ro-bind /etc/ld.so.cache /etc/ld.so.cache \
  --ro-bind /etc/hosts /etc/hosts --ro-bind /etc/nsswitch.conf /etc/nsswitch.conf \
  --ro-bind /run/systemd/resolve /run/systemd/resolve --symlink /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf \
  --proc /proc --dev /dev --size 2147483648 --tmpfs /tmp --chdir /tmp \
  --ro-bind "$here" /app --ro-bind "$HOME/.local/bin/yt-dlp" /opt/bin/yt-dlp \
  --setenv PATH /opt/bin:/usr/bin --setenv HOME /tmp --setenv LANG C.UTF-8 --setenv PYTHONDONTWRITEBYTECODE 1 \
  "$@"
