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
         "sections": {"fingers": ["waving", "palm (hand)"], "more": ["waving"]}},
        {"name": "posture", "area": "body", "sections": {"main": ["waving"]}},
    ], "explicit": []}


def test_a_group_of_titles_takes_series_and_a_group_of_dogs_does_not():
    page = ("more", "* [[Tekken]]\n")
    built = build_groups.build({"fighting games": page, "dogs": page}, {"tekken": "series"}, {})
    assert [group["name"] for group in built["groups"]] == ["fighting games"]


def test_sexual_tags_are_marked_and_plain_clothes_are_not():
    bodies = {"nudity": ("body", "* [[bare shoulders]] / [[topless]]"), "sex acts": ("sex", "* [[69]]")}
    tags = dict.fromkeys(["bare shoulders", "topless", "69"], "general")
    assert build_groups.build(bodies, tags, {})["explicit"] == ["69", "topless"]


def test_titles_and_folded_lists_are_read_and_the_table_of_contents_is_not():
    page = ("[expand=Table of Contents]\n* [[nope]]\n[/expand]\nH4#gun. [b][[Gun]]s[/b]\n* !post #1: [[fn fal]]\n"
            "[expand=Lipstick colors]\n* [[pink lips]]\n[/expand]\nh4. See also\n* [[nail polish]]\n")
    assert build_groups.parse_group(page) == [
        ("gun", "guns"), ("fn fal", "guns"), ("pink lips", "lipstick colors"), ("nail polish", "see also")]


def test_a_tag_named_while_describing_another_is_not_listed():
    page = ("* [[lipstick]]: changes the color of [[lips]]\n* [[comic]] and [[4koma]], [[<o> <o>]]\n"
            "* See [[tag group:gestures]] for [[waving]]\n* These tags do not implicate [[gloves]]\n")
    assert [tag for tag, _ in build_groups.parse_group(page)] == ["lipstick", "comic", "4koma", "<o> <o>"]


def test_a_repeated_title_takes_the_one_above_it():
    page = "h4. Food\nh5. Other\n* [[cup]]\nh4. Tools\nh5. Other\n* [[axe]]\n"
    assert build_groups.parse_group(page) == [("cup", "food: other"), ("axe", "tools: other")]


def test_a_bar_in_a_face_is_part_of_the_tag():
    assert build_groups.parse_group("* [[:|]] / [[\\||/]] / [[:>=|smile]]") == [(":|", "main"), ("\\||/", "main"), (":>=", "main")]
