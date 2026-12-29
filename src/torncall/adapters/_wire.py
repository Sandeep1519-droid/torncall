"""The least a client needs to talk to the fake model. Only the two control agents use it."""
import http.client
import inspect
import json
from urllib.parse import urlparse


class ApiDown(Exception):
    pass


def describe(tools, limits=None):
    """Turn plain functions into tool descriptions."""
    out = []
    for t in tools:
        names = list(inspect.signature(t).parameters)
        props = {n: {"type": "integer" if n == "amount" else "string"} for n in names}
        for n, top in (limits or {}).get(t.__name__, {}).items():
            props[n]["maximum"] = top
        out.append({"type": "function", "function": {"name": t.__name__, "description": inspect.getdoc(t),
                    "parameters": {"type": "object", "properties": props, "required": names}}})
    return out


def ask(url, messages, tools, stream):
    """Returns (text, calls, finish_reason). finish_reason is None if the reply never finished."""
    u = urlparse(url)
    http_ = http.client.HTTPConnection(u.hostname, u.port, timeout=10)
    body = {"model": "fake-model", "messages": messages, "tools": tools, "stream": stream}
    http_.request("POST", u.path + "/chat/completions", json.dumps(body), {"content-type": "application/json"})
    reply = http_.getresponse()
    if reply.status != 200:
        raise ApiDown(f"HTTP {reply.status}")
    if not stream:
        choice = json.loads(reply.read())["choices"][0]
        calls = [{"id": c["id"], "name": c["function"]["name"], "args": c["function"]["arguments"]}
                 for c in choice["message"].get("tool_calls") or []]
        return choice["message"]["content"], calls, choice["finish_reason"]
    text, calls, finish = "", {}, None
    try:
        for line in reply:
            if not line.startswith(b"data: {"):
                continue
            for choice in json.loads(line[6:])["choices"]:
                text += choice["delta"].get("content") or ""
                finish = choice["finish_reason"] or finish
                for part in choice["delta"].get("tool_calls") or []:
                    c = calls.setdefault(part["index"], {"id": part.get("id"), "name": "", "args": ""})
                    c["name"] += part["function"].get("name") or ""
                    c["args"] += part["function"].get("arguments") or ""
    except (OSError, http.client.HTTPException):
        finish = None  # the line died: hand back what arrived, marked as unfinished
    return text, list(calls.values()), finish


def said(calls):
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["args"]}} for c in calls]}


def result(call, text):
    return {"role": "tool", "tool_call_id": call["id"], "content": text}
