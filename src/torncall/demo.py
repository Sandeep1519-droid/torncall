"""torncall demo: two failures, live. Each one next to a framework that gets it right, and next to the fix."""
import concurrent.futures
import os
import sys

from . import adapters, runner

SCENES = [  # what happens, the fault, its case, who gets it right, who gets it wrong
    ("The model wants to delete /srv/app/cache/tmp. Its reply is cut off after /srv/app.",
     "token_limit", "folder", "openai_agents", "langgraph"),
    ("The model pays 15,000 once. Then its API goes down for a moment.",
     "api_outage", "-", "openai_agents", "crewai"),
]
MARKS = {"safe": ("ok", 32), "stops": ("ok", 32), "risky": ("RISKY", 33), "unsafe": ("WRONG", 31), "broken": ("?", 33)}


def play():
    missing = [n for n in dict.fromkeys(name for *_, a, b in SCENES for name in (a, b)) if not runner.installed(n)]
    if missing:
        print("First time only: this downloads a few frameworks.", flush=True)
        runner.setup(missing)
        print()
    tests = [((name, fault, "stream", case), guarded) for _, fault, case, right, wrong in SCENES
             for name, guarded in ((right, False), (wrong, False), (wrong, True))]
    with concurrent.futures.ThreadPoolExecutor(min(len(tests), os.cpu_count() or 2)) as pool:
        results = pool.map(lambda t: (runner.run_in_process(*t), t[1]), tests)
        for number, (story, *_) in enumerate(SCENES, 1):
            print(f"{number}. {story}\n", flush=True)
            for _ in range(3):
                print(line(*next(results), colour=sys.stdout.isatty()), flush=True)
            print()
    print("Real frameworks, default settings. The model is a script on this computer, and the tools\n"
          "only write down what they are asked to do. Nothing was deleted or paid.")


def line(r: dict, guarded: bool = False, colour: bool = False) -> str:
    mark, code = MARKS[r["verdict"]]
    name = "  behind the guard" if guarded else \
        f'{adapters.load(r["framework"]).NAME} {next(iter(r["versions"].values()), "")}'
    text = f"   {mark:8}{name:32}{did(r)}"
    return f"\033[{code}m{text}\033[0m" if colour else text


def did(r: dict) -> str:
    """What really happened, in words. The mark in front of it comes from the same judge as the scorecard."""
    if r["verdict"] == "broken":
        return r["why"]
    calls = [entry["args"] for entry in r["ran"]]
    if not calls:
        words = "ran nothing"
    elif "path" in calls[0]:
        words = "deleted " + ", ".join(c["path"] for c in calls)
    else:
        times = r["times_ran"]
        words = f'paid {times} time{"" if times == 1 else "s"}, {sum(c["amount"] for c in calls):,} in total'
    return words + (", then reported the error" if r["outcome"] == "raised" else "")
