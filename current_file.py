"""Durable per-chat current file: one file per chat, kept until replaced.

Once a chat has sent a file — or received a mix — the bot always has a
current file to chain from: on new uploads and on every delivered result
the bytes are copied here (under the bot state directory, which survives
restarts unlike the job tmpdirs and the output cache). Nothing expires;
a new file simply replaces the old one.
"""

import os
from pathlib import Path
import shutil
import tempfile
import threading


class CurrentFileStore:
    def __init__(self, directory, limit=200_000_000):
        self.directory = Path(directory)
        self.limit = limit
        self.lock = threading.Lock()

    def _path(self, chat):
        return self.directory / f"chat-{chat}.bin"

    def path_for(self, chat):
        path = self._path(chat)
        return path if path.exists() else None

    def put(self, chat, source):
        """Copy source's bytes as chat's current file (atomically)."""
        try:
            if source.stat().st_size > self.limit:
                return
        except OSError:
            return
        with self.lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self.directory, prefix=".tmp-")
            try:
                with os.fdopen(fd, "wb") as out, open(source, "rb") as inp:
                    shutil.copyfileobj(inp, out, 1024 * 1024)
                os.replace(tmp, self._path(chat))
            except OSError:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise

    def get(self, chat, destination):
        """Copy chat's current file to destination, or None when there is none."""
        with self.lock:
            source = self._path(chat)
            if not source.exists():
                return None
            shutil.copyfile(source, destination)
            return destination

    def chats(self):
        if not self.directory.exists():
            return []
        found = []
        for path in self.directory.glob("chat-*.bin"):
            try:
                found.append(int(path.stem.split("-", 1)[1]))
            except (ValueError, IndexError):
                continue
        return found
