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


def test_fetch_reads_every_tag_and_alias_whatever_its_state():
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=[])

    with _client(handler) as client:
        refresh.fetch(client, ["emptied"], delay=0)
    aliases, versions, *tags = asked
    used, empty, before = [params for _, params in tags]
    assert (used["search[post_count]"], empty["search[post_count]"]) == (">=1", "0")
    assert empty["search[is_deprecated]"] == "true" and before["search[name_comma]"] == "emptied"
    assert {params["search[category]"] for _, params in tags} == {"0,3,4"}
    assert "search[is_deprecated]" not in used and "is_deprecated" in used["only"] and "created_at" in used["only"]
    assert aliases[0] == "/tag_aliases.json" and "search[status]" not in aliases[1]
    assert versions[1]["search[is_deprecated]"] == "true"


@pytest.mark.parametrize("status", [403, 503])
def test_a_refusal_says_to_run_from_home(status):
    with _client(lambda request: httpx.Response(status, text="cf")) as client:
        with pytest.raises(refresh.RefreshError, match="home connection"):
            refresh.fetch_all(client, "/tags.json", {}, delay=0)


def a_tag(name, posts=100, category=0, made="2013-02-28", retired=False):
    return {"name": name, "category": category, "post_count": posts, "created_at": f"{made}T10:00:00.000-05:00",
            "is_deprecated": retired}


def an_alias(name, tag, since, until=None):
    return {"antecedent_name": name, "consequent_name": tag, "status": "deleted" if until else "active",
            "created_at": f"{since}T10:00:00.000-05:00", "updated_at": f"{until or since}T10:00:00.000-05:00",
            "antecedent_tag": {"created_at": "2013-02-28T10:00:00.000-05:00"}}


BEFORE = refresh.Snapshot(
    tags=[["black_footwear", 0, 231413, "2019-08-27"], ["china_dress", 0, 50954, "2013-02-28"],
          ["solo", 0, 400, "2013-02-28"], ["emptied", 0, 30, "2014-01-01"], ["now_meta", 0, 20, "2014-01-01"]],
    aliases={"girl": ["solo", "2014-01-01", "2013-02-28", 0]})
READ = refresh.Read(
    tags=[a_tag("solo", 500), a_tag("qipao", 81119), a_tag("very_long_braid", 16736, made="2026-05-23"),
          a_tag("night_sky", 9, retired=True), a_tag("now_meta", 20, category=5),
          a_tag("black_footwear", 0, retired=True), a_tag("emptied", 0), a_tag("never_used", 0, retired=True)],
    aliases=[an_alias("china_dress", "qipao", "2026-07-22"), an_alias("qipao", "china_dress", "2013-02-16", "2026-07-22"),
             an_alias("long_braid", "very_long_braid", "2026-05-23"),
             an_alias("cheongsam", "china_dress", "2015-01-01"),   # through a name that was changed again
             an_alias("girl", "solo", "2014-01-01"), an_alias("an_artist", "another", "2014-01-01"),
             an_alias("solo", "qipao", "2020-01-01", "2020-01-01")],   # undone on the same day
    retired=[{"name": "black_footwear", "version": 2, "created_at": "2025-02-10T19:30:15.767-05:00"}])


def test_the_index_has_the_tags_of_today_and_what_they_were_called():
    new = refresh.build(READ, BEFORE)
    assert new.tags == [
        ["black_footwear", 0, 231413, "2013-02-28", "2025-02-10"],   # retired: the posts it had
        ["qipao", 0, 81119, "2013-02-28"], ["very_long_braid", 0, 16736, "2026-05-23"], ["solo", 0, 500, "2013-02-28"],
        ["emptied", 0, 30, "2013-02-28", ""], ["now_meta", 0, 20, "2014-01-01"],
        ["night_sky", 0, 9, "2013-02-28", ""]]
    assert new.aliases == {
        "cheongsam": ["qipao", "2015-01-01", "2013-02-28", 0], "china_dress": ["qipao", "2026-07-22", "2013-02-28", 50954],
        "girl": ["solo", "2014-01-01", "2013-02-28", 0], "long_braid": ["very_long_braid", "2026-05-23", "2013-02-28", 0]}
    assert new.past_aliases == [["qipao", "china_dress", "2013-02-16", "2026-07-22"]]


def test_a_second_run_changes_nothing():
    new = refresh.build(READ, BEFORE)
    assert refresh.build(READ, new) == new


def test_a_tag_counts_as_retired_from_the_last_time():
    versions = [{"name": "a", "version": v, "created_at": f"20{v:02}-01-01T00:00:00"} for v in (2, 5, 6, 9, 10)]
    assert refresh.retired_on(versions) == {"a": "2009-01-01"}


def test_report_tells_what_was_added_renamed_and_retired():
    new = refresh.build(READ, BEFORE)
    text = refresh.report(BEFORE, new, dt.date(2026, 12, 25), described=set())
    assert "Danbooru tags on 2026-12-25" in text
    assert "### Renamed (1)\n- `china_dress` is now `qipao`, since 2026-07-22" in text
    assert "- `black_footwear` (general, 231413 posts), on 2025-02-10" in text
    assert "### Added, the most used first (2)\n- `very_long_braid` (general, 16736 posts)" in text
    assert "`qipao` (" not in text   # it is the renamed one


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
    snap = refresh.Snapshot(tags=[["hatsune_miku", 4, 900, "2013-02-28"], ["solo", 0, 500, "2013-02-28"]],
                            aliases={"miku": ["hatsune_miku", "2014-01-01", "2013-02-28", 0]})
    refresh.write(snap, 10, dt.date(2026, 12, 21))
    assert refresh.read_snapshot(root / "tags.json") == snap

    loaded = vocab.load(tmp_path, "danbooru")
    assert loaded.check("miku")["status"] == "alias"
    assert loaded.check("solo")["status"] == "ok"
    assert (tmp_path / "danbooru_tags.csv").read_text(encoding="utf-8").splitlines() == [
        "tag,category,count,alias", "hatsune_miku,4,900,miku", "solo,0,500,"]
    info = (root / "info.json").read_text(encoding="utf-8")
    assert '"date": "2026-12-21"' in info and '"min_posts": 10' in info
