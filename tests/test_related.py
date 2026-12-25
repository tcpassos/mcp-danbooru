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


def test_a_retired_tag_keeps_the_related_tags_it_had(build, tmp_path):
    db = tmp_path / "related.sqlite"
    before = [*NAMES[:4], "grin", *NAMES[5:]]   # the table before, where one had another name
    build.write(db, before, [(5, np.array([0, 4, 1]), np.array([9, 6, 4]))])

    posts = posts_of(build, *["qipao smile"] * 3, "black_footwear")
    used = np.bincount(posts.indices, minlength=len(NAMES))
    kept = build.kept(db, NAMES, used, {"grin": "smile"})
    assert {tag: [row.tolist() for row in rows] for tag, rows in kept.items()} == {5: [[0, 1], [9, 6]]}
    assert not build.kept(db, NAMES, used + 9)
    rows = [*build.related(posts, np.zeros(6)), *((tag, *row) for tag, row in kept.items())]
    build.write(db, NAMES, rows)

    index = CooccurrenceIndex(related_db=db)
    assert index.related("smile") == [("qipao", 3)] and index.related("qipao") == [("smile", 3)]
    assert index.related("black_footwear") == [("solo", 9), ("smile", 6)]
    assert index.related("no_such_tag") == []
    written = db.read_bytes()
    build.write(db, NAMES, rows)
    assert db.read_bytes() == written


def test_every_post_of_the_file_is_read(build, tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = tmp_path / "posts.parquet"
    pq.write_table(pa.table({"id": [1, 2, 3], "tag_string": ["solo", "smile", "crying"]}), path, row_group_size=2)
    assert sum(len(length) for length, *_ in build.dump_posts(path)) == 3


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
