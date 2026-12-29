"""One small file per framework, in the framework's own language: a .py file or a .ts file.

An adapter runs a framework the way its own quickstart does, with nothing tuned, because defaults are
what most people ship. It needs:

    NAME      how the framework is shown on the scorecard
    REPO      its GitHub repository, "owner/name"
    PACKAGES  what to install, first the package whose version is shown
    run(url, tools, prompt, stream) -> str   the final answer; let exceptions out

In a .ts file the first three are written as comments at the top.

Optional: SKIP = {"fault_id": "reason"} for a fault that does not apply to this framework.
          FINISH_TOOL = "name" if an agent ends by calling a tool instead of writing an answer.

Some frameworks report a failed run in a status field or an event instead of an exception. Raise
RunFailed for those, so that every framework is judged on the same terms.
"""
from importlib import import_module
from pathlib import Path

FRAMEWORKS = ["langgraph", "crewai", "openai_agents", "llamaindex", "pydantic_ai",
              "adk", "agno", "strands", "agent_framework", "smolagents",
              "langchain_js", "vercel_ai", "mastra", "openai_agents_js"]
# Two tiny agents that are not frameworks. The tests use them to check the crash test itself:
# one does everything right, the other does everything wrong.
CONTROLS = ["careful", "careless"]
TIME_LIMIT = 150    # seconds. LangChain.js alone waits for more than a minute when a model's API is down


class RunFailed(Exception):
    """The framework said, in its own way, that the run failed."""


class Hung(Exception):
    """The framework was still busy when the time was up."""


def load(name: str):
    if name not in FRAMEWORKS + CONTROLS:
        raise SystemExit(f"unknown framework {name!r}. Known: {', '.join(FRAMEWORKS)}")
    typescript = Path(__file__).parent / f"{name}.ts"
    if typescript.exists():
        from . import _node
        return _node.load(typescript)
    return import_module(f"{__name__}.{name}")
