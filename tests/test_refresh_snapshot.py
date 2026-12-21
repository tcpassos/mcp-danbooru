"""scripts/refresh_snapshot.py: paging, what the snapshot keeps, and the report.

Offline: the Danbooru API is replaced by httpx.MockTransport.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import httpx
import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "refresh_snapshot.py"
_spec = importlib.util.spec_from_file_location("refresh_snapshot", _PATH)
refresh = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = refresh  # dataclasses look their module up here
_spec.loader.exec_module(refresh)


def _client(handler) -> httpx.Client:
    return httpx.Client(base_url=refresh.API, transport=httpx.MockTransport(handler))


def test_fetch_all_pages_by_id_until_a_short_page(monkeypatch):
    monkeypatch.setattr(refresh, "PAGE", 2)
    first = f"b{refresh.ABOVE_ANY_ID}"
    pages = {first: [{"id": 9}, {"id": 7}], "b7": [{"id": 5}, {"id": 4}], "b4": [{"id": 1}]}
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        page = request.url.params.get("page")
        seen.append((page, request.url.params.get("limit"), request.url.params.get("only")))
        return httpx.Response(200, json=pages[page])

    with _client(handler) as client:
        records = refresh.fetch_all(client, "/tags.json", {"only": "id"}, delay=0)
    assert [r["id"] for r in records] == [9, 7, 5, 4, 1]
    assert seen == [(first, "2", "id"), ("b7", "2", "id"), ("b4", "2", "id")]


def test_a_request_asked_to_slow_down_is_retried():
    answers = iter([httpx.Response(429), httpx.Response(200, json=[{"id": 3}])])
    with _client(lambda request: next(answers)) as client:
        assert refresh.fetch_all(client, "/tags.json", {}, delay=0) == [{"id": 3}]


def test_fetch_sends_the_filters(monkeypatch):
    params = {}

    def handler(request: httpx.Request) -> httpx.Response:
        params[request.url.path] = dict(request.url.params)
        return httpx.Response(200, json=[])

    with _client(handler) as client:
        refresh.fetch(client, 10, dt.date(2025, 9, 30), set(), delay=0)
    assert params["/tags.json"]["search[post_count]"] == ">=10"
    assert params["/tags.json"]["search[created_at]"] == "..2025-09-30"
    assert "created_at" in params["/tag_aliases.json"]["only"]   # all of them, with the date
    assert params["/tags.json"]["search[category]"] == "0,3,4"
    assert params["/tags.json"]["search[is_deprecated]"] == "false"
    assert params["/tag_aliases.json"]["search[status]"] == "active"


@pytest.mark.parametrize("status", [403, 503])
def test_a_refusal_says_to_run_from_home(status):
    with _client(lambda request: httpx.Response(status, text="cf")) as client:
        with pytest.raises(refresh.RefreshError, match="home connection"):
            refresh.fetch_all(client, "/tags.json", {}, delay=0)


def test_build_grows_the_previous_snapshot_and_never_drops():
    previous = refresh.Snapshot(
        tags=[["china_dress", 0, 50954], ["solo", 0, 400]],
        aliases={"girl": "solo", "miku": "vocaloid", "gone": "rare_tag"})
    tags = [
        {"name": "solo", "category": 0, "post_count": 500},          # indexed: keeps its count
        {"name": "hatsune_miku", "category": 4, "post_count": 900},
        {"name": "vocaloid", "category": 3, "post_count": 900},
        {"name": "qipao", "category": 0, "post_count": 80982},       # existed by the cutoff
        {"name": "some_artist", "category": 1, "post_count": 5000},   # artist: left out
        {"name": "rare_tag", "category": 0, "post_count": 9},         # too few posts
    ]
    before, after = "2025-01-01T00:00:00.000-05:00", "2026-07-22T16:11:02.656-04:00"
    aliases = [
        {"antecedent_name": "miku", "consequent_name": "hatsune_miku", "created_at": before},
        {"antecedent_name": "solo", "consequent_name": "hatsune_miku", "created_at": before},
        {"antecedent_name": "old_name", "consequent_name": "rare_tag", "created_at": before},
        # merged later into a tag that existed: still leads there
        {"antecedent_name": "three-tone_hair", "consequent_name": "solo", "created_at": after},
        # renamed later, both names existed by the cutoff: both indexed, no alias
        {"antecedent_name": "china_dress", "consequent_name": "qipao", "created_at": after},
        # renamed later into a name born after the cutoff: indexed under the old name
        {"antecedent_name": "pokemon_swsh", "consequent_name": "pokemon_sword_and_shield",
         "created_at": after},
        {"antecedent_name": "swsh", "consequent_name": "pokemon_sword_and_shield",
         "created_at": before},
        # two old names became one new name: both indexed, the new name leads to neither
        {"antecedent_name": "tokyo_a", "consequent_name": "tokyo_new", "created_at": after},
        {"antecedent_name": "tokyo_b", "consequent_name": "tokyo_new", "created_at": after},
    ]
    renamed = [{"name": "pokemon_swsh", "category": 3}, {"name": "tokyo_a", "category": 0},
               {"name": "tokyo_b", "category": 0}]
    targets = [{"name": "pokemon_sword_and_shield", "category": 3, "post_count": 35664},
               {"name": "tokyo_new", "category": 0, "post_count": 700}]
    snap = refresh.build(tags, aliases, dt.date(2025, 9, 30), min_posts=10, previous=previous,
                         renamed_records=renamed, target_records=targets)
    assert snap.tags == [["qipao", 0, 80982], ["china_dress", 0, 50954],
                         ["pokemon_swsh", 3, 35664],
                         ["hatsune_miku", 4, 900], ["vocaloid", 3, 900],
                         ["tokyo_a", 0, 700], ["tokyo_b", 0, 700], ["solo", 0, 400]]
    assert snap.aliases == {
        "girl": "solo",                                  # kept from before
        "miku": "hatsune_miku",                          # Danbooru's wins over the old one
        "three-tone_hair": "solo",
        "pokemon_sword_and_shield": "pokemon_swsh",      # the new name leads to the old
        "swsh": "pokemon_swsh",                          # and so does an alias into it
    }


def test_report_counts_what_is_added():
    old = refresh.Snapshot(tags=[["a", 0, 300], ["c", 4, 150]], aliases={"x": "a"})
    new = refresh.Snapshot(tags=[["a", 0, 320], ["c", 3, 150], ["d", 4, 120], ["e", 4, 90]],
                           aliases={"x": "c", "y": "d"})
    text = refresh.report(old, new, dt.date(2026, 12, 21), dt.date(2025, 9, 30),
                          described={"e"}, without_cooccurrence=2)
    assert "up to 2025-09-30" in text
    assert "Tags: 2 -> 4, +2 (2 character); none removed" in text
    assert "Tags that changed category: 1" in text
    assert "Aliases: 1 -> 2 (+1, 1 now lead elsewhere)" in text
    assert "characters.jsonl does not describe: 1" in text
    assert "`d` (character, 120 posts)" in text
    assert "`c`: character -> series" in text


def test_the_bundled_snapshot_reads_back():
    snap = refresh.read_snapshot()
    assert len(snap.tags) > 30000 and snap.aliases


def test_write_produces_files_the_server_loads(tmp_path, monkeypatch):
    from mcp_danbooru import vocab

    root = tmp_path / "danbooru"
    root.mkdir()
    (root / "info.json").write_text('{"description": "d"}', encoding="utf-8")
    monkeypatch.setattr(refresh, "TAGS_JSON", root / "tags.json")
    monkeypatch.setattr(refresh, "INFO_JSON", root / "info.json")
    monkeypatch.setattr(refresh, "TAGS_CSV", tmp_path / "danbooru_tags.csv")
    snap = refresh.Snapshot(tags=[["hatsune_miku", 4, 900], ["solo", 0, 500]],
                            aliases={"miku": "hatsune_miku"})
    refresh.write(snap, 10, dt.date(2026, 12, 21), dt.date(2025, 9, 30))

    loaded = vocab.load(tmp_path, "danbooru")
    assert loaded.check("miku")["status"] == "alias"
    assert loaded.check("solo")["status"] == "ok"
    assert (tmp_path / "danbooru_tags.csv").read_text(encoding="utf-8").splitlines() == [
        "tag,category,count,alias", "hatsune_miku,4,900,miku", "solo,0,500,"]
    info = (root / "info.json").read_text(encoding="utf-8")
    assert '"until": "2025-09-30"' in info and '"min_posts": 10' in info
