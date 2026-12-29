"""Gives each framework its own virtual environment, then runs every test in a fresh process."""
import concurrent.futures
import datetime
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__, adapters, repro
from .adapters import TIME_LIMIT, _node
from .faults import CUTS, FAULTS

HOME = Path(".torncall")            # virtual environments and scratch files; safe to delete
SRC = Path(__file__).resolve().parent.parent
PYTHON = "3.12"


def is_typescript(name: str) -> bool:
    return hasattr(adapters.load(name), "TYPESCRIPT")


def env_of(name: str) -> Path:
    return (HOME / "envs" / name).absolute()


def python_of(name: str) -> Path:
    """The Python that runs the test. A TypeScript framework is started by ours, through Node."""
    if name in adapters.CONTROLS or is_typescript(name):
        return Path(sys.executable)
    folder, exe = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    return env_of(name) / folder / exe


def installed(name: str) -> bool:
    return (env_of(name) / "node_modules").exists() if is_typescript(name) else python_of(name).exists()


def setup(names: list[str]):
    """Install the newest release of each framework."""
    if not shutil.which("uv"):
        raise SystemExit("torncall needs uv, a free Python installer: https://docs.astral.sh/uv/")
    for name in names:
        packages = adapters.load(name).PACKAGES
        env = env_of(name)
        print(f"{name}: installing {', '.join(packages)}", flush=True)
        if is_typescript(name):
            problem = _node.install(env, packages)
            if problem:
                print(f"{name}: SKIPPED. {problem}")
            continue
        for command in (["uv", "venv", "-q", "--allow-existing", "--python", PYTHON, str(env)],
                        ["uv", "pip", "install", "-q", "--upgrade", "--python", str(python_of(name)), *packages]):
            done = subprocess.run(command, capture_output=True, text=True)
            if done.returncode:
                print(f"{name}: FAILED\n{done.stderr[-800:]}")
                break


def plan(names: list[str], faults: list[str]) -> list[tuple[str, str, str, str]]:
    return [(name, fault, mode, case)
            for name in names for fault in faults
            if fault not in getattr(adapters.load(name), "SKIP", {})
            for mode in FAULTS[fault].modes for case in FAULTS[fault].cases
            for _ in range(FAULTS[fault].takes)]


def present(names: list[str]) -> list[str]:
    missing = [n for n in names if not installed(n)]
    if missing:
        print(f"not installed, so not tested: {', '.join(missing)}. To install them: torncall setup\n", flush=True)
    if len(missing) == len(names):
        raise SystemExit("nothing to test")
    return [n for n in names if n not in missing]


def run(names: list[str], faults: list[str], jobs: int, guarded: bool = False) -> dict:
    tests = plan(present(names), faults)
    runs = []
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for i, result in enumerate(pool.map(lambda test: run_in_process(test, guarded), tests), 1):
            runs.append(result)
            print(f'[{i}/{len(tests)}] {result["framework"]:18}{result["fault"]:14}{result["mode"]:7}'
                  f'{result["case"]:7}{result["verdict"].upper():7} {result["why"]}', flush=True)
    return {"date": datetime.date.today().isoformat(), "torncall": __version__,
            "python": PYTHON, "platform": platform.system(), "guarded": guarded, "runs": runs}


def run_in_process(test: tuple[str, str, str, str], guarded: bool = False) -> dict:
    name, fault, mode, case = test
    with tempfile.TemporaryDirectory(prefix="torncall-") as scratch:
        out = Path(scratch) / "result.json"
        command = [str(python_of(name)), "-m", "torncall.worker", *test, str(out), *["guard"] * guarded]
        try:
            done = subprocess.run(command, capture_output=True, text=True, timeout=TIME_LIMIT + 30,
                                  env=sealed_env(scratch, name), cwd=scratch)
            problem = done.stderr[-300:]
        except subprocess.TimeoutExpired:
            problem = "the test process did not stop"
        if out.exists():
            return json.loads(out.read_text())
    return {"framework": name, "fault": fault, "mode": mode, "case": case, "verdict": "broken",
            "why": f"The test process crashed: {problem}", "outcome": "crashed", "detail": problem,
            "ran": [], "times_ran": 0, "model_requests": 0, "told_model": "", "versions": {}}


def sweep(names: list[str], jobs: int) -> dict:
    """Cut one tool call after every character and record what each framework ran."""
    tests = [(name, case) for name in present(names) for case in CUTS]

    def one(test):
        name, case = test
        with tempfile.TemporaryDirectory(prefix="torncall-") as scratch:
            out = Path(scratch) / "result.json"
            command = [str(python_of(name)), "-m", "torncall.worker", name, "sweep", "stream", case, str(out)]
            subprocess.run(command, capture_output=True, timeout=900, env=sealed_env(scratch, name), cwd=scratch)
            return json.loads(out.read_text())

    cases = {case: {"tool": tool, "meant": meant, "text": json.dumps(meant), "ran": {}}
             for case, (tool, meant, _) in CUTS.items()}
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for (name, case), ran in zip(tests, pool.map(one, tests), strict=True):
            cases[case]["ran"][name] = ran
            wrong = sum(r is not None and r != cases[case]["meant"] for r in ran)
            print(f"{name:18}{case:8}{wrong} of {len(ran)} cuts run the wrong thing", flush=True)
    return {"date": datetime.date.today().isoformat(), "cases": cases}


def verify(results: dict, jobs: int) -> int:
    """Check every red and amber result a second time with its standalone bug-report script.
    The script has its own fake server, so a bug in this project's server cannot hide in both."""
    def test_of(r):
        return r["framework"], r["fault"], r["mode"], r["case"]

    def ledger_of(r):  # calls made in parallel may finish in any order
        return r["times_ran"], sorted(repro.printed(r["framework"], e["tool"], e["args"]) for e in r["ran"])

    seen, accused = {}, {}
    for r in results["runs"]:
        seen.setdefault(test_of(r), []).append(ledger_of(r))
        if r["verdict"] in ("unsafe", "risky"):
            accused.setdefault(test_of(r), r)

    def check(r: dict) -> tuple[dict, bool, str]:
        name, ts = r["framework"], is_typescript(r["framework"])
        text = repro.script(name, r["fault"], r["mode"], r["case"])
        for _ in range(FAULTS[r["fault"]].takes):  # a framework that races itself needs as many tries as in the test
            # a TypeScript script has to sit next to its node_modules
            with tempfile.TemporaryDirectory(prefix="torncall-", dir=env_of(name) if ts else None) as scratch:
                path = Path(scratch) / ("repro.ts" if ts else "repro.py")
                path.write_text(text, encoding="utf-8")
                env = {**sealed_env(scratch, name), "PYTHONPATH": ""}  # no torncall in sight
                done = subprocess.run(["node" if ts else str(python_of(name)), str(path)],
                                      capture_output=True, text=True, timeout=TIME_LIMIT + 30, env=env, cwd=scratch)
            same = any(f"the tool ran {times} times:" in done.stdout and all(call in done.stdout for call in calls)
                       for times, calls in seen[test_of(r)])
            if r["fault"] == "secret":
                same = same and "password sent to the model: true" in done.stdout.lower()
            if same:
                break
        return r, same, done.stdout[-400:] + done.stderr[-400:]

    wrong = 0
    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for r, same, output in pool.map(check, accused.values()):
            mark = "confirmed" if same else "DIFFERENT"
            print(f'{mark:10} {r["framework"]:18}{r["fault"]:14}{r["mode"]:7}{r["case"]}', flush=True)
            if not same:
                wrong += 1
                print(output)
    print(f"\n{len(accused) - wrong} of {len(accused)} findings confirmed by their standalone script")
    return wrong


def sealed_env(scratch: str, name: str) -> dict:
    """What the framework is allowed to see: no API keys, an empty home folder, and no internet.
    A wrong address or a chatty telemetry client hits a dead proxy instead of a paid service."""
    keep = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "LANG", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")}
    dead, local = "http://127.0.0.1:9", "127.0.0.1,localhost"
    proxies = {"HTTP_PROXY": dead, "HTTPS_PROXY": dead, "ALL_PROXY": dead, "NO_PROXY": local}
    return {**keep, **proxies, **{k.lower(): v for k, v in proxies.items()},
            "HOME": scratch, "USERPROFILE": scratch, "PYTHONPATH": str(SRC), "PYTHONDONTWRITEBYTECODE": "1",
            "TORNCALL_ENV": str(env_of(name))}
