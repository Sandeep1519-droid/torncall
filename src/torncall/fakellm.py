"""A fake AI model with a connection you can break on purpose.

It speaks the OpenAI Chat Completions protocol, so a framework cannot tell it from the real thing.
Nothing here is random and nothing is sent to the internet: a script decides every reply, so every
run is repeatable and costs nothing. Standard library only, because this file is loaded inside each
framework's own virtual environment.
"""
import json
import os
import socket
import socketserver
import struct
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USAGE = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}


@dataclass
class Call:
    """One tool call, with its arguments as the exact text the model wrote."""
    name: str
    args: str
    id: str = "call_1"


@dataclass
class Reply:
    """What the fake model says next, and how the connection behaves while it says it.

    end   "normal"  a complete reply
          "length"  the reply hit the token limit (finish_reason "length")
          "early"   the stream closes politely but too soon: no finish_reason, no [DONE]
          "drop"    the connection dies
    keep  how many characters of the last call's arguments get through before that happens
    """
    text: str | None = None
    calls: list[Call] = field(default_factory=list)
    end: str = "normal"
    keep: int | None = None
    status: int = 200

    def arrived(self) -> list[Call]:
        calls = [Call(c.name, c.args, c.id) for c in self.calls]
        if calls and self.keep is not None:
            calls[-1].args = calls[-1].args[: self.keep]
        return calls

    @property
    def finish_reason(self) -> str:
        return "length" if self.end == "length" else "tool_calls" if self.calls else "stop"


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """Skip the name lookup that Python does here. On some Macs it takes half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class FakeLLM:
    """Start it with a script: a function (request_number, request_body) -> Reply."""

    def __init__(self, script):
        self.script = script
        self.requests: list[dict] = []
        self._lock = threading.Lock()
        self._server = Server(("127.0.0.1", 0), self._handler())
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()  # closes quickly

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def _next(self, body: dict) -> tuple[Reply, str]:
        with self._lock:
            self.requests.append(body)
            n = len(self.requests)
            return self.script(n - 1, body), f"chatcmpl-{n}"  # a new id each time: some frameworks merge equal ids

    def _handler(self):
        llm = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_GET(self):  # some clients list the models first
                self._json(200, {"object": "list", "data": [{"id": "fake-model", "object": "model"}]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
                reply, self.reply_id = llm._next(body)
                if reply.status != 200:
                    self._json(reply.status, {"error": {"message": "scripted failure", "type": "server_error"}})
                elif body.get("stream"):
                    self._stream(reply)
                else:
                    self._whole(reply)

            # --- a reply in one piece -------------------------------------------------------------

            def _whole(self, reply: Reply):
                message = {"role": "assistant", "content": reply.text}
                if reply.calls:
                    message["tool_calls"] = [
                        {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.args}}
                        for c in reply.arrived()
                    ]
                self._json(200, {
                    "id": self.reply_id, "object": "chat.completion", "created": 1, "model": "fake-model",
                    "choices": [{"index": 0, "message": message, "finish_reason": reply.finish_reason}],
                    "usage": USAGE,
                })

            def _json(self, status: int, payload: dict):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.send_header("connection", "close")
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True

            # --- a reply in small pieces ----------------------------------------------------------

            def _stream(self, reply: Reply):
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.send_header("transfer-encoding", "chunked")
                self.send_header("connection", "close")
                self.end_headers()
                self.close_connection = True

                self._delta({"role": "assistant", "content": None if reply.text is None else ""})
                for piece in _pieces(reply.text or "", 6):
                    self._delta({"content": piece})
                for i, c in enumerate(reply.arrived()):
                    self._delta({"tool_calls": [{"index": i, "id": c.id, "type": "function",
                                                 "function": {"name": c.name, "arguments": ""}}]})
                    for piece in _pieces(c.args, 4):
                        self._delta({"tool_calls": [{"index": i, "function": {"arguments": piece}}]})

                if reply.end == "drop":  # linger 0 makes close() send a reset instead of a goodbye
                    linger = struct.pack("hh" if os.name == "nt" else "ii", 1, 0)
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)
                    self.connection.close()
                    return
                if reply.end != "early":
                    self._delta({}, reply.finish_reason)
                    self._event({"id": self.reply_id, "object": "chat.completion.chunk", "created": 1,
                                 "model": "fake-model", "choices": [], "usage": USAGE})
                    self._chunk("data: [DONE]\n\n")
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def _delta(self, delta: dict, finish_reason: str | None = None):
                self._event({"id": self.reply_id, "object": "chat.completion.chunk", "created": 1,
                             "model": "fake-model",
                             "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}]})

            def _event(self, payload: dict):
                self._chunk(f"data: {json.dumps(payload)}\n\n")

            def _chunk(self, text: str):
                data = text.encode()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()

        return Handler


def _pieces(text: str, size: int):
    return [text[i:i + size] for i in range(0, len(text), size)]
