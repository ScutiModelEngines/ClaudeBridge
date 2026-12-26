"""Runs inside a Forge sandbox or on another server, started over SSH by connection.py. Standard library only, one file.

connection.py puts src/ui/project.py in front of it, which gives `project_context`. Both sides send frames:
one byte kind, four bytes channel, four bytes length, then the payload.
"""
import http.server
import json
import os
import queue
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

START, STDIN, HEAD, BODY, END = 1, 2, 3, 4, 5
OUT, EXIT, REQUEST, TRANSCRIPT, ERROR, DROP, ANSWER = 10, 11, 12, 13, 14, 15, 16
HEADER = struct.Struct(">BII")
ROOT = Path(os.environ.get("FORGE_WORKSPACE") or "/workspace").resolve()
TOOLS = Path.home() / ".claude-bridge" / "claude"
CLAUDE = TOOLS / "node_modules" / ".bin" / "claude"
MAX_BODY, MAX_FILE, PIECE = 64 << 20, 50 << 20, 4 << 20
OUTPUT_LOCK = threading.Lock()


def send(kind, payload=b"", channel=0):
    with OUTPUT_LOCK:
        sys.stdout.buffer.write(HEADER.pack(kind, channel, len(payload)) + payload)
        sys.stdout.buffer.flush()


def send_with(kind, head, data=b"", channel=0):
    send(kind, json.dumps(head).encode() + b"\n" + data, channel)


def receive():
    """The next frame, or None when the bridge is gone."""
    head = sys.stdin.buffer.read(HEADER.size)
    if len(head) < HEADER.size:
        return None
    kind, channel, length = HEADER.unpack(head)
    payload = sys.stdin.buffer.read(length)
    return (kind, channel, payload) if len(payload) == length else None


def use_root(folder):
    """The project folder of this connection. Forge says its own."""
    global ROOT
    if folder == "/workspace":
        return
    real = Path(folder).resolve()
    if not real.is_dir():
        raise ValueError("The project folder " + folder + " does not exist on the server.")
    if str(real) != folder:
        raise ValueError("The project folder " + folder + " is a link. Enter the folder it leads to: " + str(real))
    ROOT = real


def inside(path):
    """A folder of the workspace; the path starts with /workspace."""
    folder = (ROOT / path.removeprefix("/workspace").lstrip("/")).resolve()
    if folder != ROOT and ROOT not in folder.parents:
        raise ValueError("The folder is outside the project folder.")
    if not folder.is_dir():
        raise ValueError("The folder does not exist there.")
    return folder


def shown(folder):
    return "/workspace" if folder == ROOT else "/workspace/" + folder.relative_to(ROOT).as_posix()


def claude_version():
    try:
        return json.loads((TOOLS / "node_modules/@anthropic-ai/claude-code/package.json").read_text())["version"]
    except (OSError, ValueError, KeyError):
        return None


def look(start):
    return {"project": project_context(str(inside(start["path"]))), "claude": claude_version(),  # noqa: F821
            "npm": shutil.which("npm") is not None}, b""


def folders(start):
    folder = inside(start["path"])
    if start.get("name"):
        folder = folder / start["name"]
        folder.mkdir()
    names = sorted((p.name for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")), key=str.lower)
    return {"path": shown(folder), "parent": None if folder == ROOT else shown(folder.parent), "folders": names}, b""


def read_file(start):
    root = inside(start["path"])
    for name in (start["name"], Path(start["name"]).name):
        file = (root / name).resolve()
        if root in file.parents and file.is_file():
            if file.stat().st_size > MAX_FILE:
                raise ValueError("The file is larger than 50 MB.")
            return {"name": file.name}, file.read_bytes()
    return {"name": None}, b""


def install(start):
    if not shutil.which("npm"):
        raise ValueError("npm is missing there. Install Node.js 18 or newer on the server.")
    TOOLS.mkdir(parents=True, exist_ok=True)
    done = subprocess.run(["npm", "install", "--prefix", str(TOOLS), "--no-audit", "--no-fund",
                           "@anthropic-ai/claude-code@" + start["version"]],
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode or not CLAUDE.exists():
        raise ValueError("Claude Code could not be installed: " + done.stdout.decode(errors="replace").strip()[-300:])
    link = Path.home() / ".local" / "bin" / "claude"
    if not shutil.which("claude") and not link.is_symlink() and not link.exists():
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(CLAUDE)
    return {"claude": claude_version()}, b""


class Transcript:
    """Sends what Claude Code added to the conversation file, whole lines only."""

    def __init__(self, known):
        self.id, self.offset, self.path = known.get("id"), known.get("offset", 0), None
        self.answered, self.lock = False, threading.Lock()

    def watch(self):
        while True:
            time.sleep(1)
            self.sync()

    def sync_answer(self, session_id):
        """Claude Code writes the last rows a moment after it reports the end of a turn."""
        for _ in range(5):
            self.sync(session_id)
            if self.answered:
                break
            time.sleep(0.1)
        self.answered = False

    def sync(self, session_id=None):
        with self.lock:
            self._sync(session_id)

    def _sync(self, session_id):
        if session_id and session_id != self.id:
            self.id, self.offset, self.path = session_id, 0, None
        if not self.id or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", self.id):
            return
        try:
            if self.path is None:
                self.path = next((Path.home() / ".claude" / "projects").glob("*/" + self.id + ".jsonl"), None)
            if self.path is not None:
                self._send_new()
        except OSError:
            pass

    def _send_new(self):
        with self.path.open("rb") as file:
            if file.seek(0, 2) < self.offset:
                self.offset = 0
            file.seek(self.offset)
            waiting = b""
            while piece := file.read(PIECE):
                waiting += piece
                end = waiting.rfind(b"\n") + 1
                if end:
                    self.answered = self.answered or b'"type":"assistant"' in waiting[:end]
                    start, self.offset = self.offset, self.offset + end
                    send_with(TRANSCRIPT, {"id": self.id, "start": start, "end": self.offset}, waiting[:end])
                    waiting = waiting[end:]


class ModelServer:
    """The model address Claude Code uses here. Every request goes to the bridge, which decides what it may reach."""

    def __init__(self):
        self.answers, self.count, self.lock = {}, 0, threading.Lock()
        relay = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                relay.pass_on(self)

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.server.server_address[1]

    def pass_on(self, handler):
        handler.close_connection = True
        length = handler.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_BODY:
            return handler.send_error(413)
        body = handler.rfile.read(int(length))
        with self.lock:
            self.count += 1
            channel, answer = self.count, queue.Queue()
            self.answers[channel] = answer
        try:
            send_with(REQUEST, {"path": handler.path, "headers": dict(handler.headers.items())}, body, channel)
            while True:
                kind, payload = answer.get()
                if kind == HEAD:
                    head = json.loads(payload)
                    handler.send_response(head["status"])
                    for name, value in head["headers"].items():
                        handler.send_header(name, value)
                    handler.send_header("connection", "close")
                    handler.end_headers()
                elif kind == BODY:
                    handler.wfile.write(payload)
                    handler.wfile.flush()
                else:
                    return None
        except OSError:
            send(DROP, channel=channel)
        finally:
            self.answers.pop(channel, None)

    def answer(self, kind, channel, payload):
        waiting = self.answers.get(channel)
        if waiting is not None:
            waiting.put((kind, payload))


def feed(process, lines):
    try:
        while (data := lines.get()) is not None:
            process.stdin.write(data)
            process.stdin.flush()
        process.stdin.close()
    except OSError:
        pass


def pump(process, transcript):
    for line in process.stdout:
        try:
            said = json.loads(line)
            if said.get("type") == "result":
                transcript.sync_answer(said.get("session_id"))
            elif said.get("type") in ("system", "assistant", "user"):
                transcript.sync(said.get("session_id"))
        except (ValueError, AttributeError, TypeError):
            pass
        send(OUT, line)
    code = process.wait()
    transcript.sync()
    send(EXIT, json.dumps({"code": code}).encode())
    os._exit(0)


def run(start):
    folder = inside(start["path"])
    if not CLAUDE.exists():
        raise ValueError("Claude Code is not installed there. Open the connection under SSH connections and press Set up.")
    env = {**os.environ, **start["env"]}
    env["PATH"] = str(Path.home() / ".local" / "bin") + os.pathsep + env.get("PATH", "")
    env.pop("CLAUDE_CONFIG_DIR", None)  # Transcript reads the usual folder
    models = ModelServer() if start["relay"] else None
    if models:
        env["ANTHROPIC_BASE_URL"] = models.url
    process = subprocess.Popen([str(CLAUDE), *start["argv"]], cwd=str(folder), env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session=True)
    send_with(ANSWER, {})
    lines = queue.Queue()
    threading.Thread(target=feed, args=(process, lines), daemon=True).start()
    transcript = Transcript(start["transcript"])
    threading.Thread(target=pump, args=(process, transcript), daemon=True).start()
    threading.Thread(target=transcript.watch, daemon=True).start()
    while (frame := receive()) is not None:
        kind, channel, payload = frame
        if kind == STDIN:
            lines.put(payload)
        elif models:
            models.answer(kind, channel, payload)
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    os._exit(0)


def main():
    frame = receive()
    if frame is None:
        return
    start = json.loads(frame[2])
    try:
        use_root(start["root"])
        if start["op"] == "run":
            run(start)
        else:
            send_with(ANSWER, *{"look": look, "folders": folders, "read": read_file, "install": install}[start["op"]](start))
    except FileExistsError:
        send(ERROR, b"That folder already exists.")
    except (ValueError, OSError) as error:
        send(ERROR, str(error).encode())


main()
