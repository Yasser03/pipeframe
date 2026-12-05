"""The agent skill in skills/pipeframe/ is well formed and its examples run as written."""

from __future__ import annotations

import re
import textwrap
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent / "skills" / "pipeframe"
DOCS = sorted(SKILL.rglob("*.md"))


def _blocks(text: str) -> list[str]:
    # Fenced Python blocks, also those indented inside list items.
    return [textwrap.dedent(block) for block in re.findall(r"```python\n(.*?)```", text, re.S)]


def test_skill_frontmatter():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    found = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert found, "SKILL.md starts with YAML frontmatter"
    fields = dict(line.split(": ", 1) for line in found.group(1).splitlines())
    assert fields["name"] == SKILL.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", fields["name"])
    assert 0 < len(fields["description"]) <= 1024
    assert len(text.splitlines()) < 500  # the body stays short; details live in references/
    for reference in re.findall(r"`(references/[\w.-]+)`", text):
        assert (SKILL / reference).is_file(), reference


@pytest.mark.parametrize("doc", DOCS, ids=lambda path: path.relative_to(SKILL).as_posix())
def test_skill_examples_run(doc, tmp_path, monkeypatch):
    # Each file's blocks run in order in one fresh namespace, as a reader would run them.
    pytest.importorskip("pyarrow")
    monkeypatch.chdir(tmp_path)
    blocks = _blocks(doc.read_text(encoding="utf-8"))
    assert blocks or doc.name != "SKILL.md"
    namespace: dict[str, object] = {"__name__": "skill_example"}
    number, block = 0, ""
    try:
        for number, block in enumerate(blocks, 1):
            code = compile(block, f"{doc.name}, python block {number}", "exec")
            exec(code, namespace)  # noqa: S102 - running the documented examples is the test
    except Exception as exc:
        pytest.fail(f"{doc.name}, python block {number} raised {exc!r}:\n{block}")
