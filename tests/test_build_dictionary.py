"""The rules of scripts/build_dictionary.py that a rebuild depends on."""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
pytest.importorskip("scipy")
pytest.importorskip("pyarrow")
import build_dictionary as dictionary  # noqa: E402
import build_related  # noqa: E402
from refresh_snapshot import Snapshot  # noqa: E402

from mcp_danbooru import vocab  # noqa: E402


@pytest.fixture(scope="module")
def tree():
    return dictionary.Tree(vocab.default(), json.loads(dictionary.SOURCES.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def safety(tree):
    meanings = json.loads(dictionary.MEANINGS.read_text(encoding="utf-8"))
    return dictionary.Safety(tree, meanings, dictionary.closest_groups(tree))


def group(*under):
    return dictionary.Group("hands", "body", list(under))


def test_a_group_takes_the_kinds_of_its_tags_and_the_pages_that_point_to_it():
    hands = group({"name": "waves", "under": ["waving"]}, {"name": "fists", "under": ["fist"]})
    above = {"waving arms": {"waving"}, "waving both arms": {"waving arms", "waving"}, "jumping": {"motion"}}
    hands.grow(above, {"goodbye": ["waving"], "glove": ["shoe"]}, {})
    assert hands.nodes["waving"].under == [hands.nodes["waving arms"]]
    assert hands.nodes["waving arms"].under == [hands.nodes["waving both arms"]]
    assert hands.section["goodbye"].name == "waves"
    assert [node.name for node in hands.rest] == ["glove"] and "jumping" not in hands.nodes


def test_a_tag_in_no_group_goes_where_its_kinds_are(tree):
    assert "ponytail" not in tree.loose
    assert tree.home["ponytail"] == "hair styles"
    # Tags the wiki files nowhere stay out of the groups: nothing is added by hand.
    assert "dogeza" not in tree.groups["posture"].listed


def test_every_drawn_tag_is_shown(tree, safety):
    pictures = json.loads(dictionary.PICTURES.read_text(encoding="utf-8"))
    page = dictionary.Page(tree, safety, pictures)
    assert not set(pictures) - set(page.ids)
    assert set(page.ids) == set(tree.all) - safety.out


@pytest.mark.parametrize("young, lewd", [
    ("serafuku", "panties"), ("school uniform", "cleavage"), ("gakuran", "bulge"), ("uwabaki", "pantyshot"),
    ("teacher and student", "sex"), ("school swimsuit", "spread legs"), ("child", "nude"), ("child", "sitting"),
    ("pacifier", "panties"), ("school uniform", "dick in a box"), ("school uniform", "pokephilia")])
def test_nothing_sexual_beside_a_child_or_a_school(safety, young, lewd):
    assert not safety.fit(young, lewd) and not safety.fit(lewd, young)


def test_tags_that_make_children_sexual_are_left_out(safety):
    assert {"loli", "shota", "kodomo doushi", "toddlercon", "lolibaba", "cunny (meme)"} <= safety.out
    assert not {"gothic lolita", "lollipop", "school uniform", "child"} & safety.out


def test_what_is_sexual_is_not_suggested_beside_what_is_not(safety):
    assert not safety.fit("smile", "sex") and safety.fit("sex", "bed") and safety.fit("smile", "blush")


def test_a_rare_tag_has_its_closest_groups_kept(tree):
    votes = dictionary.closest_groups(tree)
    _, shipped = dictionary.shipped_vectors()
    rare = [tag for tag in tree.loose if tag not in shipped]
    assert rare and all(votes[tag] for tag in rare)


def test_a_rare_tag_without_its_groups_stops_the_build(tree, monkeypatch, tmp_path):
    (tmp_path / "closest.json").write_text("{}")
    monkeypatch.setattr(dictionary, "CLOSEST", tmp_path / "closest.json")
    with pytest.raises(dictionary.refresh.RefreshError, match="--refresh"):
        dictionary.closest_groups(tree)


def test_the_kept_posts_depend_on_the_aliases():
    day, tags = dt.date(2025, 9, 30), [["smile", 0, 5]]
    plain, renamed = Snapshot(tags, {}), Snapshot(tags, {"grin": "smile"})
    assert build_related.posts_file(day, plain) != build_related.posts_file(day, renamed)


def test_a_refresh_that_fails_changes_no_file(monkeypatch, tmp_path):
    for name in ("SOURCES", "MEANINGS", "CLOSEST"):
        (tmp_path / name).write_text("{}")
        monkeypatch.setattr(dictionary, name, tmp_path / name)
    monkeypatch.setattr(dictionary, "fetch_sources", lambda index: {"kinds": {}, "pages": {}})

    def refused(tags):
        raise dictionary.refresh.RefreshError("refused")
    monkeypatch.setattr(dictionary.wiki, "fetch_wiki", refused)
    with pytest.raises(dictionary.refresh.RefreshError):
        dictionary.build(refreshing=True)
    assert [path.read_text() for path in sorted(tmp_path.iterdir())] == ["{}", "{}", "{}"]


def test_the_tree_does_not_depend_on_the_order_of_sets():
    code = ("import sys, json, hashlib; sys.path.insert(0, sys.argv[1]); import build_dictionary as d;"
            "from mcp_danbooru import vocab;"
            "t = d.Tree(vocab.default(), json.loads(d.SOURCES.read_text(encoding='utf-8')));"
            "p = d.Page(t, d.Safety(t, {}, d.closest_groups(t)), {});"
            "print(hashlib.sha256(json.dumps([p.groups, p.home]).encode()).hexdigest())")
    runs = [subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS)], text=True, stdout=subprocess.PIPE,
                             env={**os.environ, "PYTHONHASHSEED": seed}) for seed in ("1", "2")]
    assert len({run.communicate()[0] for run in runs}) == 1
    assert not any(run.returncode for run in runs)
