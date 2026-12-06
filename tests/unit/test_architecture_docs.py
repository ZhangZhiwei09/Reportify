"""Contract: every design question has a verdict, and every backlog pointer resolves (M35).

`docs/architecture/` shipped 38 Open Questions across nine documents. Left as a bare
list, they read as "nobody knows" long after most of them were answered by later
milestones. This test keeps the section honest in three ways:

* the section still exists (it is part of the fixed document shape, AGENTS §7);
* every numbered question carries a verdict — `**结论**`, `**Backlog**` or `**待 PoC**`;
* every `**Backlog**：Bn` pointer names an entry that exists in `mydocs/backlog.md`.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "architecture"
BACKLOG = ROOT / "mydocs" / "backlog.md"
CODEMAP = ROOT / "mydocs" / "codemap"

OPEN_QUESTIONS = re.compile(r"^## \d+\. Open Questions$", re.MULTILINE)
ITEM = re.compile(r"^\d+\.\s", re.MULTILINE)
VERDICTS = ("**结论**", "**Backlog**", "**待 PoC**")
BACKLOG_REF = re.compile(r"\*\*Backlog\*\*[：:]\s*(B\d+)")
BACKLOG_ROW = re.compile(r"^\|\s*(B\d+)\s*\|", re.MULTILINE)


def _design_docs() -> list[Path]:
    return sorted(path for path in DOCS.glob("*.md") if path.name != "README.md")


def _questions(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    match = OPEN_QUESTIONS.search(text)
    assert match is not None, f"{path.name} has no '## N. Open Questions' section"
    return [part for part in ITEM.split(text[match.end() :])[1:]]


def _backlog_ids(path: Path) -> list[str]:
    return BACKLOG_ROW.findall(path.read_text(encoding="utf-8"))


def test_every_design_doc_keeps_its_open_questions_section() -> None:
    docs = _design_docs()
    assert len(docs) == 9, f"expected 9 design docs, found {len(docs)}"
    for path in docs:
        assert _questions(path), f"{path.name}: Open Questions section is empty"


def test_every_question_carries_a_verdict() -> None:
    unanswered = [
        f"{path.name}: {' '.join(question.split())[:70]}"
        for path in _design_docs()
        for question in _questions(path)
        if not any(verdict in question for verdict in VERDICTS)
    ]
    assert not unanswered, "questions without a verdict:\n" + "\n".join(unanswered)


def test_backlog_pointers_resolve() -> None:
    defined = set(_backlog_ids(BACKLOG))
    referenced = {
        ref
        for path in _design_docs()
        for ref in BACKLOG_REF.findall(path.read_text(encoding="utf-8"))
    }
    missing = sorted(referenced - defined)
    assert not missing, f"architecture docs point at undefined backlog ids: {', '.join(missing)}"


def test_backlog_ids_are_unique() -> None:
    ids = _backlog_ids(BACKLOG)
    duplicates = sorted({item for item in ids if ids.count(item) > 1})
    assert not duplicates, f"duplicate backlog ids: {', '.join(duplicates)}"


def test_project_codemap_exists() -> None:
    maps = sorted(CODEMAP.glob("*项目总图.md"))
    assert maps, "mydocs/codemap/ has no project map"
    text = maps[-1].read_text(encoding="utf-8")
    for section in ("## 1. Orientation", "### Node: Validation", "### Node: Risk Areas"):
        assert section in text, f"{maps[-1].name} is missing {section}"
    assert "Validation Entry" in text
    assert "Next Drill-Down" in text
