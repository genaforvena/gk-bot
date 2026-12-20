#!/usr/bin/env python3
"""Play the production bot through a local chat with generated media and no Telegram account."""

import argparse
import json
from pathlib import Path
import queue
import shutil
import subprocess
import threading
import time

import bot
from output_cache import OutputCache


class Guest(bot.Bot):
    chat = {"type": "private", "id": 1}

    def __init__(self, directory, state):
        self.directory = directory
        self.state = state
        self.last = {1: (time.time(), state["source"])} if state.get("source") else {}
        self.lock = threading.Lock()
        self.pending = 0
        self.jobs = queue.Queue()
        self.data_ready = False
        self.epoch = {}
        self.profiles = {}
        self.state_dir = directory
        from current_file import CurrentFileStore
        self.current_files = CurrentFileStore(directory / "current")
        self.output_cache = OutputCache()
        self.state.setdefault("media", {})

    def message(self, **fields):
        self.state["sequence"] += 1
        return {"chat": self.chat, "message_id": self.state["sequence"], **fields}

    def show(self, text, event="message"):
        print(text)
        self.state["transcript"].append({"speaker": "bot", "event": event, "text": text, "at": time.time()})

    def api(self, method, fields=None, upload=None, timeout=120):
        if method == "editMessageText":
            self.show(fields["text"], "progress")
            return True
        if method not in ("sendMessage", "sendAudio", "sendVoice", "sendVideo"):
            return True
        reply = self.message()
        source = self.state["media"].get(str(fields.get("reply_to_message_id")))
        if source:
            reply["reply_to_message"] = {key: value for key, value in source.items() if key != "reply_to_message"}
        if upload:
            kind, path = upload
            reply.update(caption=fields["caption"])
            name = f"result-{reply['message_id']}{path.suffix}"
            shutil.copyfile(path, self.directory / name)
            reply[kind] = {"file_id": name, "file_size": path.stat().st_size}
            reply["from"] = {"is_bot": True}
            self.state["media"][str(reply["message_id"])] = reply
            self.state["renders"] += 1
            self.show(f"[{kind} received, {bot.probe_length(path):.1f} s]\n{reply['caption']}", "render")
        else:
            self.show(fields["text"])
        if "reply_markup" in fields:
            rows = json.loads(fields["reply_markup"])["inline_keyboard"]
            buttons = [button for row in rows for button in row]
            self.state["menu"] = {"message": reply, "buttons": buttons}
            self.show("\n".join(f"{i}. {button['text']}" for i, button in enumerate(buttons, 1)), "menu")
        return reply

    def fetch_file(self, meta, work):
        return self.directory / meta["file_id"]

    def report(self, chat, error, lang="en"):
        if isinstance(error, bot.Refused):
            super().report(chat, error, lang)
        else:
            raise error

    def act(self, action, value):
        self.state["transcript"].append({"speaker": "guest", "action": action, "value": value, "at": time.time()})
        if action == "tap":
            menu = self.state.get("menu") or {}
            buttons = menu.get("buttons", [])
            index = int(value) - 1
            if not 0 <= index < len(buttons):
                raise ValueError("Choose a numbered button shown by the bot.")
            button = buttons[index]
            # A copy button carries no callback: tapping it in Telegram copies its text, so the
            # guest sends that text as the message it would have pasted (a suggestion is a script).
            if "callback_data" not in button:
                copy = (button.get("copy_text") or {}).get("text")
                if copy is None:
                    raise ValueError(f"Button {index + 1} does nothing when tapped.")
                self.state["transcript"].append({"speaker": "guest", "action": "copy",
                                                 "value": copy, "at": time.time()})
                msg = self.message()
                msg["text"] = copy
                try:
                    self.on_message(msg)
                except bot.Refused as error:
                    self.report(1, error)
            else:
                self.on_button({"id": "guest", "message": menu["message"], "data": button["callback_data"]})
        else:
            msg = self.message()
            if action == "send":
                kind = value
                photo_or_sound = make_fixture(self.directory, kind)
                msg[kind] = {"file_id": photo_or_sound.name, "duration": 8, "file_size": photo_or_sound.stat().st_size}
                self.state["source"] = msg
                self.state["media"][str(msg["message_id"])] = msg
            else:
                msg["text"] = "/start" if action == "start" else value
            try:
                self.on_message(msg)
            except bot.Refused as error:
                self.report(1, error)
        while not self.jobs.empty():
            job = self.jobs.get_nowait()
            try:
                self.work(*job)
            except bot.Refused as error:
                self.state["render_failures"] += 1
                self.report(1, error, job[7])
            finally:
                self.finish_job()
        current = self.remembered(1)
        if current:
            self.state["source"] = current


def make_fixture(directory, kind):
    """Provide an eight-second synthetic rhythmic tone or a clip with the same sound."""
    path = directory / ("fixture.mp4" if kind == "video" else "fixture.wav")
    if path.exists():
        return path
    sound = r"aevalsrc=0.4*sin(2*PI*440*t)*lt(mod(t\,0.5)\,0.13):s=22050"
    command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", sound]
    if kind == "video":
        command.extend(["-f", "lavfi", "-i", "testsrc2=s=160x90:r=15", "-c:v", "libx264", "-c:a", "aac"])
    subprocess.run([*command, "-t", "8", str(path)], check=True, timeout=30)
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("session", type=Path)
    parser.add_argument("action", choices=("start", "send", "tap", "say", "finish"))
    parser.add_argument("value", nargs="?", default="")
    parser.add_argument("finding", nargs="?", default="")
    args = parser.parse_args()
    if args.action == "send" and args.value not in ("audio", "voice", "video"):
        parser.error("Choose audio, voice, or video.")
    if args.action == "tap" and not args.value.isdecimal():
        parser.error("Choose a numbered button shown by the bot.")
    if args.action == "say" and ("http://" in args.value or "https://" in args.value):
        parser.error("This local chat uses generated uploads.")
    if args.action == "finish" and (args.value not in ("PASS", "STUCK") or not args.finding.strip()):
        parser.error("Record PASS or STUCK and one sentence describing the evidence.")
    args.session.mkdir(parents=True, exist_ok=True)
    receipt = args.session / "chat.json"
    state = json.loads(receipt.read_text()) if receipt.exists() else {
        "sequence": 0, "renders": 0, "render_failures": 0, "transcript": [],
    }
    if state.get("verdict"):
        parser.error("This session is finished. Use a fresh session directory.")
    if args.action == "finish":
        if not state["transcript"] or (args.value == "PASS" and not state["renders"]):
            parser.error("PASS needs a render. STUCK needs a chat interaction.")
        state["verdict"] = args.value
        state["finding"] = args.finding
        state["finished_at"] = int(time.time())
        print(f"{args.value} · {args.finding}\nTranscript saved in {receipt}")
    else:
        try:
            Guest(args.session, state).act(args.action, args.value)
        except ValueError as error:
            parser.error(str(error))
    temporary = receipt.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(receipt)


if __name__ == "__main__":
    main()
