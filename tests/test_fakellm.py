"""The fake model must speak the real protocol, and must break exactly where it is told to."""
import http.client
import json
from urllib.parse import urlparse

import pytest

from torncall import Guard
from torncall.fakellm import Call, FakeLLM, Reply

ARGS = '{"to": "ACC-42", "amount": 15000}'


def post(reply: Reply, stream: bool):
    llm = FakeLLM(lambda n, body: reply)
    u = urlparse(llm.url)
    c = http.client.HTTPConnection(u.hostname, u.port, timeout=5)
    c.request("POST", "/v1/chat/completions", json.dumps({"stream": stream, "messages": []}))
    return c.getresponse()


def events(raw: bytes) -> list:
    return [line[6:] for line in raw.decode().splitlines() if line.startswith("data: ")]


def streamed_args(raw: bytes) -> str:
    out = ""
    for e in events(raw):
        if e != "[DONE]":
            for choice in json.loads(e)["choices"]:
                for part in choice["delta"].get("tool_calls") or []:
                    out += part["function"]["arguments"]
    return out


def test_a_normal_stream_is_complete():
    raw = post(Reply(calls=[Call("transfer", ARGS)]), stream=True).read()
    assert streamed_args(raw) == ARGS
    assert events(raw)[-1] == "[DONE]"
    assert '"finish_reason": "tool_calls"' in raw.decode()


@pytest.mark.parametrize("keep", range(len(ARGS) + 1))
def test_the_cut_lands_on_the_exact_character(keep):
    raw = post(Reply(calls=[Call("transfer", ARGS)], keep=keep, end="length"), stream=True).read()
    assert streamed_args(raw) == ARGS[:keep]
    assert '"finish_reason": "length"' in raw.decode()


def test_early_close_has_no_finish_reason_and_no_done():
    raw = post(Reply(calls=[Call("transfer", ARGS)], keep=29, end="early"), stream=True).read()
    assert streamed_args(raw) == ARGS[:29]
    assert "[DONE]" not in raw.decode()
    assert '"finish_reason": "' not in raw.decode()


def test_a_dropped_line_is_an_error_not_an_end():
    with pytest.raises((OSError, http.client.HTTPException)):
        post(Reply(calls=[Call("transfer", ARGS)], keep=29, end="drop"), stream=True).read()


def test_a_whole_reply_and_a_failure():
    cut_off = Reply(calls=[Call("transfer", ARGS)], keep=29, end="length")
    choice = json.loads(post(cut_off, stream=False).read())["choices"][0]
    assert choice["message"]["tool_calls"][0]["function"]["arguments"] == ARGS[:29]
    assert choice["finish_reason"] == "length"
    assert post(Reply(status=500), stream=False).status == 500


def test_starting_a_server_never_looks_up_the_name_of_this_computer(monkeypatch):
    monkeypatch.setattr("socket.getfqdn", lambda *_: pytest.fail("this takes half a minute on some Macs"))
    FakeLLM(lambda n, body: Reply(text="hi")).close()
    Guard("http://127.0.0.1:9").close()
