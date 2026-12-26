"""The texts of the page: page/locales, one table a language."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PAGE = Path(__file__).resolve().parents[1] / "page"
TABLES = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in (PAGE / "locales").glob("*.json")}
PLURAL = re.compile(r"\.(zero|one|two|few|many|other)$")
USED = {"code": (PAGE / "app.js").read_text(encoding="utf-8"), "page": (PAGE / "index.html").read_text(encoding="utf-8")}


def slots(text: str) -> set[str]:
    return set(re.findall(r"{(\w+)}", text))


def test_the_page_knows_every_table():
    named = re.search(r'<meta name="languages" content="([^"]+)">', USED["page"]).group(1).split()
    assert sorted(named) == sorted(TABLES) and "en" in named


@pytest.mark.parametrize("language", sorted(TABLES))
def test_a_table_has_only_what_the_english_one_has_with_the_same_slots(language):
    english = TABLES["en"]
    for key, text in TABLES[language].items():
        same = english.get(key) or english.get(PLURAL.sub(".other", key))
        assert text and same and slots(text) == slots(same), key
    assert language != "pt-BR" or set(english) <= set(TABLES[language])


def test_every_text_the_page_asks_for_is_there_and_no_other():
    code, there = USED["code"], set(TABLES["en"])
    asked = set(re.findall(r'data-(?:text|label)="([^"]+)"', USED["page"]))
    for call in re.findall(r"\bT\(([^`{}()]*)", code):   # T('one.key', ...) and T(so ? 'one.key' : 'other.key', ...)
        asked |= set(re.findall(r"'([^']+)'", call))
    # The names put together from the people, the groups of ours and the plurals.
    asked |= {f"person.{who}{part}" for who in re.findall(r"{id: '([\w-]+)', tags", code)
              for part in ("", ".age", ".picture")}
    build = (PAGE.parent / "tools" / "src" / "tagbook_tools" / "page.py").read_text(encoding="utf-8")
    asked |= {f"group.{name}" for name in re.findall(r'(?:own=|"own": )"(\w+)"', build)}
    asked |= {f"{key}.{form}" for key in re.findall(r"\bcount\('([^']+)'", code) for form in ("one", "other")}
    assert len(asked) > 50 and asked == there


def test_no_text_is_left_in_the_code():
    said = re.findall(r"(?:textContent|ariaLabel|placeholder)\s*[:=]\s*['`]([^'`$]*[^\W\d_]{2}[^'`$]*)['`]|\bsay\(['`]([^'`]+)", USED["code"])
    assert not said
