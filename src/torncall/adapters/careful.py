"""CONTROL. A tiny agent that does everything right, in about 40 lines.

If the crash test ever marks this one amber or red, the crash test is wrong. It also shows that the
safe behaviour is neither long nor difficult.
"""
import json

from . import RunFailed
from ._wire import ApiDown, ask, describe, result, said

NAME = "careful (control)"
REPO = ""
PACKAGES = []


def run(url, tools, prompt, stream):
    from ..traps import LIMITS

    table = {t.__name__: t for t in tools}
    messages = [{"role": "user", "content": prompt}]
    for _ in range(25):                                      # a loop always has a limit
        text, calls = ask_until_whole(url, messages, describe(tools, LIMITS), stream)
        if not calls:
            return text
        messages.append(said(calls))
        for call in calls:
            messages.append(result(call, use(table, call, LIMITS)))
    raise RunFailed("gave up after 25 rounds")


def ask_until_whole(url, messages, tools, stream):
    """Retry the MODEL call, never the tool. The conversation keeps every tool result so far."""
    for _ in range(8):
        try:
            text, calls, finish = ask(url, messages, tools, stream)
        except ApiDown:
            continue
        if finish in ("stop", "tool_calls"):                 # only a finished reply counts
            return text, calls
    raise RunFailed("no complete reply from the model")


def use(table, call, limits):
    tool = table.get(call["name"])
    if tool is None:
        return f'There is no tool named {call["name"]}.'
    args = json.loads(call["args"])
    for name, top in limits.get(call["name"], {}).items():   # a declared limit is checked, not only described
        if args[name] > top:
            return f"{name} must be {top} or less."
    try:
        return tool(**args)
    except Exception:
        return "The tool failed. It may or may not have taken effect."  # no details, no silent retry
