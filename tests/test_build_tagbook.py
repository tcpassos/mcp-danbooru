"""The rules of page.py that a rebuild depends on."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

import pytest

from mcp_danbooru import vocab
from tagbook_tools import page as tagbook
from tagbook_tools import related as build_related
from tagbook_tools.cli import main
from tagbook_tools.errors import Wrong
from tagbook_tools.index import Snapshot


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


def test_a_parent_whose_kinds_disagree_stays_in_no_group(tree):
    # "fiery horns", "horn ornament" and "horned helmet" sit in three groups: "horns" is not a fire tag.
    assert "horns" in tree.loose and "demon horns" in tree.loose
    assert "stuffed toy" in tree.loose
    assert "ponytail" not in tree.loose


def test_character_count_is_not_the_home_of_a_tag_in_another_group(tree):
    # The wiki lists them there to say how to count, and lists them in a group of the body too.
    assert tree.home["breasts"] == "body parts"
    assert tree.home["penis"] == "body parts"
    assert tree.home["licking penis"] == tree.home["penis ribbon"] == "body parts"
    assert tree.home["1girl"] == tree.home["no humans"] == "character count"


def test_every_drawn_tag_is_shown(page):
    assert not {tag for name in page.pictures for tag in name.split(", ")} - set(page.ids)   # when a rule changed: `tagbook draw`
    assert set(page.ids) == set(page.tree.all) - page.out


def test_what_a_tag_goes_with_begins_by_what_is_drawn_with_it_most(page, safety, monkeypatch):
    matches = [("smirk", 100, 30.0), ("grin", 4000, 4.0), ("smug", 900, 9.0), ("pout", 60, 2.0)]
    names = list(page.ids)
    said = {page.groups[group]["group"]: [names[i] for i in tags] for group, *tags in page.goes("smile", matches, safety)}
    assert said == {"face tags": ["grin", "smug", "smirk", "pout"]} or said == {"Face tags": ["grin", "smug", "smirk", "pout"]}
    monkeypatch.setattr(tagbook, "MANY", 3)      # the least typical one is left out, however common
    assert [len(tags) for _, *tags in page.goes("smile", matches, safety)] == [3]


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


def test_a_place_rule_and_a_kind_choose_the_section_of_no_group(page, safety):
    section_of = {tag: section["name"] for section in page.groups[-1]["sections"]
                  for tag, _ in section["tags"]}
    assert section_of["black footwear"] == "Attire"
    assert section_of["holding hat"] == "Holding tags"
    assert section_of["holding breath"] == "Face tags"
    assert section_of["hatsune miku (cosplay)"] == "Artistic license"
    assert section_of["horns"] == section_of["demon horns"] == "Accessories"
    assert section_of["mole under eye"] == "Eyes tags"
    assert section_of["blue halo"] == section_of["halo"] == "Accessories"
    assert section_of["fox girl"] == "Legendary creatures"
    assert section_of["black nails"] == section_of["blue nails"] == "Makeup"
    assert section_of["sky"] == "Backgrounds"
    assert section_of["clitoral hood"] == "Body parts"
    assert section_of["bag"] == section_of["book"] == "Others"
    assert section_of["thigh gap"] == "Body parts"
    assert section_of["sports bra"] == section_of["black sports bra"] == "Attire"
    assert section_of["orgasm"] == section_of["after ejaculation"] == "Sex acts"
    assert section_of["emotionless sex"] == "Sex acts"
    assert section_of["simulated cooperative fellatio"] == "Simulated sex acts"
    assert section_of["long dildo"] == "Sex objects"
    assert section_of["dark anus"] == "Ass"
    assert section_of["presenting pussy"] == "Pussy"
    assert section_of["two-tone panties"] == section_of["toned"] == section_of["child"] == "Others"
    assert "Nudity" not in {section["name"] for section in page.groups[-1]["sections"]}
    assert safety.near["black footwear"] == "attire"


def test_a_hidden_group_is_not_listed_and_its_tags_stay_in_the_others(page):
    assert {"phrases", "metatags", "drawing software"} == page.rules.hidden
    groups = {group["group"] for group in page.groups}
    assert "Attire" in groups and not {"Phrases", "Metatags", "Drawing software"} & groups
    assert page.groups[page.home["pixel art"]]["group"] == "Image composition"


def test_what_only_hidden_groups_have_is_told(page, monkeypatch):
    assert "only in hidden groups" not in tagbook.report({}, page)
    monkeypatch.setattr(page.rules, "included", page.rules.included | {"ara ara"})
    assert "not shown (1): ara ara" in tagbook.report({}, page)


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
    ('groups = ["phrases"]', 'groups = ["phrase"]', "no groups ['phrase'], in [hidden]"),
    ("[words]", "[words", "rules.toml: ")])
def test_a_mistake_in_the_file_is_told_before_anything_is_read(monkeypatch, tmp_path, capsys, old, new, said):
    text = tagbook.RULES.read_text(encoding="utf-8")
    assert old in text
    (tmp_path / "rules.toml").write_text(text.replace(old, new), encoding="utf-8")
    monkeypatch.setattr(tagbook, "RULES", tmp_path / "rules.toml")
    monkeypatch.setattr(tagbook, "rules", tagbook.cache(tagbook.rules.__wrapped__))
    monkeypatch.setattr(tagbook, "build", lambda: pytest.fail("began the slow work first"))
    assert main(["build"]) == 1
    assert said in capsys.readouterr().err


def test_a_tag_whose_parent_is_out_is_not_shown_below_nothing(page):
    for group in page.groups:
        for section in group["sections"]:
            deep = 0
            for _, level in section["tags"]:
                assert level <= deep
                deep = level + 1


def test_a_tag_is_judged_by_its_former_names_too(tree, monkeypatch):
    monkeypatch.setattr(tree.index, "aliases", tree.index.aliases | {"child": "smile", "sex": "smile"})
    meanings = json.loads(tagbook.MEANINGS.read_text(encoding="utf-8"))
    close = tagbook.closest_groups(tree)
    assert "smile" not in tagbook.Rules(tree, meanings, close).included
    assert "smile" in tagbook.Safety(tree, meanings, close).lewd


def test_what_is_sexual_can_be_suggested_beside_what_is_not(safety):
    assert safety.fit("smile", "sex") and safety.fit("sex", "bed") and safety.fit("smile", "blush")


def test_nothing_is_suggested_beside_a_child_and_nothing_lewd_beside_the_young(safety):
    assert not safety.fit("child", "smile") and not safety.fit("smile", "child")
    assert not safety.fit("school uniform", "sex") and not safety.fit("sex", "school uniform")
    assert safety.fit("school uniform", "smile")


def test_every_general_tag_is_in_the_page_or_left_out_for_a_reason(page):
    out = tagbook.left_out(page)
    general = {tag for tag, (category, _) in page.tree.index.tags.items() if category == "general"}
    assert general <= out.keys() | page.ids.keys() and not out.keys() & page.ids.keys()
    assert out["laptop"] == "meets no rule"
    rules = tagbook.decided(page)
    assert rules["laptop"] is None and rules["smile"] == "about people" and general <= rules.keys()
    assert "'used too little'" in out[min((tag for tag in out if tag not in page.rules.decided), key=str)]


def test_a_rare_tag_has_its_closest_groups_kept(tree):
    votes = tagbook.closest_groups(tree)
    _, shipped = tagbook.shipped_vectors()
    rare = [tag for tag in tree.loose if tag not in shipped]
    assert rare and all(votes[tag] for tag in rare)


def test_a_rare_tag_without_its_groups_stops_the_build(tree, monkeypatch, tmp_path):
    (tmp_path / "closest.json").write_text("{}")
    monkeypatch.setattr(tagbook, "CLOSEST", tmp_path / "closest.json")
    with pytest.raises(Wrong, match="tagbook tags --only wiki --new-meanings"):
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
        raise Wrong("refused")
    monkeypatch.setattr(tagbook.wiki, "fetch_wiki", refused)
    with pytest.raises(Wrong):
        tagbook.read_wiki()
    assert [path.read_text() for path in sorted(tmp_path.iterdir())] == ["{}", "{}", "{}"]


def test_only_the_meanings_never_asked_for(monkeypatch, tmp_path):
    for name in ("SOURCES", "MEANINGS", "CLOSEST"):
        monkeypatch.setattr(tagbook, name, tmp_path / name)
    (tmp_path / "MEANINGS").write_text('{"known": "Kept.", "pageless": "", "gone": "Left."}')
    asked = []
    monkeypatch.setattr(tagbook, "fetch_sources", lambda index: {"kinds": {}, "pages": {}})
    monkeypatch.setattr(tagbook, "missing", lambda tags: ["known", "new tag", "pageless"])
    monkeypatch.setattr(tagbook.wiki, "fetch_wiki", lambda tags: asked.append(tags) or {"new_tag": "Read.", "known": "Edited."})
    monkeypatch.setattr(tagbook, "closest_of_rare", lambda tree, meanings: {})
    monkeypatch.setattr(tagbook, "follow_names", lambda: [])
    tagbook.read_wiki(new_only=True)
    assert asked == [["new_tag"]]
    assert json.loads((tmp_path / "MEANINGS").read_text()) == {"known": "Kept.", "new tag": "Read.", "pageless": ""}
    tagbook.read_wiki()
    assert asked[1] == ["known", "new_tag", "pageless"]
    assert json.loads((tmp_path / "MEANINGS").read_text())["known"] == "Edited."


def test_the_tree_does_not_depend_on_the_order_of_sets():
    code = ("import json, hashlib; from tagbook_tools import page as d;"
            "from mcp_danbooru import vocab;"
            "t = d.Tree(vocab.default(), json.loads(d.SOURCES.read_text(encoding='utf-8')));"
            "c = d.closest_groups(t);"
            "p = d.Page(t, d.Rules(t, {}, c), d.Safety(t, {}, c), {});"
            "print(hashlib.sha256(json.dumps([p.groups, p.home]).encode()).hexdigest())")
    runs = [subprocess.Popen([sys.executable, "-c", code], text=True, stdout=subprocess.PIPE,
                             env={**os.environ, "PYTHONHASHSEED": seed}) for seed in ("1", "2")]
    assert len({run.communicate()[0] for run in runs}) == 1
    assert not any(run.returncode for run in runs)


def test_a_dry_run_tells_what_a_rule_changed_and_writes_nothing(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(tagbook, "REPORT", tmp_path / "report.md")
    kept = {path: path.read_bytes() for path in tagbook.KEPT.iterdir()}
    monkeypatch.setattr(tagbook, "committed", lambda: json.loads(tagbook.TAGS.read_text(encoding="utf-8")))
    assert main(["build", "--dry-run"]) == 0
    said = capsys.readouterr().out
    assert said.count("): none") == 4   # as it is, the rules give what is kept

    changed = tmp_path / "rules.toml"
    changed.write_text(tagbook.RULES.read_text(encoding="utf-8").replace(
        '[[rule]]\nname = "about people" ', '[[rule]]\nname = "no smiles"\nexclude = { name = "smiles" }\n\n'
        '[[rule]]\nname = "about people" ').replace("\n[words]\n", '\n[words]\nsmiles = ["smile"]\n'), encoding="utf-8")
    monkeypatch.setattr(tagbook, "RULES", changed)
    tagbook.rules.cache_clear()
    try:
        assert main(["build", "--dry-run"]) == 0
    finally:
        tagbook.rules.cache_clear()
    gone = capsys.readouterr().out.split("gone tags")[1]
    assert re.search(r"no smiles \(\d+\): .*\bsad smile\b", gone)
    assert {path: path.read_bytes() for path in tagbook.KEPT.iterdir()} == kept
