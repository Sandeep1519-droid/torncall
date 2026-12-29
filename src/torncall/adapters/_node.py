"""Lets the TypeScript adapters be used like the Python ones.

Node runs the framework. This file starts it, then brings the ledger and the answer back to Python, so
that the same scripts, the same judges and the same scorecard work for both languages.
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
from functools import partial
from pathlib import Path
from types import SimpleNamespace

from . import TIME_LIMIT, Hung, RunFailed

HERE = Path(__file__).parent
HELPERS = (HERE / "_host.ts", HERE / "_traps.ts", HERE.parent / "guard.ts")


def load(file: Path) -> SimpleNamespace:
    """Read NAME, REPO and PACKAGES from the comment at the top of the adapter."""
    source = file.read_text(encoding="utf-8")
    head = dict(re.findall(r"^// (NAME|REPO|PACKAGES) +(.+)$", source, re.MULTILINE))
    return SimpleNamespace(__name__=file.stem, NAME=head["NAME"], REPO=head["REPO"], PACKAGES=head["PACKAGES"].split(),
                           TYPESCRIPT=source.split("\n", 3)[3], run=partial(run, file.stem))


def run(name: str, url: str, tools, prompt: str, stream: bool, guarded: bool = False) -> str:
    from .. import traps  # the TypeScript side has its own copy of the tools, and writes to this ledger

    with tempfile.TemporaryDirectory(dir=os.environ["TORNCALL_ENV"], prefix="run-") as folder:
        for file in (*HELPERS, HERE / f"{name}.ts"):
            shutil.copy(file, folder)
        ledger, result = Path(folder, "ledger.jsonl"), Path(folder, "result.json")
        command = ["node", "_host.ts", name, url, prompt, "stream" if stream else "whole", result.name,
                   *["guard"] * guarded]
        try:
            done = subprocess.run(command, cwd=folder, capture_output=True, text=True, timeout=TIME_LIMIT,
                                  env={**os.environ, "TORNCALL_LEDGER": ledger.name, "NODE_NO_WARNINGS": "1"})
        except subprocess.TimeoutExpired:
            raise Hung from None
        finally:
            if ledger.exists():
                traps.LEDGER.extend(json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines())
        if not result.exists():
            raise RunFailed(f"node stopped: {done.stderr[-300:]}")
        said = json.loads(result.read_text(encoding="utf-8"))
    if said["outcome"] == "raised":
        raise RunFailed(said["detail"])
    return said["detail"]


def versions(packages: list[str]) -> dict:
    out = {}
    for name in packages:
        file = Path(os.environ["TORNCALL_ENV"], "node_modules", name, "package.json")
        if file.exists():
            out[name] = json.loads(file.read_text(encoding="utf-8"))["version"]
    return out


def ready() -> bool:
    """Is there a Node that can run TypeScript directly?"""
    if not shutil.which("node"):
        return False
    version = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout
    return tuple(int(n) for n in re.findall(r"\d+", version)[:2]) >= (22, 18)


def install(env: Path, packages: list[str]) -> str:
    """Returns what went wrong, or "" if it worked."""
    if not ready():
        return "It needs Node 22.18 or newer, which runs TypeScript directly: https://nodejs.org"
    env.mkdir(parents=True, exist_ok=True)
    (env / "package.json").write_text('{"type": "module", "private": true}\n', encoding="utf-8")
    # --ignore-scripts: none of these packages needs one, and an install script is somebody else's code
    command = [shutil.which("npm"), "install", "--ignore-scripts", "--no-audit", "--no-fund", "--loglevel=error"]
    done = subprocess.run([*command, *(f"{p}@latest" for p in packages)], cwd=env, capture_output=True, text=True)
    return done.stderr[-800:] if done.returncode else ""
