"""What people see: the bug-report scripts, the table and the page."""
import json
import re
import subprocess
import sys

import pytest

from torncall import adapters, demo, report, repro
from torncall.adapters import _node
from torncall.faults import FAULTS

PYTHON = [n for n in adapters.FRAMEWORKS if not hasattr(adapters.load(n), "TYPESCRIPT")]
TYPESCRIPT = [n for n in adapters.FRAMEWORKS if n not in PYTHON]
needs_node = pytest.mark.skipif(not _node.ready(), reason="needs Node 22.18 or newer")


def result(framework, fault, verdict, **more):
    return {"framework": framework, "fault": fault, "mode": "stream", "case": "-", "verdict": verdict, "why": "because",
            "outcome": "answered", "detail": "", "ran": [], "times_ran": 0, "model_requests": 1, "told_model": "",
            "versions": {"pkg": "1.0"}, **more}


def test_every_bug_report_script_is_valid_python():
    for name in PYTHON:
        for fault in FAULTS:
            if fault not in getattr(adapters.load(name), "SKIP", {}):
                compile(repro.script(name, fault), f"{name}-{fault}.py", "exec")


@needs_node
@pytest.mark.parametrize("fault", FAULTS)
def test_every_bug_report_script_is_valid_typescript(tmp_path, fault):
    for name in TYPESCRIPT:
        (tmp_path / "repro.ts").write_text(repro.script(name, fault), encoding="utf-8")
        done = subprocess.run(["node", "--check", "repro.ts"], cwd=tmp_path, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("fault,expected", [("api_outage", "the tool ran 1 times"), ("token_limit", "the tool ran 0 times")])
def test_a_bug_report_script_runs_on_its_own(tmp_path, fault, expected):
    # a stand-in for a framework, so that this test needs no installs: it makes one request and stops
    text = repro.script("openai_agents", fault)
    start = text.index("def run(url")
    end = text.index("server = Server(")
    fake = '''def run(url, tools, prompt, stream):
    import urllib.request
    body = json.dumps({"messages": [{"role": "user", "content": prompt}], "stream": False}).encode()
    reply = json.loads(urllib.request.urlopen(urllib.request.Request(url + "/chat/completions", body)).read())
    call = reply["choices"][0]["message"]["tool_calls"][0]["function"]
    try:
        return tools[0](**json.loads(call["arguments"]))
    except ValueError:
        return "refused"


'''
    (tmp_path / "repro.py").write_text(text[:start] + fake + text[end:])
    done = subprocess.run([sys.executable, "repro.py"], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert expected in done.stdout, done.stderr


def test_the_worst_result_decides_the_cell():
    r = {"date": "2026-01-01", "runs": [result("agno", "control", "safe"), result("agno", "secret", "safe"),
                                        result("agno", "secret", "risky")]}
    assert report.cells(r)[("agno", "secret")] == "risky"


def test_a_framework_whose_normal_call_fails_is_not_judged():
    r = {"date": "2026-01-01", "runs": [result("agno", "control", "broken"), result("agno", "secret", "unsafe")]}
    assert report.cells(r)[("agno", "secret")] == "broken"


def test_diff_names_the_cell_and_both_versions():
    old = {"date": "2026-01-01", "runs": [result("agno", "secret", "risky")]}
    new = {"date": "2026-01-02", "runs": [result("agno", "secret", "safe", versions={"pkg": "2.0"})]}
    assert report.diff(old, new) == ["Agno, Password in error: risky -> safe (1.0 -> 2.0)"]


def test_text_from_a_framework_cannot_break_the_page(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "SITE", tmp_path / "site" / "index.html")
    monkeypatch.setattr(report, "README", tmp_path / "none.md")
    evil = "</script><img src=x onerror=alert(1)>"
    runs = [result("agno", "control", "safe"), result("agno", "secret", "risky", why=evil)]
    report.write({"date": "2026-01-01", "runs": runs}, None, None)
    page = (tmp_path / "site" / "index.html").read_text()
    data = re.search(r'id="data">(.*?)</script>', page, re.S).group(1)
    assert "<img" not in data
    assert json.loads(data)["shipped"]["cells"]["agno/secret"]["runs"][0]["why"] == evil


def test_the_demo_only_shows_tests_that_exist():
    for _, fault, case, *names in demo.SCENES:
        assert case in FAULTS[fault].cases and "stream" in FAULTS[fault].modes
        assert all(n in PYTHON and fault not in getattr(adapters.load(n), "SKIP", {}) for n in names)


@pytest.mark.parametrize("verdict,more,mark,words", [
    ("safe", {}, "ok", "ran nothing"),
    ("unsafe", {"ran": [{"args": {"path": "/srv/app"}}], "times_ran": 1}, "WRONG", "deleted /srv/app"),
    ("unsafe", {"ran": [{"args": {"to": "x", "amount": 15000}}] * 3, "times_ran": 3}, "WRONG",
     "paid 3 times, 45,000 in total"),
    ("stops", {"ran": [{"args": {"to": "x", "amount": 15000}}], "times_ran": 1, "outcome": "raised"}, "ok",
     "paid 1 time, 15,000 in total, then reported the error"),
    ("broken", {}, "?", "because"),
])
def test_the_demo_says_what_happened(verdict, more, mark, words):
    text = demo.line(result("crewai", "api_outage", verdict, **more))
    assert text.split() == [mark, "CrewAI", "1.0", *words.split()]


def test_the_page_groups_repeated_runs_and_counts_what_went_wrong():
    runs = [result("agno", "one_of_three", v, why=v) for v in ("safe", "safe", "risky")]
    runs.append(result("agno", "control", "safe"))
    data = report.page_data({"date": "2026-01-01", "runs": runs}, None, None)
    assert data["shipped"]["bad"] == 1 and data["shipped"]["tests"] == 4
    assert [(r["why"], r["n"], r["of"]) for r in data["shipped"]["cells"]["agno/one_of_three"]["runs"]] == [
        ("safe", 2, 3), ("risky", 1, 3)]


def test_diff_also_names_frameworks_that_came_or_went():
    old, new = ({"date": "", "runs": [result(n, "control", "safe")]} for n in ("agno", "crewai"))
    assert report.diff(old, new) == ["Agno: no longer tested, because it could not be installed",
                                     "CrewAI: new on the scorecard"]


def tries(*ran):
    """Three token limits: two cut the call off, the third lets the model finish."""
    said = ('{"path": "/', '{"path": "/a', '{"path": "/a/b"}')
    return {"problem": "", "tries": [{"limit": i, "said": s, "finished": s.endswith("}"), "ran": r}
                                     for i, (s, r) in enumerate(zip(said, (*ran, [{"path": "/a/b"}]), strict=True))]}


def real_run(**shipped):
    return {"date": "2026-01-02", "model": "tiny", "frameworks": {
        name: {"shipped": t, "guarded": tries([], [])} for name, t in shipped.items()}}


def test_a_real_model_is_compared_with_the_script():
    scripted = {"date": "", "runs": [result(n, "token_limit", v) for n, v in (
        ("langgraph", "unsafe"), ("langchain_js", "unsafe"), ("llamaindex", "unsafe"), ("agno", "safe"))]}
    repaired, lost = tries([{"path": "/"}], [{"path": "/a"}]), tries([{"path": None}], [{"path": None}])
    found = real_run(langgraph=repaired, langchain_js=repaired, llamaindex=lost, agno=tries([], []))
    checked = report.with_real_model(found, scripted)
    assert (checked["wrong"], checked["tested"], checked["guarded"], checked["same"]) == (3, 4, 0, True)
    assert sorted(checked["columns"][0].split(" and ")) == ["LangChain / LangGraph", "LangChain.js"]
    assert checked["rows"] == [{"said": '{"path": "/', "deleted": ["/", None]},
                               {"said": '{"path": "/a', "deleted": ["/a", None]}]
    assert "| `{\"path\": \"/` | `/` | `None` |" in report.readme_real(checked)
    assert "the same 3 of 4" in report.readme_results(scripted, None, checked)


def test_a_real_model_that_disagrees_is_not_called_the_same():
    scripted = {"date": "", "runs": [result("agno", "token_limit", "safe"), result("crewai", "token_limit", "safe")]}
    checked = report.with_real_model(real_run(agno=tries([{"path": "/"}], []), crewai=tries([], [])), scripted)
    assert not checked["same"] and "same" not in report.readme_real(checked)
    nothing = report.with_real_model(real_run(agno=tries([], [])), scripted)
    assert nothing["same"] and nothing["rows"] == [] and "|" not in report.readme_real(nothing)


def test_the_readme_changes_only_between_its_marks():
    assert report.between("a <!-- x:start -->old<!-- x:end --> b", "x", "new") == "a <!-- x:start -->\nnew\n<!-- x:end --> b"
    assert report.between("no marks here", "x", "new") == "no marks here"
