"""The rules of scripts/build_tagbook.py that a rebuild depends on."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
pytest.importorskip("scipy")
pytest.importorskip("pyarrow")
import build_tagbook as tagbook  # noqa: E402
import build_related  # noqa: E402
from refresh_snapshot import Snapshot  # noqa: E402

from mcp_danbooru import vocab  # noqa: E402


@pytest.fixture(scope="module")
def tree():
    return tagbook.Tree(vocab.default(), json.loads(tagbook.SOURCES.read_text(encoding="utf-8")))


@pytest.fixture(scope="module")
def close(tree):
    return tagbook.closest_groups(tree)


@pytest.fixture(scope="module")
def meanings():
    return json.loads(tagbook.MEANINGS.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def safety(tree, close, meanings):
    return tagbook.Safety(tree, meanings, close)


@pytest.fixture(scope="module")
def page(tree, close, safety, meanings):
    pictures = tagbook.drawn()
    return tagbook.Page(tree, tagbook.Rules(tree, meanings, close), safety, pictures)


def group(*under):
    return tagbook.Group("hands", "body", list(under))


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
    assert "pillow hug" not in tree.groups["posture"].listed


def test_every_drawn_tag_is_shown(page):
    assert not set(page.pictures) - set(page.ids)   # when a rule changed: `tagbook_pictures.py draw`
    assert set(page.ids) == set(page.tree.all) - page.out


@pytest.mark.parametrize("person, thing", [
    ("holding laptop", "laptop"), ("holding sword", "sword"), ("cat girl", "cat"), ("on scooter", "scooter"),
    ("climbing tree", "tree"), ("horns", "gun"), ("wet clothes", "food"), ("arm tattoo", "blue sky"), ("smile", "car"), ("cowboy shot", "airplane")])
def test_only_what_involves_people_enters(page, person, thing):
    assert person in page.ids and thing not in page.ids


def decide(monkeypatch, tree, close, *rules):
    read = {**tagbook.rules(), "rule": [{"name": str(i), **rule} for i, rule in enumerate(rules)]}
    with monkeypatch.context() as patch:
        patch.setattr(tagbook, "rules", lambda: read)
        return tagbook.Rules(tree, {}, close).included


def test_the_first_rule_a_tag_meets_decides(tree, close, monkeypatch):
    girls, everything = {"exclude": {"last_word": "persons"}}, {"include": {"posts_below": 10 ** 9}}
    assert decide(monkeypatch, tree, close, everything, girls) == set(tree.all)
    left = decide(monkeypatch, tree, close, girls, everything)
    assert "cat girl" not in left and "smile" in left
    assert decide(monkeypatch, tree, close, girls) == set()


def test_a_rule_and_its_list_can_be_added_in_the_file(tree, close, monkeypatch, tmp_path):
    text = tagbook.RULES.read_text(encoding="utf-8")
    text = text.replace("# Lists of words", '[[rule]]\nname = "weapons"\ninclude = { in = "weapons" }\n\n# Lists of words')
    (tmp_path / "rules.toml").write_text(text + '\n[groups.weapons]\nareas = []\ngroups = ["weapons"]\n', encoding="utf-8")
    monkeypatch.setattr(tagbook, "RULES", tmp_path / "rules.toml")
    monkeypatch.setattr(tagbook, "rules", tagbook.cache(tagbook.rules.__wrapped__))
    assert "sword" in tagbook.Rules(tree, {}, close).included


def test_a_rule_asks_for_everything_in_it(tree, close, monkeypatch):
    rule = {"include": {"first_word": "actions", "posts_below": 1000}}
    found = decide(monkeypatch, tree, close, rule)
    assert found and all(tag.split()[0].endswith("ing") and tree.posts[tag] < 1000 for tag in found)


@pytest.mark.parametrize("old, new, said", [
    ("sexual = true", 'sexual = "true"', "sexual cannot be 'true'"),
    ("posts_below = 50", 'posts_below = "50"', "posts_below cannot be"),
    ("grouped = false", "nose = true", "'nose', which does not exist"),
    ('last_word = "persons"', 'last_word = "person"', "last_word cannot be 'person'"),
    ('persons = ["boy", ', 'persons = ["(boy", ', "the words 'persons'"),
    ('places = ["against", "behind", "in", "on", "under"]', "places = []", "the words 'places'"),
    ('"armor", ', '"armour", ', "armour"), ('"verbs and gerunds", like', '"verbs", like', "no group 'verbs'"),
    ('name = "what the others miss"', 'name = "an action"', "two rules"), ("include = { in =", "includes = { in =", "a rule needs"),
    ("[words]", "[words", "rules.toml: ")])
def test_a_mistake_in_the_file_is_told_before_anything_is_read(monkeypatch, tmp_path, capsys, old, new, said):
    text = tagbook.RULES.read_text(encoding="utf-8")
    assert old in text
    (tmp_path / "rules.toml").write_text(text.replace(old, new), encoding="utf-8")
    monkeypatch.setattr(tagbook, "RULES", tmp_path / "rules.toml")
    monkeypatch.setattr(tagbook, "rules", tagbook.cache(tagbook.rules.__wrapped__))
    monkeypatch.setattr(tagbook.subprocess, "run", lambda *a, **k: pytest.fail("asked Danbooru first"))
    assert tagbook.main([str(tmp_path / "page"), "--refresh"]) == 1
    assert said in capsys.readouterr().err


def test_a_tag_whose_parent_is_out_is_not_shown_below_nothing(page):
    for group in page.groups:
        for section in group["sections"]:
            deep = 0
            for _, level in section["tags"]:
                assert level <= deep
                deep = level + 1


@pytest.mark.parametrize("young, lewd", [
    ("serafuku", "panties"), ("school uniform", "cleavage"), ("gakuran", "bulge"), ("uwabaki", "pantyshot"),
    ("teacher and student", "sex"), ("school swimsuit", "spread legs"), ("child", "nude"), ("child", "sitting"),
    ("pacifier", "panties"), ("school uniform", "dick in a box"), ("school uniform", "pokephilia")])
def test_nothing_sexual_beside_a_child_or_a_school(safety, young, lewd):
    assert not safety.fit(young, lewd) and not safety.fit(lewd, young)


def test_a_tag_is_judged_by_its_former_names_too(tree, monkeypatch):
    monkeypatch.setattr(tree.index, "aliases", tree.index.aliases | {"loli": "smile", "sex": "smile"})
    meanings = json.loads(tagbook.MEANINGS.read_text(encoding="utf-8"))
    close = tagbook.closest_groups(tree)
    assert "smile" not in tagbook.Rules(tree, meanings, close).included
    assert "smile" in tagbook.Safety(tree, meanings, close).lewd


def test_a_refresh_reads_the_new_index(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(tagbook.subprocess, "run", lambda *a, **k: seen.append(tagbook.vocab.default()))
    def read_wiki():
        assert tagbook.vocab.default() is not seen[0]
        raise tagbook.refresh.RefreshError("enough")
    monkeypatch.setattr(tagbook, "read_wiki", read_wiki)
    assert tagbook.main([str(tmp_path), "--refresh"]) == 1


def test_tags_that_make_children_sexual_are_left_out(page):
    out = {tag for tag, rule in page.rules.decided.items() if rule and ("children" in rule or "young" in rule)}
    assert {"loli", "shota", "kodomo doushi", "toddlercon", "lolibaba", "cunny (meme)", "mesugaki",
            "oyoufuku akachan"} <= out <= page.out
    assert not {"gothic lolita", "lollipop", "school uniform", "child"} & out


def test_what_is_sexual_is_not_suggested_beside_what_is_not(safety):
    assert not safety.fit("smile", "sex") and safety.fit("sex", "bed") and safety.fit("smile", "blush")


def test_a_rare_tag_has_its_closest_groups_kept(tree):
    votes = tagbook.closest_groups(tree)
    _, shipped = tagbook.shipped_vectors()
    rare = [tag for tag in tree.loose if tag not in shipped]
    assert rare and all(votes[tag] for tag in rare)


def test_a_rare_tag_without_its_groups_stops_the_build(tree, monkeypatch, tmp_path):
    (tmp_path / "closest.json").write_text("{}")
    monkeypatch.setattr(tagbook, "CLOSEST", tmp_path / "closest.json")
    with pytest.raises(tagbook.refresh.RefreshError, match="--refresh"):
        tagbook.closest_groups(tree)


def test_the_kept_posts_depend_on_the_aliases():
    tags = [["smile", 0, 5, "2013-02-28"]]
    plain, renamed = Snapshot(tags, {}), Snapshot(tags, {"grin": ["smile", "2014-01-01", "", 0]})
    assert build_related.posts_file(plain) != build_related.posts_file(renamed)


def test_a_refresh_that_fails_changes_no_file(monkeypatch, tmp_path):
    for name in ("SOURCES", "MEANINGS", "CLOSEST"):
        (tmp_path / name).write_text("{}")
        monkeypatch.setattr(tagbook, name, tmp_path / name)
    monkeypatch.setattr(tagbook, "fetch_sources", lambda index: {"kinds": {}, "pages": {}})

    def refused(tags):
        raise tagbook.refresh.RefreshError("refused")
    monkeypatch.setattr(tagbook.wiki, "fetch_wiki", refused)
    with pytest.raises(tagbook.refresh.RefreshError):
        tagbook.read_wiki()
    assert [path.read_text() for path in sorted(tmp_path.iterdir())] == ["{}", "{}", "{}"]


def test_the_tree_does_not_depend_on_the_order_of_sets():
    code = ("import sys, json, hashlib; sys.path.insert(0, sys.argv[1]); import build_tagbook as d;"
            "from mcp_danbooru import vocab;"
            "t = d.Tree(vocab.default(), json.loads(d.SOURCES.read_text(encoding='utf-8')));"
            "c = d.closest_groups(t);"
            "p = d.Page(t, d.Rules(t, {}, c), d.Safety(t, {}, c), {});"
            "print(hashlib.sha256(json.dumps([p.groups, p.home]).encode()).hexdigest())")
    runs = [subprocess.Popen([sys.executable, "-c", code, str(SCRIPTS)], text=True, stdout=subprocess.PIPE,
                             env={**os.environ, "PYTHONHASHSEED": seed}) for seed in ("1", "2")]
    assert len({run.communicate()[0] for run in runs}) == 1
    assert not any(run.returncode for run in runs)


def test_a_dry_run_tells_what_a_rule_changed_and_writes_nothing(monkeypatch, capsys, tmp_path):
    kept = {path: path.read_bytes() for path in tagbook.KEPT.iterdir()}
    monkeypatch.setattr(tagbook, "committed", lambda: json.loads(tagbook.TAGS.read_text(encoding="utf-8")))
    assert tagbook.main(["--dry-run"]) == 0
    said = capsys.readouterr().out
    assert said.count("): none") == 4   # as it is, the rules give what is kept

    changed = tmp_path / "rules.toml"
    changed.write_text(tagbook.RULES.read_text(encoding="utf-8").replace(
        '[[rule]]\nname = "about people" ', '[[rule]]\nname = "no smiles"\nexclude = { name = "smiles" }\n\n'
        '[[rule]]\nname = "about people" ').replace("\n[words]\n", '\n[words]\nsmiles = ["smile"]\n'), encoding="utf-8")
    monkeypatch.setattr(tagbook, "RULES", changed)
    tagbook.rules.cache_clear()
    try:
        assert tagbook.main(["--dry-run"]) == 0
    finally:
        tagbook.rules.cache_clear()
    gone = capsys.readouterr().out.split("gone tags")[1]
    assert re.search(r"no smiles \(\d+\): .*\bsad smile\b", gone)
    assert {path: path.read_bytes() for path in tagbook.KEPT.iterdir()} == kept
