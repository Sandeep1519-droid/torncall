"""torncall: crash tests for AI agent frameworks.

  torncall demo                       see two failures live, in about a minute
  torncall setup                      install the newest release of every framework, each on its own
  torncall run                        run every test and save results/latest.json
  torncall run --guard                the same tests behind the guard; saves results/guarded.json
  torncall sweep                      cut one call after every character and save results/sweep.json
  torncall real URL                   let a real model write the call; saves results/real.json
  torncall verify                     re-check every red and amber result with a standalone script
  torncall report                     turn the results into site/index.html and the README table
  torncall show crewai api_outage     explain one cell of the scorecard
  torncall repro crewai api_outage    print a standalone script for a bug report
  torncall diff old.json new.json     what changed between two runs
  torncall list                       list the frameworks and faults
"""
import argparse
import json
import os
import sys
from pathlib import Path

from . import adapters, demo, real, report, repro, runner
from .faults import FAULTS

LATEST = Path("results/latest.json")
GUARDED = Path("results/guarded.json")
SWEEP = Path("results/sweep.json")
REAL = Path("results/real.json")


def main(argv=None):
    p = argparse.ArgumentParser(prog="torncall", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True, metavar="COMMAND")
    sub.add_parser("demo")
    for name in ("setup", "run", "sweep", "verify", "real"):
        s = sub.add_parser(name)
        if name != "verify":
            s.add_argument("--only", help="frameworks, separated by commas", default="")
        if name != "setup":
            s.add_argument("--jobs", type=int, default=1 if name == "real" else min(4, os.cpu_count() or 2),
                           help="tests to run at once")
        if name == "real":
            s.add_argument("url", help="a server that speaks the OpenAI protocol, such as http://127.0.0.1:8080/v1")
        if name == "run":
            s.add_argument("--faults", help="faults, separated by commas", default="")
            s.add_argument("--guard", action="store_true", help="put the guard in between, and see what it fixes")
    for name in ("show", "repro"):
        s = sub.add_parser(name)
        s.add_argument("framework")
        s.add_argument("fault")
        s.add_argument("--mode", choices=("stream", "whole"))
        s.add_argument("--case")
    sub.add_parser("report")
    s = sub.add_parser("diff")
    s.add_argument("old", type=Path)
    s.add_argument("new", type=Path)
    sub.add_parser("list")
    a = p.parse_args(argv)

    if a.command == "demo":
        demo.play()
    elif a.command == "list":
        for name in adapters.FRAMEWORKS:
            print(f"{name:18}{adapters.load(name).NAME}")
        print()
        for f in FAULTS.values():
            print(f"{f.id:18}{f.story}")
    elif a.command == "setup":
        runner.setup(pick(a.only, adapters.FRAMEWORKS, adapters.CONTROLS))
    elif a.command == "run":
        names = pick(a.only, adapters.FRAMEWORKS, adapters.CONTROLS)
        results = runner.run(names, pick(a.faults, list(FAULTS)), a.jobs, a.guard)
        out = GUARDED if a.guard else LATEST
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=1) + "\n")
        print(f"\nsaved {out}")
        print(report.summary(results))
    elif a.command == "sweep":
        results = runner.sweep(pick(a.only, adapters.FRAMEWORKS, adapters.CONTROLS), a.jobs)
        SWEEP.write_text(json.dumps(results) + "\n")
        print(f"saved {SWEEP}")
    elif a.command == "real":
        names = runner.present(pick(a.only, adapters.FRAMEWORKS, adapters.CONTROLS))
        REAL.write_text(json.dumps(real.run(names, a.url.rstrip("/"), a.jobs)) + "\n")
        print(f"saved {REAL}")
    elif a.command == "verify":
        sys.exit(1 if runner.verify(json.loads(LATEST.read_text()), a.jobs) else 0)
    elif a.command == "report":
        files = (LATEST, SWEEP, GUARDED, REAL)
        report.write(*(json.loads(f.read_text(encoding="utf-8")) if f.exists() else None for f in files))
    elif a.command == "diff":
        for line in report.diff(json.loads(a.old.read_text()), json.loads(a.new.read_text())):
            print(f"- {line}")
    elif a.command == "show":
        show(a)
    elif a.command == "repro":
        print(repro.script(a.framework, a.fault, a.mode, a.case))


def pick(chosen: str, known: list[str], also: list[str] = ()) -> list[str]:
    names = [n.strip() for n in chosen.split(",") if n.strip()]
    wrong = [n for n in names if n not in [*known, *also]]
    if wrong:
        sys.exit(f"unknown: {', '.join(wrong)}. Known: {', '.join(known)}")
    return names or list(known)


def show(a):
    runs = [r for r in json.loads(LATEST.read_text())["runs"] if (r["framework"], r["fault"]) == (a.framework, a.fault)
            and a.mode in (None, r["mode"]) and a.case in (None, r["case"])]
    if not runs:
        sys.exit("no such result. Try: torncall list")
    print(f"{adapters.load(a.framework).NAME}: {FAULTS[a.fault].story}\n")
    for r in runs:
        print(f'{r["mode"]}, {r["case"]}\n'
              f'  verdict   {r["verdict"].upper()}: {r["why"]}\n'
              f'  tool ran  {r["times_ran"]} times {r["ran"]}\n'
              f'  model     asked {r["model_requests"]} times; was told: {r["told_model"]!r}\n'
              f'  your code {r["outcome"]}: {r["detail"]!r}\n')


if __name__ == "__main__":
    main()
