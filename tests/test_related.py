"""The tags-used-together table: how it is counted, written and read."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

from mcp_danbooru.related_tags import CooccurrenceIndex, pack, unpack

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def test_pack_gives_back_the_same_numbers():
    ids, posts = np.array([430_000, 7, 70_000]), np.array([3_816_210, 300, 300])
    back = unpack(pack(ids, posts))
    assert back[0].tolist() == ids.tolist() and back[1].tolist() == posts.tolist()


@pytest.fixture
def build():
    pytest.importorskip("scipy")
    pytest.importorskip("pyarrow")
    import build_related
    return build_related


NAMES = ["solo", "smile", "crying", "qipao", "china_dress", "black_footwear"]


def posts_of(build, *posts: str, aliases: dict[str, str] | None = None):
    import pyarrow as pa
    return build.matrix([build._split(pa.array(posts, pa.large_string()))], NAMES, aliases or {})


def test_a_post_counts_a_tag_once_under_the_name_the_index_has(build):
    posts = posts_of(build, "solo grin smile", "unknown", "crying solo", aliases={"grin": "smile"})
    assert posts.toarray().tolist() == [[1, 1, 0, 0, 0, 0], [0] * 6, [1, 0, 1, 0, 0, 0]]


def test_each_tag_keeps_what_it_shares_most_posts_with(build):
    posts = posts_of(build, *["solo smile"] * 3, *["solo crying"] * 2, "smile crying")
    rows = {tag: (tags.tolist(), shared.tolist())
            for tag, tags, shared in build.related(posts, np.zeros(6), {0: 1}, least=1, work=4)}
    assert rows == {0: ([1], [3]), 1: ([0], [3]), 2: ([0], [2])}
    assert [tag for tag, *_ in build.related(posts, np.zeros(6), least=3)] == [0, 1]
    # a series keeps its place among more common general tags
    category = np.array([0, 0, 3, 0, 0, 0])
    rows = dict((tag, tags.tolist()) for tag, tags, _ in build.related(posts, category, {0: 1, 3: 1}, least=1))
    assert rows[0] == [1, 2]


def test_renamed_and_retired_tags_keep_related_tags(build, tmp_path):
    db = tmp_path / "related.sqlite"
    build.write(db, NAMES, [(5, np.array([0, 1]), np.array([9, 4]))], {})  # the table before

    posts = posts_of(build, *["qipao smile"] * 3)
    used = np.bincount(posts.indices, minlength=len(NAMES))
    chain = [{"antecedent_name": "china_dress", "consequent_name": "cheongsam"},
             {"antecedent_name": "cheongsam", "consequent_name": "qipao"},
             {"antecedent_name": "black_footwear", "consequent_name": "crying"}]  # no posts either
    same_as = build.renamed(NAMES, chain, used)
    assert same_as == {4: 3}
    before = build.kept(db, NAMES, used + np.array([0, 0, 0, 0, 0, 1]))  # a post is left over
    assert list(before) == [5]
    assert not build.kept(db, NAMES, used + 9)
    rows = [*build.related(posts, np.zeros(6)), *((tag, *row) for tag, row in before.items())]
    build.write(db, NAMES, rows, same_as)

    index = CooccurrenceIndex(related_db=db)
    assert index.related("china_dress") == index.related("qipao") == [("smile", 3)]
    assert index.related("smile") == [("qipao", 3)]
    assert index.related("black_footwear") == [("solo", 9), ("smile", 4)]
    assert index.related("no_such_tag") == []
    written = db.read_bytes()
    build.write(db, NAMES, rows, same_as)
    assert db.read_bytes() == written


def test_posts_come_from_the_file_then_from_the_api(build, tmp_path, monkeypatch):
    import datetime as dt

    import httpx
    import pyarrow as pa
    import pyarrow.parquet as pq

    def made(day, hour=23):
        return dt.datetime(2026, 12, day, hour, 59, tzinfo=dt.timezone.utc)

    path = tmp_path / "posts.parquet"
    pq.write_table(pa.table({"id": [1, 2, 3], "created_at": [made(1), made(2), made(3)],
                             "tag_string": ["solo", "smile", "crying"]}), path)
    count = lambda parts: sum(len(length) for length, *_ in parts)
    assert count(build.dump_posts(path, dt.date(2026, 12, 2))) == 2
    assert build.newest(path) == (3, made(3))

    monkeypatch.setattr(build, "POSTS_PER_PAGE", 2)
    online = [{"id": i, "created_at": made(day).isoformat(), "tag_string": "solo"}
              for i, day in ((4, 4), (5, 4), (6, 5), (7, 6), (8, 7))]
    asked = []

    def answer(request):
        after = int(request.url.params["page"][1:])
        asked.append(after)
        return httpx.Response(200, json=[p for p in online if p["id"] > after][:2][::-1])

    with httpx.Client(base_url="https://x", transport=httpx.MockTransport(answer)) as client:
        read = lambda day: count(build.api_posts(client, 3, dt.date(2026, 12, day), tmp_path / "c", 0))
        assert read(5) == 3 and asked == [3, 5]
        assert read(7) == 5 and asked == [3, 5, 7]   # the full pages are not asked for again
        assert read(7) == 5 and asked == [3, 5, 7, 7]  # the last one is


def test_the_bundled_table_covers_rare_and_common_tags():
    index = CooccurrenceIndex()
    assert "tears" in index.query("crying", limit=5)
    assert index.query("dogeza") and index.query("sad smile")
    assert index.query("black footwear") and index.query("china dress")
    assert index.query("sad smile, crying", limit=10)
    assert "instrument" in index.query("music", limit=5)
    assert len(index.query("smile", categories=[4])) == len(index.query("smile", categories=[3])) == 20


def test_a_missing_table_answers_nothing(tmp_path):
    assert CooccurrenceIndex(related_db=tmp_path / "none.sqlite").query("smile") == []
