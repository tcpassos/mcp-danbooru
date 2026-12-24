"""Tag vocabulary: lookups, search, and the check_tags / search_tags tools.

Moved from the easel plugin together with the vocabulary data.
"""
from __future__ import annotations

import json

import pytest

from mcp_danbooru import server, vocab


@pytest.fixture(scope="module")
def danbooru():
    return vocab.default()


@pytest.mark.parametrize("raw, expected", [
    ("Ikari_Shinji", "ikari shinji"),
    ("  hug  from_behind ", "hug from behind"),
    ("(princess carry:2)", "princess carry"),
    ("(chibi:1.5)", "chibi"),
    ("fern (sousou no frieren)", "fern (sousou no frieren)"),   # brackets in a name stay
])
def test_normalize(raw, expected):
    assert vocab.normalize(raw) == expected


def test_known_tags_report_category_and_popularity(danbooru):
    shinji = danbooru.check("Ikari_Shinji")
    assert shinji["status"] == "ok" and shinji["category"] == "character" and shinji["posts"] > 0
    carry = danbooru.check("(princess carry:2)")
    assert carry["status"] == "ok" and carry["kind"] == "pose"
    assert danbooru.check("neon genesis evangelion")["category"] == "series"


def test_alias_points_at_the_canonical_tag(danbooru):
    alias, target = next(iter(danbooru.aliases.items()))
    assert danbooru.check(alias) == {"input": alias, "status": "alias", "use": target}
    assert target in danbooru.tags


def test_misspelled_tag_gets_the_right_suggestion(danbooru):
    result = danbooru.check("shared umbrela")
    assert result["status"] == "not_found" and "shared umbrella" in result["suggestions"]


@pytest.mark.parametrize("tag", ["masterpiece", "best quality", "score_7", "safe", "@wlop",
                                 "year 2025", "absurdres"])
def test_quality_rating_and_artist_tags_are_not_judged(danbooru, tag):
    result = danbooru.check(tag)
    assert result["status"] == "not_checked" and "not in this index" in result["reason"]


def test_bare_word_that_is_also_a_character_points_at_the_qualified_name(danbooru):
    result = danbooru.check("fern")
    assert result["status"] == "ok" and result["category"] == "general"
    assert "fern (sousou no frieren)" in result["see_also"]


def test_search_matches_every_word_by_prefix(danbooru):
    assert danbooru.search("hug behind")[0]["tag"] == "hug from behind"
    assert danbooru.search("umbrella")[0]["tag"] == "umbrella"


@pytest.mark.parametrize("query, kind, expected", [
    ("sitting", "pose", "sitting"),
    ("from", "framing", "from behind"),
    ("fern", "character", "fern (sousou no frieren)"),
    ("frieren", "series", "sousou no frieren"),
])
def test_search_can_be_narrowed_by_kind(danbooru, query, kind, expected):
    hits = danbooru.search(query, kind=kind)
    assert hits[0]["tag"] == expected
    assert all(kind in (h["category"], h.get("kind")) for h in hits)


def test_search_falls_back_to_single_words(danbooru):
    tags = [h["tag"] for h in danbooru.search("reading book")]
    assert "book" in tags and "reading" in tags


def test_search_ignores_empty_and_one_letter_queries(danbooru):
    assert danbooru.search("") == [] and danbooru.search("a") == []


def test_missing_or_unsafe_vocabulary_name(tmp_path):
    with pytest.raises(vocab.VocabularyError, match="not found"):
        vocab.load(tmp_path, "nope")
    with pytest.raises(vocab.VocabularyError, match="not a vocabulary name"):
        vocab.load(tmp_path, "../danbooru")


def test_check_tags_tool_summarizes():
    report = json.loads(server.check_tags(["ikari shinji", "eva_01", "shared umbrela",
                                           "masterpiece"]))
    assert report["vocabulary"] == "danbooru"
    assert report["summary"] == {"ok": 2, "not_found": 1, "not_checked": 1}


def test_search_tags_tool_rejects_an_unknown_kind():
    report = json.loads(server.search_tags("hat", kind="weather"))
    assert report["status"] == "error" and "garment" in report["error"]
    assert json.loads(server.search_tags("hat", kind="garment"))["results"]


def test_expressions_are_a_kind():
    danbooru = vocab.default()
    assert "expression" in danbooru.filters()
    for tag in ("smile", "pout", "smug", ":3", "crying with eyes open"):
        assert danbooru.kinds[tag] == "expression"
    assert "smug" in [hit["tag"] for hit in danbooru.search("smug", kind="expression")]


def test_a_kind_reaches_a_tag_the_wiki_renamed():
    # The wiki moved on to "hugging another's arm"; the model learned "arm hug".
    assert vocab.default().kinds["arm hug"] == "pose"


def test_every_grouped_tag_is_in_the_index(danbooru):
    assert len(danbooru.groups) > 80
    assert all(tag in danbooru.tags for group in danbooru.groups
               for tag in vocab.tags_under(group["under"]))


def test_a_tag_keeps_all_its_groups(danbooru):
    groups = {place[0] for place in danbooru.groups_of("looking back")}
    assert {"eyes tags", "verbs and gerunds"} <= groups


def test_browse_tags_goes_from_groups_to_sections_to_tags():
    assert "  hands, " in server.browse_tags() and "  sex acts (explicit), " in server.browse_tags()
    sections = server.browse_tags("Hands").splitlines()
    assert any(line.startswith("hands on lower body (") for line in sections)
    tags = server.browse_tags("hands", "Hands on lower body").splitlines()
    assert tags[0].startswith("hand on own hip, ")
    assert server.browse_tags("tag group:hands") == server.browse_tags("Hands")
    assert "hands > hands on lower body" in server.browse_tags(tag="hand_on_own_hip")


def test_browse_tags_keeps_the_levels_of_the_wiki():
    sections = server.browse_tags("posture").splitlines()
    arms = next(i for i, line in enumerate(sections) if line.startswith("arms ("))
    assert sections[arms + 1].startswith("  basic arm position (")
    tags = server.browse_tags("face tags", "emotions").splitlines()
    angry = next(i for i, line in enumerate(tags) if line.startswith("angry, "))
    assert tags[angry + 1].startswith("  clenched teeth, ")
    assert "posture > basic positions > sitting > indian style" in server.browse_tags(tag="lotus position").splitlines()
    below = server.browse_tags(tag="angry").splitlines()[-1]
    assert below.startswith("below it: ") and "scowl" in below


def test_browse_tags_asks_which_section_when_two_have_the_name():
    said = server.browse_tags("eyewear", "types")
    assert said.startswith("Error") and "glasses > types" in said
    assert not server.browse_tags("eyewear", "glasses > types").startswith("Error")


def test_browse_tags_takes_the_paths_it_prints():
    sitting = server.browse_tags("posture", "basic positions > sitting")
    assert "  lotus position, " in sitting
    assert server.browse_tags("posture", "posture > basic positions > sitting") == sitting
    assert server.browse_tags("posture", "sitting") == sitting
    assert "body parts > torso > upper torso > nipples (explicit)" in server.browse_tags(tag="covered nipples")
    assert not server.browse_tags("body parts", "upper torso > nipples (explicit)").startswith("Error")


def test_a_page_that_starts_below_a_tag_or_section_names_it():
    more = server.browse_tags("role-playing games", "role-playing games", offset=80).splitlines()
    assert more[0] == "video game rpgs:" and more[1].startswith("  ")


def test_browse_tags_says_what_a_tag_means_however_rare():
    said = server.browse_tags(tag="lotus_position").splitlines()
    assert said[0].startswith("lotus position: ") and "opposing thighs" in said[0]
    assert said[1] == "lotus position is in:"
    said = server.browse_tags(tag="zettai ryouiki").splitlines()
    assert said[0].startswith("zettai ryouiki: ")


def test_browse_tags_says_what_it_does_not_know():
    assert "Use one of" in server.browse_tags("nope")
    assert "Use one of" in server.browse_tags("hands", "nope")
    assert server.browse_tags(section="nope").startswith("Error")
    assert "not a known tag" in server.browse_tags(tag="zzzz qqqq")


def test_browse_tags_marks_what_is_explicit_and_goes_on_with_a_long_section():
    assert "penis (explicit), " in server.browse_tags("body parts", "lower torso")
    assert "penis (explicit) is in:" in server.browse_tags(tag="penis").splitlines()
    first = server.browse_tags("real world locations", "countries")
    assert first.endswith("offset=80")
    more = server.browse_tags("real world locations", "countries", offset=80)
    assert set(first.splitlines()) & set(more.splitlines()) == {"japan, 665 posts"}  # the country it goes on with
    assert server.browse_tags("hands", tag="waving").startswith("Error")
