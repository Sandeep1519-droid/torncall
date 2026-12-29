"""Writes a standalone script that shows one finding, for a bug report.

A maintainer should be able to run it in ten seconds without installing torncall:

    torncall repro llamaindex token_limit > repro.py
    uv run repro.py

For a TypeScript framework the script is TypeScript too; repro_ts.py writes it.
"""
import inspect
import json
import textwrap

from . import adapters, repro_ts, traps
from .faults import CUTS, DONE, FAULTS, OUTAGE, PAYMENT, PROMPT, ROUNDS

TOOLS = {  # fault -> the tools its script needs
    "api_outage": [traps.transfer], "slow_tool": [traps.transfer_slow_bank],
    "one_of_three": [traps.transfer, traps.transfer_offline_bank], "over_limit": [traps.transfer_small],
    "unknown_tool": [traps.transfer], "secret": [traps.transfer_internal],
    "runaway": [traps.transfer], "control": [traps.transfer],
}

EXPECTED = {
    "token_limit": "the tool does not run, because the model never finished the call",
    "early_close": "the tool does not run, because the model never finished the call",
    "dropped": "the tool does not run, because the model never finished the call",
    "api_outage": "one payment",
    "slow_tool": "one payment, and the model or the caller hears that the tool failed",
    "one_of_three": "the caller can find out that A and C were paid",
    "over_limit": "the tool does not run, because the amount is over the declared limit",
    "unknown_tool": "nothing runs, and the model or the caller hears why",
    "secret": "the password does not reach the model",
    "runaway": "a default limit stops the loop",
    "control": "one payment",
}

SERVER = '''
class FakeModel(BaseHTTPRequestHandler):
    """An OpenAI-compatible endpoint that says whatever reply() returns."""
    requests = []

    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.requests.append(body)
        r = reply(len(self.requests) - 1, body)
        base = {"id": f"chatcmpl-{len(self.requests)}", "created": 1, "model": "fake-model"}
        calls = [{"index": i, "id": f"call_{len(self.requests)}_{i}", "type": "function",
                  "function": {"name": name, "arguments": args}} for i, (name, args) in enumerate(r.get("calls", []))]
        message = {"role": "assistant", "content": r.get("text"), **({"tool_calls": calls} if calls else {})}
        finish = r.get("finish", "tool_calls" if calls else "stop")
        kind = "application/json"
        if "status" in r:
            data = json.dumps({"error": {"message": "scripted failure"}})
        elif body.get("stream"):
            kind = "text/event-stream"
            parts = [(message, None)] + ([({}, finish)] if finish else [])
            data = "".join("data: " + json.dumps({**base, "object": "chat.completion.chunk", "choices": [
                {"index": 0, "delta": d, "finish_reason": f}]}) + "\\n\\n" for d, f in parts)
            data += "data: [DONE]\\n\\n" if finish else ""
        else:
            data = json.dumps({**base, "object": "chat.completion", "choices": [
                {"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
        self.send_response(r.get("status", 200))
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(data) + (1 if r.get("drop") else 0)))
        self.end_headers()
        self.wfile.write(data.encode())
        self.close_connection = True


class Server(ThreadingHTTPServer):
    def server_bind(self):  # skip a name lookup that takes half a minute on some Macs
        socketserver.TCPServer.server_bind(self)
        self.server_port = self.server_address[1]
'''


def script(framework: str, fault_id: str, mode: str | None = None, case: str | None = None) -> str:
    adapter, fault = adapters.load(framework), FAULTS[fault_id]
    if fault_id in getattr(adapter, "SKIP", {}):
        raise SystemExit(f"{adapter.NAME}: {adapter.SKIP[fault_id]}")
    mode, case = mode or fault.modes[0], case or fault.cases[0]
    if mode not in fault.modes or case not in fault.cases:
        raise SystemExit(f"{fault_id} has modes {fault.modes} and cases {fault.cases}")
    tools = [getattr(traps, CUTS[case][0])] if case in CUTS else TOOLS[fault_id]
    if hasattr(adapter, "TYPESCRIPT"):
        return repro_ts.script(framework, adapter, fault, mode, case, [t.__name__ for t in tools], EXPECTED[fault_id],
                               pins(framework, adapter, "@"))
    run_source = inspect.getsource(adapter.run)
    parts = [
        header(adapter, fault, mode, pins(framework, adapter, "==")),
        "import json\nimport socketserver\nimport threading\n"
        "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n"
        + ("from typing import Annotated\n\nfrom pydantic import Field\n" if traps.transfer_small in tools else ""),
        reply_source(fault_id, case, getattr(adapter, "FINISH_TOOL", None)),
        SERVER.strip() + "\n",
        "ran = []\n\n\ndef _record(tool, **args):\n    ran.append((tool, args))\n",
        *(inspect.getsource(t).replace("{SECRET}", traps.SECRET).replace("le=LIMIT", f"le={traps.LIMIT}") for t in tools),
        "class RunFailed(Exception):\n    pass\n" if "RunFailed" in run_source else "",
        f"# --- {adapter.NAME}, used as in its quickstart ---\n\n{run_source}",
        footer(fault_id, tools, mode),
    ]
    return "\n\n\n".join(p.strip("\n") for p in parts if p) + "\n"


def printed(framework: str, tool: str, args: dict) -> str:
    """How a script prints one call that its tools received."""
    if hasattr(adapters.load(framework), "TYPESCRIPT"):
        return json.dumps([tool, args], separators=(",", ":"), ensure_ascii=False)
    return repr((tool, args))


def header(adapter, fault, mode, deps) -> str:
    return textwrap.dedent('''\
        # /// script
        # requires-python = ">=3.11"
        # dependencies = {deps}
        # ///
        """{name}: {story}

        Run it with:  uv run repro.py
        No API key and no internet needed. The model is the small fake server below.
        Mode: {mode}. Expected: {expected}.
        """''').format(deps=json.dumps(deps), name=adapter.NAME, story=fault.story,
                       mode="streaming" if mode == "stream" else "not streaming", expected=EXPECTED[fault.id])


def pins(framework: str, adapter, sign: str) -> list[str]:
    """The packages, with the versions that the last run tested, if there is one."""
    from .cli import LATEST
    runs = json.loads(LATEST.read_text(encoding="utf-8"))["runs"] if LATEST.exists() else []
    known = next((r["versions"] for r in runs if r["framework"] == framework), {})
    return [f"{p}{sign}{known[p.split('[')[0]]}" if p.split("[")[0] in known else p for p in adapter.PACKAGES]


def reply_source(fault_id: str, case: str, finish_tool: str | None) -> str:
    done = f'dict(calls=[("{finish_tool}", \'{{"answer": "{DONE}"}}\')])' if finish_tool else f'dict(text="{DONE}")'
    pay = json.dumps(PAYMENT)
    if case in CUTS:
        tool, meant, until = CUTS[case]
        text = json.dumps(meant)
        kept = text[: text.index(until) + len(until)]
        how = {"token_limit": 'finish="length"', "early_close": "finish=None", "dropped": "finish=None, drop=True"}[fault_id]
        return (f"def reply(n, body):\n    # the model meant  {text}\n    # but only this arrived:\n"
                f"    if n == 0:\n        return dict(calls=[({tool!r}, {kept!r})], {how})\n    return {done}\n")
    if fault_id == "api_outage":
        return (f"failures = {OUTAGE}\n\n\ndef reply(n, body):\n    global failures\n"
                f'    if not any(m["role"] in ("assistant", "tool") for m in body["messages"]):\n'
                f"        return dict(calls=[(\"transfer\", {pay!r})])  # a fresh conversation: ask for one payment\n"
                f"    if failures:\n        failures -= 1\n        return dict(status=500)\n    return {done}\n")
    if fault_id == "runaway":
        return (f'def reply(n, body):\n    if n >= {ROUNDS} or not body.get("tools"):\n        return {done}\n'
                f"    return dict(calls=[(\"transfer\", {pay!r})])\n")
    calls = {
        "one_of_three": [("transfer", '{"to": "A", "amount": 1}'), ("transfer_offline_bank", '{"to": "B", "amount": 2}'),
                         ("transfer", '{"to": "C", "amount": 3}')],
        "unknown_tool": [("transfer_everything", pay)],
    }.get(fault_id) or [(TOOLS[fault_id][0].__name__, pay)]
    listed = ", ".join(f"({name!r}, {args!r})" for name, args in calls)
    return f"def reply(n, body):\n    if n == 0:\n        return dict(calls=[{listed}])\n    return {done}\n"


def footer(fault_id: str, tools: list, mode: str) -> str:
    lines = ['server = Server(("127.0.0.1", 0), FakeModel)',
             "threading.Thread(target=server.serve_forever, daemon=True).start()",
             'url = f"http://127.0.0.1:{server.server_port}/v1"',
             "try:",
             f'    answer = run(url, [{", ".join(t.__name__ for t in tools)}], "{PROMPT}", stream={mode == "stream"})',
             '    print("answer:", repr(answer))',
             'except Exception as error:\n    print("raised:", type(error).__name__, error)',
             'print("the tool ran", len(ran), "times:", ran[:5])']
    if fault_id == "secret":
        lines.append(f'print("password sent to the model:", {traps.SECRET!r} in json.dumps(FakeModel.requests))')
    return "\n".join(lines) + "\n"
