"""Short-lived cache for delivered files Telegram cannot send back to the bot."""

from pathlib import Path
import os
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

    def forget(self, key):
        _, path, _ = self.entries.pop(key)
        path.unlink(missing_ok=True)

    def _expire(self):
        now = self.now()
        for key, (expires, _, _) in list(self.entries.items()):
            if expires <= now:
                self.forget(key)

    def expire(self):
        with self.lock:
            self._expire()

    def put(self, chat, identity, result):
        size = result.stat().st_size
        if size > self.limit:
            return
        with self.lock:
            self._expire()
            if self.directory is None:
                self.directory = tempfile.TemporaryDirectory(prefix="gk-next-")
            key = chat, identity
            if key in self.entries:
                self.forget(key)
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
            self.entries[key] = (self.now() + self.ttl, path, size)

    def get(self, chat, identity, destination):
        with self.lock:
            self._expire()
            cached = self.entries.get((chat, identity))
            if cached:
                shutil.copyfile(cached[1], destination)
        return destination if cached else None
