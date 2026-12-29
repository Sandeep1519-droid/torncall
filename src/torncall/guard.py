"""The fix: a guard for the two places where an agent framework can hurt you.

    with Guard("https://api.openai.com/v1") as guard:                     # one guard for each task
        model = ChatOpenAI(model=..., base_url=guard.url)
        agent = create_agent(model, guard.tools([search], once=[transfer, delete_folder]))
        agent.invoke(...)

On the model side it is a small local proxy: a tool call is passed on only when the reply that contains it
is complete. On the tool side it checks declared limits, never repeats a call that changes something, and
keeps error details out of the conversation.

It is one file and needs only the standard library, so you can copy it into your project. (Limits are read
from pydantic Field declarations, so checking them needs pydantic, which you then already have.)

What it does not do: it knows the OpenAI Chat Completions protocol only, and it remembers calls in memory
only. If your process dies and you start the task again, the new guard knows nothing about the old one. When
real money moves, send your bank an idempotency key as well.
"""
import contextlib
import functools
import inspect
import json
import logging
import socketserver
import threading
import time
import typing
import urllib.error
import urllib.request
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

log = logging.getLogger("torncall.guard")
FINISHED = ("stop", "tool_calls", "function_call")   # any other ending means that the reply was cut off
# What comes from a framework itself is not an argument and not a failure: a run context that it hands to your
# tool, or an exception that is meant as a signal, such as LangGraph's interrupt().
FRAMEWORKS = ("langgraph.", "langchain", "pydantic_ai.", "agno.", "strands.", "agent_framework", "google.adk.",
              "agents.run_context", "agents.tool_context", "llama_index.", "workflows.", "crewai", "smolagents.")
NOT_COPIED = {"host", "connection", "keep-alive", "content-length", "transfer-encoding", "accept-encoding",
              "content-encoding", "date", "server"}


class CutOff(Exception):
    """The model's reply ended before it was complete."""


class Server(ThreadingHTTPServer):
    def server_bind(self):
        """Skip the name lookup that Python does here. On some Macs it takes half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Guard:
    def __init__(self, upstream: str, *, retries: int = 4, wait: float = 0.5, max_requests: int | None = 100,
                 port: int = 0):
        self.upstream, self.retries, self.wait = upstream.rstrip("/"), retries, wait
        self.max_requests, self.requests = max_requests, 0
        self.ran: dict[str, str | None] = {}            # call -> its result, or None while it is running
        self.lock = threading.Lock()
        self._server = Server(("127.0.0.1", port), _proxy(self))
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}/v1"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._server.shutdown()
        self._server.server_close()

    def tools(self, tools=(), *, once=()) -> list:
        """Wrap plain functions before you give them to the framework. List every tool that changes
        something under `once`: the same call with the same arguments then runs once in this task."""
        return [_wrap(self, t, False) for t in tools] + [_wrap(self, t, True) for t in once]


# --- the tool side ------------------------------------------------------------------------------------

def _wrap(guard: Guard, tool, once: bool):
    signature, (rules, own) = inspect.signature(tool), _declared(tool)

    def before(args, kwargs):
        """(call, key, None) if the tool may run, or (None, None, answer for the model) if it may not."""
        try:
            call = signature.bind(*args, **kwargs)
        except TypeError as error:
            return None, None, f"Not run: {error}."
        wrong = _check(call.arguments, rules)
        if wrong:
            log.warning("refused %s: %s", tool.__name__, wrong)
            return None, None, f"Not run: {wrong}"
        if not once:
            return call, None, None
        key = _key(tool, {name: value for name, value in call.arguments.items() if name not in own})
        with guard.lock:
            if key not in guard.ran:
                guard.ran[key] = None
                return call, key, None
            first = guard.ran[key]
        log.warning("did not repeat %s", key)
        return None, None, ("The same call is still running, so it was not started again." if first is None else
                            f"This call already ran in this task, so it was not run again. The first time: {first}")

    def after(key, result):
        if key:
            guard.ran[key] = str(result)
        return result

    def failed(key, error):
        if type(error).__module__.startswith(FRAMEWORKS):
            guard.ran.pop(key, None)
            raise error
        log.error("%s failed", tool.__name__, exc_info=error)             # the details are for you
        return after(key, f"The tool failed ({type(error).__name__}). It may or may not have taken effect, "
                          "so check before you try again.")               # and this is for the model

    @functools.wraps(tool)
    def guarded(*args, **kwargs):
        call, key, answer = before(args, kwargs)
        if answer:
            return answer
        try:
            return after(key, tool(*call.args, **call.kwargs))
        except Exception as error:
            return failed(key, error)

    @functools.wraps(tool)
    async def guarded_async(*args, **kwargs):
        call, key, answer = before(args, kwargs)
        if answer:
            return answer
        try:
            return after(key, await tool(*call.args, **call.kwargs))
        except Exception as error:
            return failed(key, error)

    return guarded_async if inspect.iscoroutinefunction(tool) else guarded


def _declared(tool) -> tuple[dict, set]:
    """What the tool declares about its arguments: a rule for each one that the model fills in, such as
    Annotated[int, Field(le=10_000)], and the names of those that the framework fills in, such as a run context."""
    rules, own = {}, set()
    with contextlib.suppress(Exception):                  # no pydantic, or hints that cannot be read
        from pydantic import TypeAdapter
        for name, hint in typing.get_type_hints(tool, include_extras=True).items():
            parts = (typing.get_origin(hint), *typing.get_args(hint), hint)
            if any((getattr(p, "__module__", None) or "").startswith(FRAMEWORKS) for p in parts):
                own.add(name)
                continue
            with contextlib.suppress(Exception):          # a type that pydantic does not know
                rules[name] = TypeAdapter(hint)
    return rules, own


def _check(arguments: dict, rules: dict) -> str:
    """Convert the arguments to their declared types, and say what is wrong with them, if anything."""
    wrong = []
    for name in arguments:
        if name in rules:
            try:
                arguments[name] = rules[name].validate_python(arguments[name])
            except ValueError as error:                   # pydantic's ValidationError is a ValueError
                wrong.append(f"{name}: {error.errors()[0]['msg']}.")
    return " ".join(wrong)


def _key(tool, arguments: dict) -> str:
    """The same text for the same call, whatever order the arguments come in."""
    def plain(value):
        if hasattr(value, "model_dump"):                  # a pydantic model
            return value.model_dump(mode="json")
        return vars(value) if hasattr(value, "__dataclass_fields__") else str(value)
    return f"{tool.__name__}({json.dumps(arguments, sort_keys=True, default=plain)})"


# --- the model side -----------------------------------------------------------------------------------

def complete(finish: dict, args: dict) -> bool:
    """Is it safe to pass on this reply? finish: choice -> finish_reason. args: (choice, call) -> text so far."""
    if not args:
        return not finish or any(finish.values())         # a text answer: it only has to end properly
    try:
        return (all(finish.get(choice) in FINISHED for choice, _ in args)
                and all(not text or isinstance(json.loads(text), dict) for text in args.values()))
    except ValueError:
        return False


def _proxy(guard: Guard):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_GET(self):
            self._forward(None)

        def do_POST(self):
            self._forward(self.rfile.read(int(self.headers.get("content-length", 0))))

        def _forward(self, body: bytes | None):
            self.close_connection, self.started = True, False
            self.is_chat = urlparse(self.path).path.endswith("/chat/completions")
            with guard.lock:
                guard.requests += 1
                spent = guard.max_requests is not None and guard.requests > guard.max_requests
            if spent:                                     # a loop always has a limit
                return self._refuse(f"this task has used its {guard.max_requests} model requests")
            for attempt in range(guard.retries + 1):
                last, pause = attempt == guard.retries, guard.wait * 2 ** attempt
                try:
                    with self._ask(body) as reply:
                        return self._stream(reply) if "event-stream" in reply.headers.get("content-type", "") \
                            else self._whole(reply)
                except urllib.error.HTTPError as error:
                    if last or (error.code < 500 and error.code != 429):
                        return self._send(error.code, error.headers, error.read())
                    with contextlib.suppress(TypeError, ValueError):
                        pause = max(pause, min(float(error.headers["retry-after"]), 30))
                except (CutOff, OSError, HTTPException) as error:
                    why = (f"the model's reply was cut off {error}" if isinstance(error, CutOff) else
                           f"the connection to the model failed ({error or type(error).__name__})")
                    log.warning("%s", why)
                    if self.started:                      # some text is out already, so break the line: that is
                        return self.connection.close()    # an error your framework understands
                    if last:
                        return self._refuse(f"{why}, {attempt + 1} times in a row")
                time.sleep(pause)

        def _ask(self, body):
            url = guard.upstream + self.path.removeprefix("/v1")
            headers = {k: v for k, v in self.headers.items() if k.lower() not in NOT_COPIED}
            return urllib.request.urlopen(urllib.request.Request(url, body, headers, method=self.command), timeout=600)

        def _whole(self, reply):
            data, finish, args = reply.read(), {}, {}
            if self.is_chat:
                for i, choice in enumerate(json.loads(data).get("choices") or []):
                    finish[i] = choice.get("finish_reason")
                    for n, call in enumerate(choice["message"].get("tool_calls") or []):
                        args[i, n] = (call.get("function") or {}).get("arguments") or ""
            if not complete(finish, args):
                raise CutOff("inside a tool call")
            self._send(reply.status, reply.headers, data)

        def _stream(self, reply):
            """Text goes through at once. From the first piece of a tool call on, everything is held back
            until the reply turns out to be complete."""
            held, finish, args = [], {}, {}
            for event in _events(reply):
                held.append(event)
                text = not self.is_chat
                for choice in _choices(event) if self.is_chat else ():
                    i, delta = choice.get("index", 0), choice.get("delta") or {}
                    finish[i] = choice.get("finish_reason") or finish.get(i)
                    text = text or bool(delta.get("content"))
                    for part in delta.get("tool_calls") or []:
                        n = part.get("index", 0)
                        args[i, n] = args.get((i, n), "") + ((part.get("function") or {}).get("arguments") or "")
                if text and not args:
                    self._write(reply, held)
            if not complete(finish, args):
                raise CutOff("inside a tool call" if args else "inside an answer")
            self._write(reply, held)
            self.wfile.write(b"0\r\n\r\n")

        def _write(self, reply, held: list):
            if not self.started:
                self.started = True
                self._head(reply.status, reply.headers)
                self.send_header("transfer-encoding", "chunked")
                self.end_headers()
            data = b"".join(held)
            held.clear()
            if data:
                self.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
                self.wfile.flush()

        def _send(self, status: int, headers, data: bytes):
            self._head(status, headers)
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _head(self, status: int, headers):
            self.send_response(status)
            for name, value in headers.items():
                if name.lower() not in NOT_COPIED:
                    self.send_header(name, value)
            self.send_header("connection", "close")

        def _refuse(self, why: str):
            """Answer with 422, which client libraries do not retry: trying again would not help."""
            log.error("%s", why)
            data = json.dumps({"error": {"message": f"torncall guard: {why}", "type": "torncall_guard"}}).encode()
            self._send(422, {"content-type": "application/json"}, data)
    return Handler


def _events(reply):
    """Split a stream into its events. An event ends with an empty line."""
    lines = []
    for line in reply:
        lines.append(line)
        if not line.strip():
            yield b"".join(lines)
            lines = []
    if lines:
        yield b"".join(lines)


def _choices(event: bytes) -> list:
    for line in event.splitlines():
        if line.startswith(b"data:") and line[5:].strip().startswith(b"{"):
            return json.loads(line[5:]).get("choices") or []
    return []
