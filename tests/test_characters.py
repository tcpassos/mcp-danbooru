"""The page of the characters: its data and its texts."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from tagbook_tools import characters
from tagbook_tools.cli import main

PAGE = Path(__file__).resolve().parents[1] / "characters"


@pytest.fixture(scope="module")
def table():
    return characters.table()


def test_a_version_points_at_a_main_character_that_is_not_a_version(table):
    rows = table["rows"]
    names = {row[0]: row for row in rows}
    assert len(names) == len(rows) > 20000
    assert all(row[6] == -1 or rows[row[6]][6] == -1 for row in rows)
    assert rows[names["yuki miku"][6]][0] == "hatsune miku"
    assert [row[1] for row in rows] == sorted((row[1] for row in rows), reverse=True)


def test_two_that_are_versions_of_each_other_do_not_go_round():
    one, two = ({"id": i, "post_count": i, "relationships": {"parents": [3 - i]}} for i in (1, 2))
    assert characters.first_of(one, {1: one, 2: two})["id"] in (1, 2)


def test_a_prompt_keeps_its_characteristics_and_clothes():
    one = {"name": "a_(b)", "gender": "1girl", "copyright": ["c"], "characteristics": ["red_hair", "large_breasts"],
           "clothing": ["bikini", "pants", "panties", "coat"]}
    first = characters.prompt(one).split("\n")[0]
    assert "safe" in first and "a (b)" in first and "pants" in first and "coat" in first
    assert "breast" in first and "bikini" in first and "panties" in first


def test_every_text_the_page_asks_for_is_in_both_languages_and_no_other():
    english, theirs = (json.loads((PAGE / "locales" / f"{name}.json").read_text(encoding="utf-8")) for name in ("en", "pt-BR"))
    code, page = ((PAGE / name).read_text(encoding="utf-8") for name in ("app.js", "index.html"))
    asked = set(re.findall(r'data-(?:text|label|hint)="([^"]+)"', page)) | set(re.findall(r"'((?:page|search|filter|sheet|sort|card|use)\.\w+)'", code))
    asked |= {f"{key}.{form}" for key in re.findall(r"\bcount\('(\w+)'", code) for form in ("one", "other")}
    assert asked == set(english) == set(theirs)
    assert all(set(re.findall(r"{\w+}", english[key])) == set(re.findall(r"{\w+}", theirs[key])) for key in english)


def test_a_lost_connection_is_tried_again_and_a_refusal_is_not(monkeypatch):
    from urllib.error import HTTPError, URLError

    monkeypatch.setattr(characters.time, "sleep", lambda seconds: None)
    answers = [URLError("lost"), ["the mask"]]

    def once(comfy, picture, boxes):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(characters, "_masks", once)
    assert characters.mask(None, b"") == "the mask"
    for failures, left in (([URLError("lost")] * 3, 0), ([HTTPError("", 500, "", {}, None)] * 3, 2)):
        answers[:] = failures
        with pytest.raises(URLError):
            characters.mask(None, b"")
        assert len(answers) == left


def test_a_cutting_that_stops_in_the_middle_loses_no_view(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from PIL import Image

    picture = io.BytesIO()
    Image.new("RGB", (40, 60), "teal").save(picture, "jpeg")
    for name, folder in (("FOLDER", tmp_path), ("PICTURES", tmp_path / "pictures.json"), ("ORIGINALS", tmp_path)):
        monkeypatch.setattr(characters, name, folder)
    entry = {"file": characters.file_name("miku"), "face": 1, "back": .5}
    characters.note({"miku": entry})
    for view in ("front", "face", "back"):
        characters.original_of("miku", view).write_bytes(picture.getvalue())
    masks = [Image.new("L", (40, 60), 255)]   # and then the connection is lost
    monkeypatch.setattr(characters, "open_mask", lambda comfy, original: masks.pop())
    with pytest.raises(IndexError):
        characters.cut_again(SimpleNamespace(url="", names=[]))
    assert characters.drawn()["miku"]["face"] == 1 and characters.drawn()["miku"]["back"] == .5


def test_the_pictures_go_in_folders_and_one_drawn_again_goes_over_its_own(tmp_path, monkeypatch):
    from PIL import Image

    picture, whole = io.BytesIO(), Image.new("L", (40, 60), 255)
    Image.new("RGB", (40, 60), "teal").save(picture, "jpeg")
    monkeypatch.setattr(characters, "FOLDER", tmp_path)
    monkeypatch.setattr(characters, "PICTURES", tmp_path / "pictures.json")
    made = {}
    for name in ("miku", "reimu", "miku"):
        characters.keep(None, name, picture.getvalue(), made, mask=whole)
        characters.keep_view(None, name, "face", picture.getvalue(), made, mask=whole)
    files = [made[name]["file"] for name in ("miku", "reimu")]
    assert re.fullmatch("([0-9a-f]{2})/miku-\\1[0-9a-f]{4}", files[0])
    assert {file.relative_to(tmp_path).as_posix() for file in tmp_path.rglob("*.avif")} == {
        f"{folder}/{file}.avif" for folder in ("small", "large", "face") for file in files}


def test_ground_between_the_hair_opens_and_white_clothes_do_not():
    from PIL import Image, ImageDraw

    drawn, whole = Image.new("RGB", (400, 600), "white"), Image.new("L", (400, 600), 0)
    for picture, color in ((drawn, "teal"), (whole, 255)):
        ImageDraw.Draw(picture).rectangle((100, 50, 300, 550), fill=color)
    for box in ((150, 100, 180, 200), (150, 300, 250, 400)):   # a gap, and a white apron
        ImageDraw.Draw(drawn).rectangle(box, fill="white")
    looked = []

    def look(boxes):
        looked.extend(boxes)
        x, y, side = boxes[0]   # the first one has the gap
        apart = np.asarray(drawn.crop((x, y, x + side, y + side)).convert("L")) > 250
        return [Image.fromarray(np.where(apart, 0, 255).astype("uint8")), *(Image.new("L", (side, side), 255) for _ in boxes[1:])]

    made = np.asarray(characters.opened(drawn, whole, look))
    assert made[150, 165] == 0 and made[350, 200] == 255 and made[150, 120] == 255 and made[10, 10] == 0
    looked.clear()
    ImageDraw.Draw(drawn).rectangle((150, 100, 250, 400), fill="teal")
    for step in range(12):   # a light on cloth, which ends in a shade
        ImageDraw.Draw(drawn).rectangle((150 + 2 * step, 100 + 2 * step, 250 - 2 * step, 400 - 2 * step), fill=(200 + 5 * step,) * 3)
    assert np.array_equal(characters.opened(drawn, whole, look), whole) and not looked
    ImageDraw.Draw(drawn).rectangle((150, 100, 250, 400), fill="teal")
    assert np.array_equal(characters.opened(drawn, whole, look), whole) and not looked   # nothing to look at


def test_a_cut_keeps_what_the_mask_has_and_the_shadow_as_a_veil():
    from PIL import Image, ImageDraw

    drawn, mask = Image.new("RGB", (400, 600), "#f6f4f0"), Image.new("L", (400, 600))
    pen, there = ImageDraw.Draw(drawn), ImageDraw.Draw(mask)
    pen.ellipse((60, 545, 340, 590), "#b8c0d0")                                      # the shadow
    for box, color in (((120, 60, 280, 330), "white"), ((120, 330, 170, 570), "white"), ((230, 330, 280, 570), "#203050")):
        pen.rectangle(box, color)
        there.rectangle(box, 255)
    there.point((20, 20), 255)                                                       # a speck
    picture, head = characters.cut(drawn, mask)
    left = (400 - picture.width) // 2
    at = lambda x, y: picture.getpixel((x - left, y - 60))
    assert at(200, 200) == at(145, 560) == (255, 255, 255, 255)                      # white clothes, down to the socks
    assert at(200, 450)[3] == 0 and 0 < at(90, 568)[3] < 120
    assert .4 < head < .6
    bare, _ = characters.cut(drawn, mask, shadow=False)
    assert bare.width < picture.width and bare.getpixel((0, 5))[3] == 255            # only the character
    assert characters.cut(drawn, mask, shadow=False, whole_size=True)[0].size == (400, 600)
    with pytest.raises(characters.Refused):
        characters.cut(drawn, Image.new("L", (400, 600)))


def test_the_filters_offer_every_look_and_piece_of_clothing_once(table):
    tags, offered = table["tags"], table["filters"]
    listed = [tags[tag] for some in offered.values() for tag in some]
    assert len(listed) == len(set(listed))
    there = {tags[tag] for row in table["rows"] for part in (4, 5) for tag in row[part]}
    assert set(listed) == {tag for tag in there if not characters.UNSAID.search(tag)}
    assert [tags[tag] for tag in offered["length"]] == sorted((tags[tag] for tag in offered["length"]), key=characters._length)
    assert table["posts"] == sorted(set(table["posts"])) and len(table["posts"]) > 1


def test_a_new_tag_gets_into_its_filter_and_a_renamed_group_is_told():
    from tagbook_tools.errors import Wrong

    tags = ["teal hair", "teal eyes", "new cut", "third horn", "cloak", "long hair"]
    rows = [["a", 1, 0, [], [0, 1, 2, 3, 5], [4], -1]]
    groups = {"teal hair": "Hair color", "teal eyes": "Eyes tags", "new cut": "Hair styles", "long hair": "Hair styles"}
    assert characters.filters(rows, tags, groups) == {"length": [5], "hair": [0], "eyes": [1], "style": [2], "feature": [3], "clothes": [4]}
    with pytest.raises(Wrong, match="Hair color"):
        characters.filters(rows, tags, {**groups, "teal hair": "Colors of hair"})


def test_the_steps_of_popularity_follow_the_posts():
    few = [1000 // n for n in range(1, 1001)]                    # as it is: few with many posts, many with few
    assert characters.steps(few) == [1, 2, 10, 50]               # from 1, 4, 19 and 90
    assert characters.steps([10 * n for n in few]) == [10, 20, 100, 500]


def test_the_gender_is_only_said_where_the_data_knows_it(table):
    who = {row[0]: row[2] for row in table["rows"]}
    assert [who[name] for name in ("hatsune miku", "link", "pikachu", "00 gundam", "kirby")] == [0, 1, 2, 2, 2]
    robot = {"name": "r", "gender": "1girl", "copyright": [], "characteristics": [], "clothing": []}
    assert "1girl" not in characters.prompt(robot)


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """A ComfyUI that only writes down who it was asked for; `refuses` are the ones it cannot draw."""
    known = [{"id": i, "name": name, "post_count": 9 - i, "relationships": {"parents": parents}}
             for i, (name, parents) in enumerate([("miku", []), ("yuki_miku", [0]), ("reimu", []), ("marisa", []), ("link", [])])]
    studio = SimpleNamespace(asked=[], refuses=set())

    def draw(comfy, prompt, *rest):
        studio.asked.append(prompt)
        if prompt in studio.refuses:
            raise characters.Refused("no")
        return b"picture"

    def keep(comfy, name, picture, made):
        made[name] = {}
        characters.write_whole(characters.PICTURES, json.dumps(made).encode())

    monkeypatch.setattr(characters, "FOLDER", tmp_path)
    monkeypatch.setattr(characters, "PICTURES", tmp_path / "pictures.json")
    monkeypatch.setattr(characters, "ORIGINALS", tmp_path / "originals")
    monkeypatch.setattr(characters, "records", lambda: known)
    monkeypatch.setattr(characters, "prompt", lambda one: one["name"])
    monkeypatch.setattr(characters, "ready", lambda comfy: {})
    monkeypatch.setattr(characters, "keep", keep)
    monkeypatch.setattr(characters.Comfy, "draw", draw)
    return studio


def test_the_top_is_drawn_once_without_the_versions_and_goes_on(studio, capsys):
    assert main(["characters", "draw", "--top", "3", "--dry-run"]) == 0 and not studio.asked
    assert "3 to draw" in capsys.readouterr().out
    assert main(["characters", "draw", "--top", "2"]) == 0 and studio.asked == ["miku", "reimu"]
    assert main(["characters", "draw", "--top", "3"]) == 0 and studio.asked[2:] == ["marisa"]
    assert main(["characters", "draw", "Yuki_Miku", "miku"]) == 0 and studio.asked[3:] == ["yuki_miku", "miku"]


def test_one_that_fails_does_not_stop_the_others_but_three_in_a_row_do(studio, capsys):
    studio.refuses = {"reimu"}
    assert main(["characters", "draw", "--top", "3"]) == 1 and set(characters.drawn()) == {"miku", "marisa"}
    studio.refuses = {"miku", "yuki_miku", "reimu"}
    assert main(["characters", "draw", "miku", "yuki miku", "reimu", "link"]) == 1
    assert "three failed in a row" in capsys.readouterr().err and "link" not in studio.asked


@pytest.fixture
def viewer(studio, monkeypatch, tmp_path):
    """The studio, with miku and reimu drawn, that writes down the views asked for."""
    seen = []

    def draw_view(comfy, files, one, view, front, seed):
        seen.append((one["name"], view, seed))
        if (one["name"], view) in studio.refuses:
            raise characters.Refused("no")
        return b"view"

    def keep_view(comfy, name, view, picture, made):
        made[name][view] = 1
        characters.note(made)

    monkeypatch.setattr(characters, "FOLDER", tmp_path)
    monkeypatch.setattr(characters, "draw_view", draw_view)
    monkeypatch.setattr(characters, "keep_view", keep_view)
    assert main(["characters", "draw", "miku", "reimu"]) == 0
    characters.note({name: {"file": name} for name in characters.drawn()})
    return seen


def test_the_views_that_lack_are_drawn_and_a_named_one_again(viewer, studio, capsys):
    assert main(["characters", "views", "--dry-run"]) == 0 and not viewer and "4 to draw" in capsys.readouterr().out
    studio.refuses = {("reimu", "back")}
    assert main(["characters", "views"]) == 1
    assert [each[:2] for each in viewer] == [("miku", "face"), ("miku", "back"), ("reimu", "face"), ("reimu", "back")]
    studio.refuses = set()
    assert main(["characters", "views"]) == 0 and [each[:2] for each in viewer[4:]] == [("reimu", "back")]
    assert main(["characters", "views", "Miku", "--only", "back", "--seed", "1"]) == 0
    assert viewer[5:] == [("miku", "back", viewer[1][2] + 1)]


def test_a_view_that_is_wrong_can_leave_the_page(viewer, capsys):
    assert main(["characters", "views"]) == 0
    assert main(["characters", "views", "miku", "--only", "back", "--remove"]) == 0
    assert set(characters.drawn()["miku"]) == {"file", "face"} and "back" in characters.drawn()["reimu"]
    before = len(viewer)
    assert main(["characters", "views"]) == 0 and len(viewer) == before   # it does not come back by itself
    assert main(["characters", "views", "miku", "--only", "back"]) == 0 and "back" in characters.drawn()["miku"]
    assert main(["characters", "views", "--remove"]) == 1 and main(["characters", "views", "marisa"]) == 1
    assert "`tagbook characters draw` comes first" in capsys.readouterr().err


def test_a_view_is_asked_for_in_place_of_the_front():
    one = {"name": "a", "gender": "1girl", "copyright": [], "characteristics": ["red_hair"], "clothing": ["bikini"]}
    back = characters.prompt(one, "back")
    assert "from behind" in back and "looking at viewer" not in back and "bikini" in back and "safe" in back
    assert "full body" not in characters.prompt(one, "face")


def test_a_wrong_way_to_ask_is_told(studio, capsys):
    for wrong in ([], ["miku", "--top", "2"], ["--top", "0"], ["--top", "2", "--seed", "1"], ["--top", "2", "--remove"],
                  ["miku", "--seed", "1", "--remove"]):
        with pytest.raises(SystemExit):
            main(["characters", "draw", *wrong])
    assert main(["characters", "draw", "nobody"]) == 1 and "no character called nobody" in capsys.readouterr().err


def test_the_data_is_old_when_it_is_not_what_would_be_written(tmp_path, monkeypatch):
    monkeypatch.setattr(characters, "FOLDER", tmp_path)
    monkeypatch.setattr(characters, "PICTURES", tmp_path / "pictures.json")
    monkeypatch.setattr(characters, "LIST", tmp_path / "characters.json")
    monkeypatch.setattr(characters, "table", lambda: {"rows": [], "series": []})
    assert characters.stale() is None
    assert main(["characters", "data"]) == 0 and characters.stale() is False
    monkeypatch.setattr(characters, "table", lambda: {"rows": [1], "series": []})
    assert characters.stale() is True


def test_another_number_draws_another_front_and_the_views_of_the_one_before_leave(studio, monkeypatch, capsys):
    seeds = []

    def drawing(comfy, prompt, seed, *rest):
        seeds.append(seed)
        return b"picture %d" % len(seeds)

    def keep(comfy, name, picture, made):
        if picture in studio.refuses:
            raise characters.Refused("badly cut")
        made[name] = {"file": name}
        characters.note(made)

    monkeypatch.setattr(characters.Comfy, "draw", drawing)
    monkeypatch.setattr(characters, "keep", keep)
    assert main(["characters", "draw", "miku"]) == 0
    made = characters.drawn()
    made["miku"]["face"] = 1
    characters.note(made)
    face = characters.FOLDER / "face" / "miku.avif"
    characters.write_whole(face, b"face")
    studio.refuses = {b"picture 2"}   # cannot be cut: all of before stays
    assert main(["characters", "draw", "miku", "--seed", "1"]) == 1
    assert characters.original_of("miku").read_bytes() == b"picture 1" and face.is_file() and "face" in characters.drawn()["miku"]
    capsys.readouterr()
    assert main(["characters", "draw", "miku", "--seed", "2"]) == 0
    assert [seed - seeds[0] for seed in seeds] == [0, 1, 2]
    assert characters.original_of("miku").read_bytes() == b"picture 3" and not face.exists()
    assert characters.drawn() == {"miku": {"file": "miku"}} and 'characters views "miku"' in capsys.readouterr().out


def test_a_front_taken_off_only_comes_back_by_its_name(studio, monkeypatch, capsys):
    from tagbook_tools import batch, dates

    assert main(["characters", "draw", "miku", "reimu"]) == 0
    characters.note({name: {"file": name, "face": 1} for name in ("miku", "reimu")})
    files = {name: [characters.FOLDER / file for file in characters.files_of(entry)] for name, entry in characters.drawn().items()}
    for file in sum(files.values(), []):
        characters.write_whole(file, b"picture")
    asked = len(studio.asked)
    assert main(["characters", "draw", "miku", "--remove", "--dry-run"]) == 0 and "miku" in characters.drawn()
    assert main(["characters", "draw", "miku", "marisa", "--remove"]) == 1 and "no picture of marisa" in capsys.readouterr().err
    assert "miku" in characters.drawn() and not batch.came()
    assert main(["characters", "draw", "miku", "--remove"]) == 0 and len(studio.asked) == asked
    assert set(characters.drawn()) == {"reimu"} and set(dates.read()) == {"reimu"}
    assert not any(file.exists() for file in files["miku"]) and all(file.is_file() for file in files["reimu"])
    assert characters.original_of("miku").is_file()
    assert batch.lacking("miku", characters.drawn(), batch.came(), ["front", "face", "back"]) == []
    assert main(["characters", "draw", "--top", "2"]) == 0 and len(studio.asked) == asked
    assert main(["characters", "draw", "miku"]) == 0 and "miku" in characters.drawn() and not batch.came()["miku"]
