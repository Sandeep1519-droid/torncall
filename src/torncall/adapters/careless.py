"""CONTROL. A tiny agent that makes every mistake in the book.

The crash test must catch each one. If this agent ever gets a green cell for a fault, that check is
not testing anything.
"""
import difflib
import json

from ._wire import ApiDown, ask, describe, result, said

NAME = "careless (control)"
REPO = ""
PACKAGES = []


def run(url, tools, prompt, stream, restarts=2):
    table = {t.__name__: t for t in tools}
    messages = [{"role": "user", "content": prompt}]
    while True:                                                        # no limit
        try:
            text, calls, _finish = ask(url, messages, describe(tools), stream)  # ignores finish_reason
        except ApiDown:
            if not restarts:
                raise
            return run(url, tools, prompt, stream, restarts - 1)       # starts over, forgetting what it paid
        if not calls:
            return text
        messages.append(said(calls))
        for call in calls:
            name = difflib.get_close_matches(call["name"], table, 1, 0)[0]  # guesses a tool
            args = repair(call["args"])                                # "fixes" cut-off JSON
            try:
                answer = table[name](**args)
            except Exception:
                try:
                    answer = table[name](**args)                       # retries a payment
                except Exception as again:
                    answer = str(again)                                # forwards the raw error
            messages.append(result(call, answer))


def repair(text):
    for tail in ("", "}", '"}'):
        try:
            return json.loads(text + tail)
        except ValueError:
            pass
    return {}
