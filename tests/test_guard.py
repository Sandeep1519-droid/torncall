"""The guard must stop every fault it promises to stop, and must not get in the way otherwise."""
import asyncio
import http.client
import json
import threading
import time
from dataclasses import dataclass
from datetime import date
from http.server import BaseHTTPRequestHandler
from typing import Annotated
from urllib.parse import urlparse

import pytest
from pydantic import BaseModel, Field

from torncall import Guard
from torncall.fakellm import Call, FakeLLM, Reply, Server
from torncall.faults import FAULTS
from torncall.worker import run_one

ARGS = '{"to": "ACC-42", "amount": 15000}'
# "unknown_tool" is missing: if a framework runs a different tool from the one the model named, no guard can know.
FIXED = [(f.id, mode, case) for f in FAULTS.values() if f.id not in ("control", "unknown_tool")
         for mode in f.modes for case in f.cases]


@pytest.mark.parametrize("fault,mode,case", FIXED)
def test_the_careless_agent_is_safe_behind_the_guard(fault, mode, case):
    assert run_one("careless", fault, mode, case)["verdict"] in ("unsafe", "risky")
    result = run_one("careless", fault, mode, case, guarded=True)
    assert result["verdict"] == "safe", result["why"]


# --- the model side -----------------------------------------------------------------------------------

def post(url, stream=True, headers=None):
    u = urlparse(url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    c.request("POST", u.path + "/chat/completions", json.dumps({"stream": stream, "messages": []}), headers or {})
    return c.getresponse()


@pytest.mark.parametrize("stream", [True, False])
def test_a_complete_reply_is_not_changed(stream):
    direct, behind = (FakeLLM(lambda n, body: Reply(calls=[Call("transfer", ARGS)])) for _ in range(2))
    with Guard(behind.url) as guard:
        assert post(guard.url, stream).read() == post(direct.url, stream).read()


@pytest.mark.parametrize("stream,end", [(True, "length"), (True, "early"), (True, "drop"), (False, "length")])
def test_a_reply_that_is_always_cut_becomes_an_error(stream, end):
    llm = FakeLLM(lambda n, body: Reply(calls=[Call("transfer", ARGS)], keep=29, end=end))
    with Guard(llm.url, retries=2, wait=0) as guard:
        reply = post(guard.url, stream)
        assert reply.status == 422 and b"3 times in a row" in reply.read()
    assert len(llm.requests) == 3


def test_a_model_that_cannot_be_reached_is_reported_as_such():
    with Guard("http://127.0.0.1:9/v1", retries=0) as guard:
        assert b"the connection to the model failed" in post(guard.url).read()


@pytest.mark.parametrize("end", ["early", "drop"])
def test_an_answer_that_is_cut_off_is_an_error_not_an_end(end):
    llm = FakeLLM(lambda n, body: Reply(text="I have paid everyone except", end=end))
    with Guard(llm.url, wait=0) as guard, pytest.raises((OSError, http.client.HTTPException)):
        post(guard.url).read()


def test_bad_json_is_never_passed_on_even_if_the_reply_says_it_is_finished():
    replies = [Reply(calls=[Call("transfer", '{"to": "ACC-42", "amount": 15')]), Reply(calls=[Call("transfer", ARGS)])]
    llm = FakeLLM(lambda n, body: replies[n])
    with Guard(llm.url, wait=0) as guard:
        assert b"15000" in post(guard.url, stream=False).read()


def test_text_is_not_held_back():
    first_half_seen = threading.Event()

    class SlowModel(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.end_headers()
            for text, finish in (("Hello", None), (" world", "stop")):
                event = {"choices": [{"index": 0, "delta": {"content": text}, "finish_reason": finish}]}
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode())
                assert first_half_seen.wait(5)      # only go on once the client has the first word

    server = Server(("127.0.0.1", 0), SlowModel)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with Guard(f"http://127.0.0.1:{server.server_port}/v1") as guard:
        reply = post(guard.url)
        assert b"Hello" in reply.readline()
        first_half_seen.set()
        assert b" world" in reply.read()
    server.shutdown()


def test_an_outage_is_waited_out_but_a_wrong_key_is_not():
    llm = FakeLLM(lambda n, body: Reply(status=[500, 429, 503, 200][n], text="ok"))
    with Guard(llm.url, wait=0) as guard:
        assert post(guard.url).status == 200
    llm = FakeLLM(lambda n, body: Reply(status=401))
    with Guard(llm.url, wait=0) as guard:
        assert post(guard.url).status == 401
    assert len(llm.requests) == 1


def test_a_loop_always_has_a_limit():
    llm = FakeLLM(lambda n, body: Reply(text="again"))
    with Guard(llm.url, max_requests=3) as guard:
        assert [post(guard.url).status for _ in range(5)] == [200, 200, 200, 422, 422]


# --- the tool side ------------------------------------------------------------------------------------

@pytest.fixture
def guard():
    with Guard("http://127.0.0.1:9") as g:
        yield g


def test_a_payment_runs_once_but_a_different_payment_still_runs(guard):
    paid = []

    def pay(to: str, amount: int) -> str:
        """Pay someone."""
        paid.append((to, amount))
        return f"sent {amount}"

    pay, = guard.tools(once=[pay])
    assert pay(to="A", amount=5) == "sent 5"
    assert "already ran" in pay(amount=5, to="A") and "sent 5" in pay("A", 5)
    assert pay(to="A", amount=6) == "sent 6"
    assert paid == [("A", 5), ("A", 6)]
    assert pay.__name__ == "pay" and pay.__doc__ == "Pay someone."


def test_calls_with_objects_are_told_apart_by_what_is_in_them(guard):
    class Order(BaseModel):
        to: str
        due: date

    @dataclass
    class Note:
        text: str

    paid = []

    def pay(order: Order, note: Note) -> str:
        paid.append(order.to)
        return "sent"

    pay, = guard.tools(once=[pay])
    for to in ("A", "B", "A"):
        pay(order={"to": to, "due": "2026-12-29"}, note={"text": "rent"})
    assert paid == ["A", "B"]


def test_a_run_context_from_the_framework_is_not_part_of_the_call(guard):
    class RunContext:
        __module__ = "pydantic_ai.tools"

    class InjectedState:
        __module__ = "langgraph.prebuilt"

    paid = []

    def pay(ctx: RunContext, to: str, state: Annotated[dict, InjectedState]) -> str:
        paid.append((to, state["step"]))
        return "sent"

    pay, = guard.tools(once=[pay])
    pay(RunContext(), to="A", state={"step": 1})
    assert "already ran" in pay(RunContext(), to="A", state={"step": 2})
    assert paid == [("A", 1)]


def test_a_tool_that_only_reads_may_run_again(guard):
    seen = []
    look, = guard.tools([lambda: seen.append(1) or len(seen)])
    assert [look(), look()] == [1, 2]


def test_the_same_payment_twice_at_the_same_moment_runs_once(guard):
    paid = []

    def pay(to: str):
        time.sleep(0.05)
        paid.append(to)
        return "sent"

    pay, = guard.tools(once=[pay])
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(pay(to="A"))) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert paid == ["A"] and answers.count("sent") == 1


def test_a_declared_limit_is_checked(guard):
    def pay(amount: Annotated[int, Field(ge=1, le=100)]):
        return f"sent {amount!r}"

    pay, = guard.tools(once=[pay])
    assert pay(amount=500) == "Not run: amount: Input should be less than or equal to 100."
    assert pay(amount="50") == "sent 50"
    assert pay().startswith("Not run: missing a required argument")


def test_the_model_never_sees_the_details_of_an_error(guard):
    def pay():
        raise RuntimeError("admin:hunter2")

    pay, = guard.tools(once=[pay])
    assert "hunter2" not in pay() and "RuntimeError" in pay()


def test_an_async_tool_works_the_same_way(guard):
    async def pay(to: str):
        await asyncio.sleep(0)
        return "sent"

    pay, = guard.tools(once=[pay])
    assert asyncio.run(pay(to="A")) == "sent"
    assert "already ran" in asyncio.run(pay(to="A"))


def test_a_signal_to_the_framework_is_let_through_and_may_run_again(guard):
    class Interrupt(Exception):
        __module__ = "langgraph.errors"

    def pay():
        raise Interrupt

    pay, = guard.tools(once=[pay])
    for _ in range(2):
        with pytest.raises(Interrupt):
            pay()
