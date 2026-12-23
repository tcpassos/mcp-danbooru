"""suggest_tags: the search by meaning, and what the tool answers.

Loads the shipped data and the fastembed model once.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from mcp_danbooru import server, tag_search
from mcp_danbooru.tag_search import lex_norm, lookup, search

_SPEC = importlib.util.spec_from_file_location(
    "eval_tag_vocab", Path(__file__).resolve().parents[1] / "scripts" / "eval_tag_vocab.py")
evaluation = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(evaluation)

# concept -> a tag that MUST appear in the top-k (high-confidence mappings).
_MUST_HIT = [
    ("viewed from behind", "from behind"),
    ("tight close-up on her face", "close-up"),
    ("a blank, emotionless expression", "expressionless"),
    ("two characters standing back to back", "back-to-back"),
    ("soft god rays streaming through the trees", "light rays"),
    ("hands on hips confidently", "hands on own hips"),
    ("pinning someone against the wall with a hand", "kabedon"),
]


@pytest.mark.parametrize("concept,expected", _MUST_HIT, ids=[c for c, _ in _MUST_HIT])
def test_concept_returns_expected_tag(concept, expected):
    got = {lex_norm(t) for t in search(concept, k=8)}
    assert lex_norm(expected) in got, f"{expected!r} not in {sorted(got)}"


#: What each list reached when the weights were chosen, less one or two.
@pytest.mark.parametrize("name,least", [("scenes", 13), ("faces and poses", 36), ("held out", 37)])
def test_the_search_stays_as_good_as_measured(name, least):
    ideas, k = next((ideas, k) for n, ideas, k in evaluation.LISTS if n == name)
    assert evaluation.hits(ideas, k) >= least


def test_empty_concept_returns_nothing():
    assert search("   ", k=5) == []


def test_returns_at_most_k():
    assert len(search("a girl smiling in the rain", k=4)) == 4


def test_a_kind_leaves_out_the_others():
    found = lookup("angry shouting", k=8, kind="expression")
    assert len(found) == 8 and {entry.get("kind", "expression") for entry in found} == {"expression"}
    assert "angry" in [entry["tag"] for entry in found]


def test_a_kind_keeps_a_tag_filed_under_none():
    assert "hands on own hips" in search("hands on her hips", k=3, kind="pose")


def test_an_idea_no_word_of_which_is_known_still_answers():
    assert len(search("zzxqj", k=3)) == 3


def test_a_tag_said_by_its_name_comes_first():
    index = tag_search._load_artifact()
    common = sorted(range(len(index.tags)), key=lambda i: -index.counts[i])[:300]
    faces = ["^ ^", "> <", "@ @", "+ +", ":3", ":<", "?", "..."]
    for name in [index.tags[i] for i in common] + faces:
        assert search(name, k=1) == [name]


def test_an_alias_said_alone_brings_its_tag_first():
    assert search("hands on hips", k=1) == ["hands on own hips"]


@pytest.mark.parametrize("concept", ["hands on her hips", "she has her hands on her hips.",
                                     "Hands on hips!"])
def test_a_sentence_around_a_tag_does_not_hide_it(concept):
    assert "hands on own hips" in search(concept, k=2)


def _small(aliases: dict[str, str]) -> tag_search._Index:
    meta = [{"tag": "hands_on_own_hips", "count": 900}, {"tag": "arms_akimbo_(style)", "count": 300}]
    return tag_search._build(meta, {}, np.zeros((2, 4), dtype=np.float32), aliases)


def test_an_alias_leads_to_its_tag():
    index = _small({"akimbo": "hands on own hips", "unknown": "not indexed"})
    assert tag_search._said(index, "standing akimbo, proud") == {0: 1}
    assert tag_search._by_words(index, "akimbo")[0] > 0


def test_an_alias_does_not_take_over_a_tags_own_name():
    index = _small({"hands on own hips": "arms akimbo (style)"})
    assert index.phrases["hands on own hips"] == 0


def test_the_tool_says_what_each_tag_means():
    lines = server.suggest_tags("annoyed, sulking with a pout", max_results=8, kind="Expression").splitlines()
    assert len(lines) == 8
    pout = next(line for line in lines if line.startswith("pout ("))
    assert "posts, expression): " in pout and "lips" in pout


def test_the_tool_refuses_an_unknown_kind():
    answer = server.suggest_tags("smile", kind="mood")
    assert answer.startswith("Error: unknown kind 'mood'") and "expression" in answer


def test_a_long_meaning_is_cut_at_a_word():
    short = server._meaning("word " * 100)
    assert len(short) <= server._MEANING_MAX + 3 and short.endswith("word...")
    assert server._meaning("Both hands on the hips, elbows out. More.") == "Both hands on the hips, elbows out."


def test_a_meaning_goes_past_an_abbreviation_and_an_empty_opening():
    assert server._meaning("Something (e.g. a ring) is held between the toes. More.").endswith("the toes.")
    assert server._meaning("Ambiguous tag. Use one of the more precise ones. More.").endswith("precise ones.")
