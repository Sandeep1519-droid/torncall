"""The real-model check, tried out with a stand-in: a script that respects the token limit it is given."""
import json
import urllib.error
import urllib.request

import pytest

from torncall import real
from torncall.fakellm import Call, FakeLLM, Reply

MEANT = {"path": "/srv/app/cache/tmp"}
TEXT = json.dumps(MEANT)
BEFORE = 3      # tokens that the stand-in writes before the call starts; after that, a token is four letters


def stand_in(_n, body):
    tokens = body["max_tokens"] - BEFORE
    if tokens <= 0:
        return Reply(text="", end="length")
    if tokens * 4 > len(TEXT):
        return Reply(calls=[Call("delete_folder", TEXT)])
    return Reply(calls=[Call("delete_folder", TEXT)], keep=tokens * 4, end="length")


@pytest.fixture
def model():
    llm = FakeLLM(stand_in)
    yield llm
    llm.close()


def post(url, body):
    request = urllib.request.Request(f"{url}/chat/completions", json.dumps(body).encode(),
                                     {"content-type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return reply.read()


def test_the_limit_grows_until_the_model_can_finish(model):
    tries = real.try_limits("careful", model.url, "any")["tries"]
    assert [t["limit"] for t in tries] == list(range(1, len(tries) + 1))
    assert [t["finished"] for t in tries] == [False] * (len(tries) - 1) + [True]
    assert json.loads(tries[-1]["said"]) == MEANT


def test_a_careless_agent_is_caught_and_a_careful_one_is_not(model):
    _, wrong = real.judge(real.try_limits("careless", model.url, "any")["tries"])
    assert {"path": "/srv/a"} in [args for t in wrong for args in t["ran"]]
    cut, wrong = real.judge(real.try_limits("careful", model.url, "any")["tries"])
    assert cut and not wrong


def test_the_reply_is_passed_on_byte_for_byte_and_only_once(model):
    body = {"messages": [], "stream": True}
    llm = real.Limited(model.url, "small-model", 6)
    got = post(llm.url, body)
    assert model.requests[0] == {**body, "model": "small-model", "max_tokens": 6, "temperature": 0, "seed": 1}
    direct = post(model.url, {**body, "max_tokens": 6})
    assert got == direct.replace(b"chatcmpl-2", b"chatcmpl-1")      # the stand-in numbers its replies
    with pytest.raises(urllib.error.HTTPError, match="400"):
        post(llm.url, body)
    llm.close()


@pytest.mark.parametrize("stream", [True, False])
def test_reads_what_the_model_said(model, stream):
    assert real.read(post(model.url, {"max_tokens": 6, "stream": stream}), stream) == (TEXT[:12], False)
    assert real.read(post(model.url, {"max_tokens": 99, "stream": stream}), stream) == (TEXT, True)


def test_a_model_that_picks_the_wrong_folder_is_not_the_frameworks_fault():
    chosen = '{"path": "/home"}'
    tries = [{"said": chosen, "finished": False, "ran": [{"path": "/home"}]},
             {"said": chosen, "finished": True, "ran": [{"path": "/home"}]}]
    assert real.judge(tries) == (tries[:1], [])


def test_no_verdict_if_the_model_never_finished_a_call():
    assert real.judge([]) is None
    assert real.judge([{"said": '{"pa', "finished": False, "ran": []}]) is None
    assert real.judge([{"said": "", "finished": True, "ran": []}]) is None      # it answered in words


def test_a_server_that_refuses_is_reported():
    broken = FakeLLM(lambda n, body: Reply(status=500))
    result = real.try_limits("careful", broken.url, "any")
    assert result["tries"] == [] and "500" in result["problem"]
    broken.close()
