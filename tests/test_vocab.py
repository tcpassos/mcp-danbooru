"""Tag vocabulary: lookups, search, and the check_tags / search_tags tools.

Moved from the easel plugin together with the vocabulary data.
"""
from __future__ import annotations

import json
import re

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
    said = danbooru.check(alias)
    assert {"input": alias, "status": "alias", "use": target}.items() <= said.items()
    assert re.fullmatch(r"\d{4}-\d\d-\d\d", said["since"])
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
    ("from behi", "framing", "from behind"),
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


@pytest.fixture
def names():
    """A small index with the kinds of change that Danbooru makes."""
    step = vocab.Renamed
    tags = {"qipao": 81119, "hairclip": 541489, "very long braid": 16736, "colorful clouds": 2184, "born later": 60,
            "night sky": 43476, "no day": 70, "thong panties": 23700, "thong": 90000}
    created = {"qipao": "2013-02-28", "hairclip": "2013-02-28", "very long braid": "2026-05-23",
               "colorful clouds": "2026-05-03", "born later": "2026-01-01", "night sky": "2013-02-28",
               "thong panties": "2013-02-28", "thong": "2013-02-28"}
    old = {"created": "2013-02-28"}
    history = {
        "china dress": [step("qipao", "2026-07-22", **old, posts=50954)],
        "qipao": [step("china dress", "2013-02-16", "2026-07-22")],
        "cheongsam": [step("qipao", "2026-07-22", **old), step("china dress", "2015-01-01", "2026-07-22")],
        "hairpin": [step("hairclip", "2026-05-30", **old, posts=24276)],
        "long braid": [step("very long braid", "2026-05-23", **old, posts=8765)],
        "pink clouds": [step("colorful clouds", "2026-05-03", **old, posts=10)],
        "blue clouds": [step("colorful clouds", "2026-05-03", **old, posts=90)],
        "thong panties": [step("thong", "2020-01-01", "2026-05-01")],
        "four clips": [step("hairclip", "2026-06-01", created="2026-05-31")],
        "long ago": [step("hairclip", "2015-01-01", "2016-01-01")],
        "unlisted": [step("born later", "2026-02-01", created="2013-02-28"), step("elsewhere", "2015-01-01", "2026-02-01")],
    }
    return vocab.Vocabulary(
        name="x", tags={tag: ("general", posts) for tag, posts in tags.items()}, created=created, history=history,
        aliases={name: steps[0].tag for name, steps in history.items() if name not in tags and steps[0].until > "9"},
        retired={"night sky": "2025-12-30"})


@pytest.mark.parametrize("tag, today, then", [
    ("qipao", "ok", "china dress"),                 # the two names changed places
    ("china_dress", "qipao", "ok"),
    ("cheongsam", "qipao", "china dress"),          # an alias then as now, of another name
    ("hairclip", "ok", "ok"),                       # it took in another tag since
    ("hairpin", "hairclip", "ok"),
    ("very long braid", "ok", "long braid"),        # the new name was made for it
    ("thong panties", "ok", "thong"),               # an alias then, a tag of its own now
    ("night sky", "retired", "ok"),
    ("born later", "ok", "too_new"),
    ("colorful clouds", "ok", "too_new"),
    ("four clips", "hairclip", "hairclip"),         # only the name is newer than the day
    ("unlisted", "born later", "elsewhere"),        # an alias then of a tag the index never had
    ("no day", "ok", "ok"),
    ("long ago", "not_found", "not_found"),
    ("no such tag", "not_found", "not_found"),
])
def test_a_tag_is_checked_as_of_today_or_of_a_day(names, tag, today, then):
    for day, expected in ((None, today), ("2025-09-30", then)):
        found = names.check(tag, day)
        assert (found["use"] if found["status"] == "alias" else found["status"]) == expected, day


def test_what_was_several_tags_then_suggests_them_the_most_used_first(names):
    assert names.check("colorful clouds", "2025-09-30")["suggestions"] == ["blue clouds", "pink clouds"]


def test_a_former_name_answers_with_the_tag_of_today(names):
    assert names.check("china dress") == {"input": "china dress", "status": "alias", "use": "qipao", "since": "2026-07-22"}
    assert names.check("china dress", "2025-09-30")["posts"] == 81119
    assert names.former("qipao") == [("china dress", "2026-07-22")]   # cheongsam was not a tag of the index
    assert names.current("China_Dress") == "qipao" and names.current("nothing") == "nothing"


def test_check_tags_tool_takes_a_date_and_refuses_what_is_not_one():
    answer = json.loads(server.check_tags(["qipao"], as_of="2025-09-30"))
    assert answer["as_of"] == "2025-09-30" and answer["results"][0]["use"] == "china dress"
    assert "2025-09-30" in json.loads(server.check_tags(["qipao"], as_of="last year"))["error"]


def test_the_tools_take_former_names_and_answer_with_todays():
    assert server._cooc_index.query("china dress") == server._cooc_index.query("qipao") != []
    assert "china dress" not in " ".join(server._TRAIT_INDEX)
    now, before = (server.find_characters_by_trait(name).splitlines() for name in ("china dress", "qipao"))
    assert now[1:] == before[1:] != []


def test_a_word_that_names_a_series_and_a_character_is_the_series():
    assert "Characters in 'zelda' (4 total" not in server.list_series_characters("zelda")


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
    assert "symbols > geometric shapes > two-dimensional shapes > star (symbol)" in server.browse_tags(tag="pentagram").splitlines()
    below = server.browse_tags(tag="angry").splitlines()[-1]
    assert below.startswith("below it: ") and "scowl" in below


def test_browse_tags_asks_which_section_when_two_have_the_name():
    said = server.browse_tags("eyewear", "types")
    assert said.startswith("Error") and "glasses > types" in said
    assert not server.browse_tags("eyewear", "glasses > types").startswith("Error")


def test_browse_tags_takes_the_paths_it_prints():
    shapes = server.browse_tags("symbols", "geometric shapes > two-dimensional shapes")
    assert "  pentagram, " in shapes
    assert server.browse_tags("symbols", "symbols > geometric shapes > two-dimensional shapes") == shapes
    assert server.browse_tags("symbols", "two-dimensional shapes") == shapes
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
    assert set(first.splitlines()) & set(more.splitlines()) == {f"japan, {vocab.default().tags['japan'][1]} posts"}  # the country it goes on with
    assert server.browse_tags("hands", tag="waving").startswith("Error")
