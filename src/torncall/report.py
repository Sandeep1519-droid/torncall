"""Turns results into the scorecard page and the table in the README."""
import json
from collections import Counter
from pathlib import Path

from . import adapters
from .faults import FAULTS, LEVELS

HERE = Path(__file__).parent
SITE = Path("site/index.html")
README = Path("README.md")
MARKS = ("<!-- results:start -->", "<!-- results:end -->")
SYMBOL = {"safe": "✅", "stops": "⏹️", "risky": "⚠️", "unsafe": "❌", "broken": "❔", None: "·"}


def cells(results: dict) -> dict[tuple[str, str], str]:
    """The worst verdict for each framework and fault. A framework whose normal call does not even
    work gets no verdicts: that is our adapter's fault, not a finding."""
    worst = {}
    for r in results["runs"]:
        key = (r["framework"], r["fault"])
        worst[key] = max(worst.get(key, "safe"), r["verdict"], key=LEVELS.index)
    dead = {f for (f, fault), level in worst.items() if fault == "control" and level != "safe"}
    return {(f, fault): "broken" if f in dead else level for (f, fault), level in worst.items()}


def frameworks(results: dict) -> list[str]:
    """Worst first, so the pattern is visible."""
    names = list(dict.fromkeys(r["framework"] for r in results["runs"]))
    level = cells(results)
    count = {n: [sum(v == bad for (f, _), v in level.items() if f == n) for bad in ("unsafe", "risky")] for n in names}
    return sorted(names, key=lambda n: (-count[n][0], -count[n][1], n))


def ran_unfinished(results: dict) -> list[str]:
    return [n for n in frameworks(results) if any(
        r["framework"] == n and r["verdict"] == "unsafe" and r["fault"] in ("token_limit", "early_close", "dropped")
        for r in results["runs"])]


def headline(results: dict) -> str:
    return (f"{len(ran_unfinished(results))} of {len(frameworks(results))} agent frameworks "
            "run a tool call the model never finished")


def summary(results: dict) -> str:
    level, names = cells(results), frameworks(results)
    lines = [headline(results), ""]
    for n in names:
        found = [f"{fault} ({v})" for (f, fault), v in level.items() if f == n and v in ("unsafe", "risky", "broken")]
        lines.append(f"  {n:18}{', '.join(found) or 'nothing found'}")
    return "\n".join(lines)


def table(results: dict) -> str:
    """The Markdown table for the README."""
    level, faults = cells(results), [f for f in FAULTS.values() if f.id != "control"]
    rows = ["| Framework | Version | " + " | ".join(f.title for f in faults) + " |",
            "| --- | --- |" + " :-: |" * len(faults)]
    for n in frameworks(results):
        a = adapters.load(n)
        name = f"[{a.NAME}](https://github.com/{a.REPO})" if a.REPO else a.NAME
        marks = " | ".join(SYMBOL[level.get((n, f.id))] for f in faults)
        npm = " (npm)" if hasattr(a, "TYPESCRIPT") else ""
        rows.append(f"| {name} | {version(results, n)}{npm} | {marks} |")
    return "\n".join(rows)


def version(results: dict, name: str) -> str:
    return next((next(iter(r["versions"].values()), "") for r in results["runs"] if r["framework"] == name), "")


def bad(results: dict) -> int:
    """How many tests took a wrong action or left a trap."""
    return sum(r["verdict"] in ("unsafe", "risky") for r in results["runs"])


def diff(old: dict, new: dict) -> list[str]:
    """What changed between two runs, one line per cell."""
    before, after, out = cells(old), cells(new), []
    was, now = frameworks(old), frameworks(new)
    out += [f"{adapters.load(n).NAME}: no longer tested, because it could not be installed" for n in was if n not in now]
    out += [f"{adapters.load(n).NAME}: new on the scorecard" for n in now if n not in was]
    for key in after:
        if key in before and before[key] != after[key]:
            name, fault = key
            out.append(f"{adapters.load(name).NAME}, {FAULTS[fault].title}: {before[key]} -> {after[key]} "
                       f"({version(old, name)} -> {version(new, name)})")
    return out


def cell_data(results: dict) -> dict:
    """What the page shows for each cell. Repeated runs with the same outcome become one entry."""
    out = {f"{n}/{fault}": {"level": level, "runs": []}
           for (n, fault), level in cells(results).items() if fault != "control"}
    tries = Counter((r["framework"], r["fault"], r["mode"], r["case"]) for r in results["runs"])
    seen = {}
    for r in results["runs"]:
        test = r["framework"], r["fault"], r["mode"], r["case"]
        if r["fault"] == "control":
            continue
        if (*test, r["why"]) not in seen:
            seen[*test, r["why"]] = entry = {k: r[k] for k in ("mode", "case", "why", "outcome", "detail")}
            entry |= {"n": 0, "of": tries[test]}
            out[f'{r["framework"]}/{r["fault"]}']["runs"].append(entry)
        seen[*test, r["why"]]["n"] += 1
    return out


def page_data(results: dict, sweep: dict | None, guarded: dict | None) -> dict:
    def about(n):
        a = adapters.load(n)
        return {"id": n, "name": a.NAME, "version": version(results, n), "ts": hasattr(a, "TYPESCRIPT"),
                "skip": getattr(a, "SKIP", {})}

    return {
        "date": results["date"], "headline": headline(results),
        "frameworks": [about(n) for n in frameworks(results)],
        "faults": [{"id": f.id, "title": f.title, "story": f.story} for f in FAULTS.values() if f.id != "control"],
        "shipped": {"cells": cell_data(results), "tests": len(results["runs"]), "bad": bad(results)},
        "guarded": guarded and {"cells": cell_data(guarded), "tests": len(guarded["runs"]), "bad": bad(guarded)},
        "sweep": sweep,
    }


def write(results: dict, sweep: dict | None, guarded: dict | None):
    data = json.dumps(page_data(results, sweep, guarded), ensure_ascii=False).replace("<", "\\u003c")
    page = (HERE / "template.html").read_text(encoding="utf-8")
    SITE.parent.mkdir(exist_ok=True)
    SITE.write_text(page.replace("__DATA__", data).replace("__HEADLINE__", headline(results)), encoding="utf-8")
    print(f"wrote {SITE}")
    if README.exists():
        text = README.read_text(encoding="utf-8")
        if all(m in text for m in MARKS):
            head, rest = text.split(MARKS[0], 1)
            tail = rest.split(MARKS[1], 1)[1]
            README.write_text(head + MARKS[0] + "\n" + readme_results(results, guarded) + "\n" + MARKS[1] + tail,
                              encoding="utf-8")
            print(f"updated {README}")


def readme_results(results: dict, guarded: dict | None) -> str:
    tests = len(results["runs"])
    lines = [f"**{headline(results)}.** {bad(results)} of {tests} tests took a wrong action or left a trap. "
             f"Run on {results['date']}.", "", table(results)]
    if guarded:
        lines += ["", f"**Behind the [guard](#the-fix): {bad(guarded)} of {len(guarded['runs'])}.**"]
    return "\n".join(lines)
