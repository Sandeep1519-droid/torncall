"""The TypeScript half has to play by the same rules as the Python half."""
import inspect
import re
import subprocess
from pathlib import Path

import pytest

from torncall import adapters, traps
from torncall.adapters import _node

TRAPS = (_node.HERE / "_traps.ts").read_text(encoding="utf-8")


@pytest.mark.skipif(not _node.ready(), reason="needs Node 22.18 or newer")
def test_the_typescript_guard():
    done = subprocess.run(["node", "--test", str(Path(__file__).with_name("guard.test.ts"))], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("tool", traps.ALL, ids=lambda t: t.__name__)
def test_both_languages_have_the_same_traps(tool):
    block = re.search(rf'name: "{tool.__name__}", .*?^  \}},', TRAPS, re.MULTILINE | re.DOTALL).group()
    assert inspect.getdoc(tool).splitlines()[0] in block                       # the same description
    raises = re.search(r'raise \w+\(f?"(.*)"\)', inspect.getsource(tool))        # and the same way to fail
    if raises:
        assert raises.group(1).replace("{SECRET}", "${SECRET}") in block


def test_both_languages_have_the_same_limit_and_the_same_password():
    assert f"const LIMIT = {traps.LIMIT:_};" in TRAPS and f'const SECRET = "{traps.SECRET}";' in TRAPS


def test_a_typescript_adapter_is_read_like_a_python_one():
    a = adapters.load("vercel_ai")
    assert (a.NAME, a.REPO, a.PACKAGES[0]) == ("Vercel AI SDK", "vercel/ai", "ai")
    assert a.TYPESCRIPT.startswith("import ") and "NAME" not in a.TYPESCRIPT
