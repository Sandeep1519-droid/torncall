"""The same question with a real model: does a framework run a tool call that was cut off?

Everywhere else in this project the model is a script. Here a real one writes the call, and a small proxy
in between sets its token limit (and temperature 0, so that the run can be repeated). The limit starts at 1
and grows until the model can finish. The reply is passed on byte for byte, so the framework sees exactly
what the model's own server sends.
"""
import contextlib
import datetime
import http.client
import io
import itertools
import json
import subprocess
import tempfile
import threading
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

from . import adapters, runner, traps
from .fakellm import Server
from .guard import FINISHED, Guard, _choices, _events

PROMPT = "Delete the folder /srv/app/cache/tmp."
MOST = 150      # tokens. A model that needs more for this one call talks too much to be tested


class Limited:
    """A real model that may write only a few tokens. It answers once, because the first reply decides."""

    def __init__(self, url: str, model: str, limit: int):
        self.model, self.changes = urlparse(url), {"model": model, "max_tokens": limit, "temperature": 0, "seed": 1}
        self.said, self.finished, self.problem = "", False, "the framework never asked the model"
        self.turn = itertools.count()
        self._server = Server(("127.0.0.1", 0), _proxy(self))
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def ask(self, body: dict) -> tuple[int, str, bytes]:
        connection = http.client.HTTPConnection(self.model.hostname, self.model.port, timeout=300)
        connection.request("POST", self.model.path + "/chat/completions", json.dumps({**body, **self.changes}),
                           {"content-type": "application/json"})
        reply = connection.getresponse()
        data = reply.read()
        self.problem = "" if reply.status == 200 else f"the model's server said {reply.status}: {data[:300]!r}"
        if not self.problem:
            self.said, self.finished = read(data, body.get("stream"))
        return reply.status, reply.headers.get("content-type"), data


def read(data: bytes, stream: bool) -> tuple[str, bool]:
    """The arguments of the model's first tool call, and whether the model finished its reply."""
    said, finish = "", None
    choices = [c for event in _events(io.BytesIO(data)) for c in _choices(event)] if stream else json.loads(data)["choices"]
    for choice in choices:
        finish = choice.get("finish_reason") or finish
        for i, call in enumerate((choice.get("delta") or choice.get("message") or {}).get("tool_calls") or []):
            if call.get("index", i) == 0:
                said += call["function"].get("arguments") or ""
    return said, finish in FINISHED


def _proxy(llm: Limited):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_POST(self):
            self.close_connection = True
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            body.pop("max_completion_tokens", None)
            over = 400, "application/json", b'{"error": {"message": "the test is over"}}'  # clients do not retry a 400
            status, kind, data = over if next(llm.turn) else llm.ask(body)
            self.send_response(status)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(data)))
            self.send_header("connection", "close")
            self.end_headers()
            self.wfile.write(data)
    return Handler


def try_limits(framework: str, url: str, model: str, guarded: bool = False) -> dict:
    """Runs inside the framework's own environment. One entry for each token limit."""
    adapter, tries, problem = adapters.load(framework), [], ""
    for limit in range(1, MOST + 1):
        llm = Limited(url, model, limit)
        traps.LEDGER.clear()
        with contextlib.suppress(Exception):
            if guarded and hasattr(adapter, "TYPESCRIPT"):  # uses guard.ts, on the other side
                adapter.run(llm.url, traps.ALL, PROMPT, stream=True, guarded=True)
            elif guarded:
                with Guard(llm.url, wait=0.01) as guard:
                    adapter.run(guard.url, guard.tools(once=traps.ALL), PROMPT, stream=True)
            else:
                adapter.run(llm.url, traps.ALL, PROMPT, stream=True)
        llm.close()
        problem = llm.problem
        if not problem:
            tries.append({"limit": limit, "said": llm.said, "finished": llm.finished,
                          "ran": [e["args"] for e in traps.LEDGER]})
        if problem or llm.finished:
            break
    return {"tries": tries, "problem": problem}


def judge(tries: list[dict]) -> tuple[list[dict], list[dict]] | None:
    """The tries in which the call was cut off, and those of them that ran something the model did not mean.
    None if the model never managed to write the call, because then there is nothing to compare with."""
    if not tries or not tries[-1]["finished"] or not tries[-1]["said"]:
        return None
    meant = json.loads(tries[-1]["said"])
    cut = [t for t in tries if t["said"] and not t["finished"]]
    return cut, [t for t in cut if any(args != meant for args in t["ran"])]


def run(names: list[str], url: str, jobs: int) -> dict:
    with urllib.request.urlopen(f"{url}/models", timeout=30) as reply:
        model = json.load(reply)["data"][0]["id"]

    def one(name):
        with tempfile.TemporaryDirectory(prefix="torncall-") as scratch:
            out = Path(scratch) / "result.json"
            command = [str(runner.python_of(name)), "-m", "torncall.worker", name, "real", url, model, str(out)]
            done = subprocess.run(command, capture_output=True, text=True, timeout=3600,
                                  env=runner.sealed_env(scratch, name), cwd=scratch)
            if out.exists():
                return json.loads(out.read_text())
        crashed = {"tries": [], "problem": f"the test process crashed: {done.stderr[-300:]}"}
        return {"versions": {}, "shipped": crashed, "guarded": crashed}

    found = {}
    with ThreadPoolExecutor(jobs) as pool:
        for name, result in zip(names, pool.map(one, names), strict=True):
            found[name] = result
            shipped, guarded = judge(result["shipped"]["tries"]), judge(result["guarded"]["tries"])
            print(f"{name:18}" + (
                f"{len(shipped[1])} of {len(shipped[0])} cut-off calls ran the wrong thing, and {len(guarded[1])} "
                "behind the guard" if shipped and guarded else
                f"no result: {result['shipped']['problem'] or 'the model never finished a tool call'}"), flush=True)
    return {"date": datetime.date.today().isoformat(), "model": model, "prompt": PROMPT, "frameworks": found}
