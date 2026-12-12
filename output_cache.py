"""Short-lived cache holding each chat's last delivered output.

Telegram cannot send back files above its fetch limit, so the next pass
needs a local copy. Only the last output per chat is kept: a new result
replaces the previous one, and every command chains from that last result.
"""

import os
from pathlib import Path
import shutil
import tempfile
import threading
import time


class OutputCache:
    def __init__(self, ttl=15 * 60, limit=120_000_000, now=time.monotonic):
        self.directory = None
        self.entries = {}
        self.ttl, self.limit, self.now = ttl, limit, now
        self.lock = threading.Lock()

    def forget(self, chat):
        _, path, _ = self.entries.pop(chat)
        path.unlink(missing_ok=True)

    def _expire(self):
        now = self.now()
        for chat, (expires, _, _) in list(self.entries.items()):
            if expires <= now:
                self.forget(chat)

    def expire(self):
        with self.lock:
            self._expire()

    def drop(self, chat):
        with self.lock:
            self._expire()
            if chat in self.entries:
                self.forget(chat)

    def _peek(self, chat):
        with self.lock:
            self._expire()
            return self.entries.get(chat)

    def put(self, chat, result):
        size = result.stat().st_size
        if size > self.limit:
            return
        with self.lock:
            self._expire()
            if self.directory is None:
                self.directory = tempfile.TemporaryDirectory(prefix="gk-next-")
            if chat in self.entries:
                self.forget(chat)
            while size + sum(entry[2] for entry in self.entries.values()) > self.limit:
                self.forget(next(iter(self.entries)))
            with tempfile.NamedTemporaryFile(dir=self.directory.name, delete=False) as temp:
                path = Path(temp.name)
            try:
                # Both the render and this cache live in the service's private /tmp.
                path.unlink()
                os.link(result, path)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            self.entries[chat] = (self.now() + self.ttl, path, size)

    def get(self, chat, destination):
        with self.lock:
            self._expire()
            cached = self.entries.get(chat)
            if cached:
                shutil.copyfile(cached[1], destination)
        return destination if cached else None
