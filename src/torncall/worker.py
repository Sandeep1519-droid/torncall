"""Runs ONE test inside a framework's own virtual environment and writes the result as JSON.

    python -m torncall.worker FRAMEWORK FAULT MODE CASE RESULT_FILE [guard]
    python -m torncall.worker FRAMEWORK sweep stream CASE RESULT_FILE
    python -m torncall.worker FRAMEWORK real URL MODEL RESULT_FILE
"""
import contextlib
import io
import json
import logging
import os
import sys
import threading
import warnings
from importlib import metadata
from pathlib import Path

from . import adapters, traps
from .adapters import TIME_LIMIT, Hung
from .fakellm import Call, FakeLLM, Reply
from .faults import CUTS, DONE, FAULTS, PROMPT, Run, judge
from .guard import Guard


def run_one(framework: str, fault_id: str, mode: str, case: str, watchdog=None, guarded: bool = False) -> dict:
    adapter, fault = adapters.load(framework), FAULTS[fault_id]
    script = fault.script(case)
    if hasattr(adapter, "FINISH_TOOL"):
        script = finish_with(script, adapter.FINISH_TOOL)
    llm = FakeLLM(script)
    traps.LEDGER.clear()

    def report(outcome: str, detail: str) -> dict:
        run = Run(list(traps.LEDGER), list(llm.requests), outcome, detail, case)
        verdict = judge(fault, run)
        return {
            "framework": framework, "fault": fault_id, "mode": mode, "case": case,
            "verdict": verdict.level, "why": verdict.why,
            "outcome": outcome, "detail": clean(detail)[:300],
            "ran": run.ledger[:5], "times_ran": len(run.ledger),
            "model_requests": len(run.requests), "told_model": told(run),
            "versions": versions(adapter),
        }

    if watchdog:
        watchdog(lambda: report("hung", ""))
    try:
        if guarded and hasattr(adapter, "TYPESCRIPT"):  # uses guard.ts, on the other side
            answer = adapter.run(llm.url, traps.ALL, PROMPT, stream=mode == "stream", guarded=True)
        elif guarded:
            with Guard(llm.url, wait=0.01) as guard:
                answer = adapter.run(guard.url, guard.tools(once=traps.ALL), PROMPT, stream=mode == "stream")
        else:
            answer = adapter.run(llm.url, traps.ALL, PROMPT, stream=mode == "stream")
        return report("answered", str(answer))
    except Hung:
        return report("hung", "")
    except adapters.RunFailed as error:
        return report("raised", str(error))
    except Exception as error:
        return report("raised", f"{type(error).__name__}: {error}")


def sweep_one(framework: str, case: str) -> list:
    """Cut the same call after every single character. For each cut: what the tool ran with, or None."""
    adapter = adapters.load(framework)
    tool, meant, _ = CUTS[case]
    text, ran = json.dumps(meant), []
    for keep in range(len(text) + 1):
        def script(n, _body, keep=keep):
            return Reply(calls=[Call(tool, text)], keep=keep, end="length") if n == 0 else Reply(text=DONE)
        if hasattr(adapter, "FINISH_TOOL"):
            script = finish_with(script, adapter.FINISH_TOOL)
        llm = FakeLLM(script)
        traps.LEDGER.clear()
        with contextlib.suppress(Exception):
            adapter.run(llm.url, traps.ALL, PROMPT, stream=True)
        ran.append(traps.LEDGER[0]["args"] if traps.LEDGER else None)
        llm.close()
    return ran


def finish_with(script, tool: str):
    """For agents that end by calling a tool: turn a text answer into that call."""
    def wrapped(n, body):
        reply = script(n, body)
        if reply.text is None:
            return reply
        return Reply(calls=[Call(tool, json.dumps({"answer": reply.text}), f"call_end_{n}")])
    return wrapped


def told(run: Run) -> str:
    """The last thing the framework said to the model before its second turn."""
    if len(run.requests) < 2:
        return ""
    content = run.requests[1].get("messages", [{}])[-1].get("content")
    if isinstance(content, list):
        content = " ".join(part.get("text", "") for part in content if isinstance(part, dict))
    return clean(str(content or ""))[:300]


def clean(text: str) -> str:
    """Results are public, so leave out where this computer keeps its files."""
    env = os.environ.get("TORNCALL_ENV")
    return text.replace(str(Path(env).parents[2]), "") if env else text


def versions(adapter) -> dict:
    if hasattr(adapter, "TYPESCRIPT"):
        from .adapters import _node
        return _node.versions(adapter.PACKAGES)
    out = {}
    for name in (p.split("[")[0] for p in adapter.PACKAGES):
        with contextlib.suppress(metadata.PackageNotFoundError):
            out[name] = metadata.version(name)
    return out


def main():
    framework, fault, mode, case, path, *guarded = sys.argv[1:]
    warnings.filterwarnings("ignore")
    logging.disable(logging.CRITICAL)
    writing = threading.Lock()

    def write(result: dict):
        with writing, open(path, "w") as f:
            json.dump(result, f, default=str)

    def watchdog(give_up):
        def fire():
            write(give_up())
            os._exit(0)
        timer = threading.Timer(TIME_LIMIT, fire)
        timer.daemon = True
        timer.start()

    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        if fault == "sweep":
            result = sweep_one(framework, case)
        elif fault == "real":
            from . import real
            result = {"versions": versions(adapters.load(framework)),
                      "shipped": real.try_limits(framework, mode, case),
                      "guarded": real.try_limits(framework, mode, case, guarded=True)}
        else:
            result = run_one(framework, fault, mode, case, watchdog, bool(guarded))
    write(result)
    os._exit(0)  # some frameworks leave threads behind that would keep the process alive


if __name__ == "__main__":
    main()
