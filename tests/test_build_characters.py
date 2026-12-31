"""What the characters look like and wear, counted over the posts (cast.py), and the posts after the file (posts.py)."""
from __future__ import annotations

import datetime as dt
import json

import httpx
import numpy as np
import pyarrow as pa
import pytest

from mcp_danbooru import server
from tagbook_tools import cast, posts, taxonomy
from tagbook_tools.errors import Wrong
from tagbook_tools.index import Snapshot
from tagbook_tools.related import _split, matrix

NAMES = {"solo": 0, "1girl": 0, "1boy": 0, "blue_hair": 0, "hat": 0, "scarf": 0, "smile": 0, "touhou": 3, "vocaloid": 3,
         "miku": 4, "yuki_miku": 4, "robot": 4, "rare": 4}
KIND = {"blue_hair": "appearance", "hat": "garment", "scarf": "garment", "smile": "expression"}
UNTIL = dt.datetime(2026, 12, 20, tzinfo=dt.timezone.utc)


def described(*lines: str, aliases: dict | None = None, parents: dict | None = None, few: str = "rare") -> dict[str, dict]:
    snapshot = Snapshot([[name, category, 5 if name == few else 50, "2013-02-28"] for name, category in NAMES.items()], aliases or {})
    made = matrix([_split(pa.array(lines))], list(NAMES), snapshot.names())
    rows = cast.describe(made, snapshot, np.array([KIND.get(name, "") for name in NAMES]), parents or {})
    return {row["name"]: row for row in rows}


def test_looks_and_clothes_are_of_the_posts_where_the_character_is_alone():
    who = described(*["miku solo 1girl blue_hair smile vocaloid"] * 3, *["miku robot hat scarf touhou"] * 2)
    assert who["miku"] == {"name": "miku", "post_count": 50, "gender": "1girl", "characteristics": ["blue_hair"],
                           "clothing": [], "copyright": ["vocaloid"], "parents": []}
    assert "rare" not in who                       # with few posts, it has no line
    assert who["robot"]["copyright"] == ["touhou"] and not who["robot"]["gender"] + "".join(who["robot"]["clothing"])


def test_a_tag_needs_its_share_and_more_than_two_posts():
    who = described(*["miku solo hat scarf"] * 2, "miku solo hat", *["robot solo hat"] * 3, *["robot solo"] * 18)
    assert who["miku"]["clothing"] == ["hat"]       # the scarf is in two posts
    assert who["robot"]["clothing"] == []           # 3 of 21 is less than 15%


def test_a_version_names_its_character_as_it_is_called_today():
    who = described("miku solo", aliases={"hatsune": ["miku", "2020-01-01", "", 0]},
                    parents={"yuki_miku": ["hatsune", "rare"], "miku": ["gone"]})
    assert who["yuki_miku"]["parents"] == ["miku"] and who["miku"]["parents"] == []


def test_a_post_with_another_character_only_counts_when_there_are_few_others(monkeypatch):
    monkeypatch.setattr(cast, "ENOUGH", 4)
    lines = [*["miku solo 1girl hat"] * 4, *["miku yuki_miku solo 1girl scarf"] * 3, *["miku robot solo 1boy blue_hair"] * 9]
    who = described(*lines, parents={"yuki_miku": ["miku"]})
    assert (who["miku"]["gender"], who["miku"]["clothing"], who["miku"]["characteristics"]) == ("1girl", ["hat"], [])
    assert who["yuki_miku"]["clothing"] == ["scarf"]    # the character it is a version of is no other
    assert who["robot"]["characteristics"] == ["blue_hair"]


def test_a_gender_that_is_not_clear_is_not_said():
    who = described(*["miku solo 1girl 1boy"] * 4, *["robot solo 1boy"] * 2)
    assert who["miku"]["gender"] == who["robot"]["gender"] == ""


def test_a_series_comes_before_the_wider_one():
    lines = [*["miku touhou vocaloid"] * 3, "miku touhou"]
    assert described(*lines)["miku"]["copyright"] == ["touhou", "vocaloid"]
    assert described(*lines, parents={"vocaloid": ["touhou"]})["miku"]["copyright"] == ["vocaloid", "touhou"]


def test_a_kind_of_a_garment_is_one_and_what_is_done_with_it_is_not():
    found = {"dress": {"kind": "garment"}, "gun": {"kind": "background"}, "tail": {"kind": "appearance"},
             "bra": {"kind": "garment", "explicit": True}}
    taxonomy.inherit(found, {"white dress": {"dress"}, "short white dress": {"white dress"}, "rifle": {"gun"},
                             "dress lift": {"dress"}, "holding dress": {"dress"}, "tail dress": {"dress", "tail"}, "unworn dress": {"dress"}, "tail wagging": {"tail"}, "lace bra": {"bra"}})
    assert found["white dress"] == {"kind": "garment", "group": "implied", "slot": "dress"}
    assert found["short white dress"]["kind"] == "garment" and found["lace bra"]["explicit"] is True
    assert not {"rifle", "dress lift", "holding dress", "tail dress", "unworn dress", "tail wagging"} & set(found)


def a_post(number: int, day: int) -> dict:
    return {"id": number, "created_at": f"2026-12-{day:02}T10:00:00.000-05:00", "tag_string": f"tag{number}"}


@pytest.fixture
def site(tmp_path, monkeypatch):
    """Danbooru with posts 1 to 7, one a day from the 14th, two in each answer."""
    monkeypatch.setattr(posts, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(posts, "PAGE", 2)
    monkeypatch.setattr(posts, "CHUNK", 4)
    there = [a_post(number, 13 + number) for number in range(1, 8)]
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        after = int(request.url.params["page"].removeprefix("a"))
        asked.append(after)
        return httpx.Response(200, json=[one for one in there if one["id"] > after][:2][::-1])   # newest first

    with httpx.Client(base_url="https://x", transport=httpx.MockTransport(answer)) as client:
        yield client, there, asked


def test_new_posts_are_kept_and_the_next_run_goes_on(site):
    import pyarrow.parquet as pq

    client, there, asked = site
    assert posts.read_new(client, 1, UNTIL, delay=0) == 5 and asked == [1, 3, 5]   # the 7th is of the 20th
    assert [path.stem for path in posts.kept()] == ["5", "6"] and posts.last_of(posts.kept()[-1]) == 6
    assert [n for path in posts.kept() for n in pq.read_table(path)["id"].to_pylist()] == [2, 3, 4, 5, 6]
    assert posts.read_new(client, 6, UNTIL, delay=0) == 0 and len(posts.kept()) == 2
    there.append(a_post(8, 20))
    assert posts.read_new(client, 6, UNTIL + dt.timedelta(days=1), delay=0) == 2 and posts.kept()[-1].stem == "8"


def test_a_refusal_in_the_middle_keeps_what_was_read(tmp_path, monkeypatch):
    monkeypatch.setattr(posts, "cache_dir", lambda: tmp_path)
    monkeypatch.setattr(posts, "PAGE", 1)
    monkeypatch.setattr(posts, "CHUNK", 1)
    answers = iter([httpx.Response(200, json=[a_post(1, 14)]), httpx.Response(403)])
    with httpx.Client(base_url="https://x", transport=httpx.MockTransport(lambda request: next(answers))) as client:
        with pytest.raises(Wrong, match="home connection"):
            posts.read_new(client, 0, UNTIL, delay=0)
    assert [path.stem for path in posts.kept()] == ["1"]


def test_the_server_knows_the_little_used_characters():
    assert "franchise_tag: dorohedoro" in server.get_character_tags("Fujita (dorohedoro)")
    assert "note: " in server.get_character_tags("johnson (dorohedoro)")
    assert "yuki miku" in server.get_character_variants("hatsune miku", 100)
    assert "fujita (dorohedoro)" in server.list_series_characters("dorohedoro")


def test_the_file_is_by_posts_and_its_versions_are_in_it():
    with open(cast.CHARACTERS, encoding="utf-8") as lines:
        rows = [json.loads(line) for line in lines]
    names = {row["name"] for row in rows}
    assert len(names) == len(rows) > 60000 and all(set(row["parents"]) <= names for row in rows)
    assert [row["post_count"] for row in rows] == sorted((row["post_count"] for row in rows), reverse=True)
    assert min(row["post_count"] for row in rows) >= cast.MIN_POSTS
