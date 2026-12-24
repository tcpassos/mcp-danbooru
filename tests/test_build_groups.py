"""The rules of scripts/build_groups.py that a rebuild depends on."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_groups  # noqa: E402

INDEX = """h4. Body
* [[Tag group:Hands]]
** [[on|Tag group:On (object)]]
* [[Eyebrows]]
h4. Characters
* [[List of weapons]] / [[tag group:Hands]] / [[tag group:Metatags]]
* [[List of Digimon]]
* [[List of Touhou characters]]
* [[Hatsune Miku]]
"""


def test_the_index_gives_each_group_once_with_its_area_and_the_lists_not_taken():
    assert build_groups.pages(INDEX) == ([
        ("hands", "tag group:hands", "body"),
        ("on (object)", "on", "body"),
        ("eyebrows", "eyebrows", "body"),
        ("metatags", "tag group:metatags", "characters"),
    ], ["list of weapons", "list of digimon"])


def test_a_tag_is_in_every_section_that_lists_it_under_the_name_the_index_knows():
    bodies = {
        "hands": ("body", "h4. Fingers\n* [[Wave]] / [[Palm (hand)|]]\nh4. More\n* [[wave]]\n* [[Newborn tag]]\n"),
        "posture": ("body", "* [[Wave]]\n* [[Miku]]\n"),
        "empty": ("body", "* [[Newborn tag]]\n"),
    }
    tags = {"waving": "general", "palm (hand)": "general", "miku": "character"}
    assert build_groups.build(bodies, tags, {"wave": "waving"}) == {"groups": [
        {"name": "hands", "area": "body",
         "under": [{"name": "fingers", "under": ["waving", "palm (hand)"]}, {"name": "more", "under": ["waving"]}]},
        {"name": "posture", "area": "body", "under": [{"name": "main", "under": ["waving"]}]},
    ], "explicit": []}


def test_a_group_of_titles_takes_series_and_a_group_of_dogs_does_not():
    page = ("more", "* [[Tekken]]\n")
    built = build_groups.build({"fighting games": page, "dogs": page}, {"tekken": "series"}, {})
    assert [group["name"] for group in built["groups"]] == ["fighting games"]


def test_sexual_tags_are_marked_and_plain_clothes_are_not():
    bodies = {"nudity": ("body", "* [[bare shoulders]] / [[topless]]"), "sex acts": ("sex", "* [[69]]")}
    tags = dict.fromkeys(["bare shoulders", "topless", "69"], "general")
    assert build_groups.build(bodies, tags, {})["explicit"] == ["69", "topless"]


def outline(page: str, unknown: str = "") -> list:
    """What groups.json holds for a page, when the index knows every tag but those."""
    return build_groups._resolve(build_groups.parse_group(page), lambda tag: None if tag in unknown.split(", ") else tag)


def test_titles_and_folded_lists_are_read_and_the_table_of_contents_is_not():
    page = ("[expand=Table of Contents]\n* [[nope]]\n[/expand]\nH4#gun. [b][[Gun]]s[/b]\n* !post #1: [[fn fal]]\n"
            "[expand=Lipstick colors]\n* [[pink lips]]\n[/expand]\n* [[glock]]\nh4. See also\n* [[nail polish]]\n")
    assert outline(page) == [
        {"name": "guns", "under": ["gun", "fn fal", {"name": "lipstick colors", "under": ["pink lips"]}, "glock"]},
        {"name": "see also", "under": ["nail polish"]}]


def test_a_tag_named_while_describing_another_is_not_listed():
    page = ("* [[lipstick]]: changes the color of [[lips]]\n* [[comic]] and [[4koma]], [[<o> <o>]]\n"
            "* See [[tag group:gestures]] for [[waving]]\n* These tags do not implicate [[gloves]]\n")
    assert outline(page) == [{"name": "main", "under": ["lipstick", "comic", "4koma", "<o> <o>"]}]


def test_titles_keep_their_levels_also_when_one_is_skipped():
    page = "h4. Arms\nh6. Hand position\n* [[v]]\nh6. Other\n* [[flexing]]\nh4. Legs\n* [[split]]\n"
    assert outline(page) == [
        {"name": "arms", "under": [{"name": "hand position", "under": ["v"]}, {"name": "other", "under": ["flexing"]}]},
        {"name": "legs", "under": ["split"]}]


def test_a_tag_keeps_those_listed_below_it():
    page = "h4. Basic\n* [[sitting]]\n** [[indian style]]\n*** [[lotus position]]\n** [[seiza]]\n* [[^_^]]\n*** [[:3]]\n"
    assert outline(page) == [{"name": "basic", "under": [
        {"tag": "sitting", "under": [{"tag": "indian style", "under": ["lotus position"]}, "seiza"]},
        {"tag": "^ ^", "under": [":3"]}]}]


def test_a_bullet_that_is_no_tag_is_a_title_for_those_below_it_unless_it_is_a_remark():
    page = ("h4. Faces\n* Mouth\n** [[fang]]\n* [[tag group:eyes tags | eye / pupils]]\n** [[wink]]\n* [[Eyebrows]]\n** [[raised eyebrow]]\n"
            "* These ones are only for when nothing else fits\n** [[blank stare]]\n* Nothing here\n")
    assert outline(page, "eyebrows") == [{"name": "faces", "under": [
        {"name": "mouth", "under": ["fang"]}, {"name": "eye / pupils", "under": ["wink"]},
        {"name": "eyebrows", "under": ["raised eyebrow"]}, "blank stare"]}]


def test_what_is_below_two_tags_goes_below_the_first_and_a_second_listing_joins_it():
    page = "* [[hand on own face]] / [[hands on own face]]\n** [[hand on own cheek]]\n* [[Hand on own face]]\n** [[facepalm]]\n"
    assert outline(page) == [{"name": "main", "under": [
        {"tag": "hand on own face", "under": ["hand on own cheek", "facepalm"]}, "hands on own face"]}]


def test_a_bar_in_a_face_is_part_of_the_tag():
    assert outline("* [[:|]] / [[\\||/]] / [[:>=|smile]]") == [{"name": "main", "under": [":|", "\\||/", ":>="]}]


def test_a_list_after_a_blank_line_that_starts_deep_is_not_part_of_the_last_bullet():
    page = "h4. Censorship\n* [[blur censor]]\n* [[star censor]]\n\n*** [[novelty censor]]\n* [[menu]]\n\n** [[bento]]\n"
    assert outline(page) == [{"name": "censorship", "under": [
        "blur censor", "star censor", "novelty censor", {"tag": "menu", "under": ["bento"]}]}]


def test_the_name_of_a_title_leaves_out_addresses_and_long_notes():
    page = ('* Finches ("true finches":http://en.wikipedia.org/wiki/Finch)\n** [[brambling]]\n'
            "* Japanese (untagged, see [[translation request]]; its dialects are here)\n** [[kansaiben]]\n")
    assert outline(page, "translation request") == [{"name": "main", "under": [
        {"name": "finches (true finches)", "under": ["brambling"]}, {"name": "japanese", "under": ["kansaiben"]}]}]
