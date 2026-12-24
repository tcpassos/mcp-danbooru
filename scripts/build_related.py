"""Count which tags are used together on Danbooru, for `get_related_tags`.

Every post up to the image model's training cutoff counts, and a pair needs only
`MIN_TOGETHER` posts to be kept, so rare tags have related tags too. Each tag keeps the
tags it shares the most posts with, so many of each category (`KEEP`).

Where the posts come from:

- the bulk is one file with the metadata of every post (tags and date, no pictures),
  uploaded to Hugging Face under CC0 by a person outside Danbooru. The revision is pinned
  and its checksum verified. Reading ten million posts from the API would take most of a
  day; this takes minutes. To move to a newer file, change `DUMP`, `REVISION` and `SHA256`;
- posts newer than that file, only when `--until` asks for them, come from the Danbooru
  API, 200 per request. The pages read are kept, so a run that stops goes on from there.

A post carries the names Danbooru uses today. Tags renamed since are counted under the name
the index has (`related.sqlite` answers for `china_dress` with the posts of `qipao`, which
replaced it). A tag Danbooru retired (`black_footwear`), or moved most posts away from
(`music`), keeps the related tags it had: what is left no longer says how it was used.

It writes `data/related.sqlite`:

  tags(id, name)       the index's tags that have related tags, or are one
  related(id, found)   the ids and the post counts of its related tags, most posts first,
                       as `mcp_danbooru.related_tags.pack` writes them

and keeps the counted posts in the cache folder (`posts_file`), a posts x tags matrix in the
order of tags.json, for other tools that need other counts.

It needs about 10 GB of memory and 5 GB of disk for the download, and takes a few minutes.

    uv run --extra build python scripts/build_related.py --until 2025-09-30
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import httpx
import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
import scipy.sparse as sp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import refresh_snapshot as refresh  # noqa: E402
from mcp_danbooru.related_tags import pack, unpack  # noqa: E402

RELATED_DB = refresh.DATA / "related.sqlite"

DUMP = "carterprince/danbooru-metadata"
REVISION = "11216f79d3a627a50251bbc96d89a7aa461735d9"
SHA256 = "dbdf624911ae9c5592ef01112d80a1495c5b195fb478af786e8c1b6e2ba4d9e7"

MIN_TOGETHER = 3     # posts two tags must share: below that it is chance
#: Related tags kept for each tag, by category: general, series and character.
KEEP = {0: 200, 3: 40, 4: 40}
POSTS_PER_PAGE = 200  # the most Danbooru returns per request for posts


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    path = Path(base) / "mcp-danbooru"
    path.mkdir(parents=True, exist_ok=True)
    return path


def posts_file(until: dt.date, snapshot: refresh.Snapshot) -> Path:
    """Where the posts x tags matrix is kept: another file for another index, other aliases or
    another posts file, which all change what is in it."""
    made_of = json.dumps([SHA256, [tag[0] for tag in snapshot.tags], sorted(snapshot.aliases.items())])
    return cache_dir() / f"posts-{until.isoformat()}-{hashlib.sha256(made_of.encode()).hexdigest()[:12]}.npz"


def end_of(until: dt.date) -> dt.datetime:
    return dt.datetime.combine(until + dt.timedelta(days=1), dt.time(), dt.timezone.utc)


# --------------------------------------------------------------------------- posts

def download() -> Path:
    """The posts file, downloaded once and checked."""
    from huggingface_hub import hf_hub_download

    path = Path(hf_hub_download(DUMP, "posts.parquet", repo_type="dataset", revision=REVISION,
                                cache_dir=cache_dir() / "hub"))
    checked = cache_dir() / f"{SHA256[:16]}.checked"
    if not checked.exists():
        with path.open("rb") as f:
            found = hashlib.file_digest(f, "sha256").hexdigest()
        if found != SHA256:
            raise refresh.RefreshError(f"{path} is not the expected file (sha256 {found})")
        checked.touch()
    return path


def dump_posts(path: Path, until: dt.date) -> Iterator[tuple[np.ndarray, np.ndarray, list[str]]]:
    """The posts of the file up to `until`, a part at a time: how many tags each has, the
    tags as numbers, and the names those numbers stand for."""
    parts = pq.ParquetFile(path).num_row_groups
    end = pa.scalar(end_of(until))

    def read(part: int):
        table = pq.ParquetFile(path).read_row_group(part, columns=["created_at", "tag_string"])
        created = table["created_at"]
        table = table.filter(pc.less(created, end.cast(created.type)))
        return _split(table["tag_string"].combine_chunks())

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        # A few parts ahead at most: the whole file does not fit in memory.
        step = 2 * (os.cpu_count() or 1)
        for start in range(0, parts, step):
            yield from pool.map(read, range(start, min(start + step, parts)))


def newest(path: Path) -> tuple[int, dt.datetime]:
    """The last post of the file: its id and when it was made."""
    posts = pq.read_table(path, columns=["id", "created_at"])
    last = pc.max(posts["id"])
    return last.as_py(), posts.filter(pc.equal(posts["id"], last))["created_at"][0].as_py()


def read_posts(snapshot: refresh.Snapshot, until: dt.date, path: Path | None = None) -> sp.csr_matrix:
    """The posts x tags matrix, read again and kept in `posts_file`."""
    names = [tag[0] for tag in snapshot.tags]

    def parts():
        dump = path or download()
        yield from dump_posts(dump, until)
        last, made = newest(dump)
        if made < end_of(until):
            with httpx.Client(base_url=refresh.API, headers={"User-Agent": refresh.USER_AGENT},
                              timeout=60) as client:
                yield from api_posts(client, last, until, cache_dir() / "posts")

    print("Reading the posts ...", file=sys.stderr)
    posts = matrix(parts(), names, snapshot.aliases)
    kept = posts_file(until, snapshot)
    part = kept.with_suffix(".part.npz")   # a run cut short leaves no broken file behind
    sp.save_npz(part, posts, compressed=False)
    part.replace(kept)
    return posts


def api_posts(client: httpx.Client, after: int, until: dt.date, cache: Path,
              delay: float = refresh.DELAY) -> Iterator[tuple[np.ndarray, np.ndarray, list[str]]]:
    """The posts that follow the one with the id `after`, up to a day, from the Danbooru
    API. Full pages are kept in `cache`; the last one, still growing, is not."""
    while True:
        kept = cache / f"after-{after}.json"
        if kept.exists():
            page = json.loads(kept.read_text(encoding="utf-8"))
        else:
            response = refresh._get(client, "/posts.json", {
                "tags": "status:any", "limit": str(POSTS_PER_PAGE), "page": f"a{after}",
                "only": "id,created_at,tag_string"}, delay)
            if response.status_code != 200:
                raise refresh.RefreshError(
                    f"/posts.json answered HTTP {response.status_code}: {response.text[:200]}")
            page = response.json()
            if len(page) == POSTS_PER_PAGE:
                cache.mkdir(parents=True, exist_ok=True)
                part = kept.with_suffix(".part")
                part.write_text(json.dumps(page), encoding="utf-8")
                part.replace(kept)
            time.sleep(delay)
        wanted = [post["tag_string"] for post in page
                  if dt.datetime.fromisoformat(post["created_at"]) < end_of(until)]
        if wanted:
            yield _split(pa.array(wanted, pa.large_string()))
        if len(page) < POSTS_PER_PAGE or len(wanted) < len(page):
            return
        after = max(post["id"] for post in page)
        print(f"  /posts.json: up to {page[0]['created_at'][:10]}", file=sys.stderr)


def _split(tag_strings: pa.Array) -> tuple[np.ndarray, np.ndarray, list[str]]:
    lists = pc.split_pattern(tag_strings, " ")
    tags = lists.flatten().dictionary_encode()
    return np.diff(np.asarray(lists.offsets)), np.asarray(tags.indices), tags.dictionary.to_pylist()


def matrix(parts, names: list[str], aliases: dict[str, str]) -> sp.csr_matrix:
    """Posts x tags of the index, 1 where the post has the tag. A name that is not in the
    index counts for the tag it is an alias of."""
    number = {name: i for i, name in enumerate(names)}
    lengths, columns = [], []
    for length, tags, found in parts:
        lookup = np.fromiter((number.get(name, number.get(aliases.get(name, ""), -1))
                              for name in found), np.int32, len(found))
        column = lookup[tags]
        known = column >= 0
        post = np.repeat(np.arange(len(length)), length)[known]
        lengths.append(np.bincount(post, minlength=len(length)))
        columns.append(column[known])
    if not lengths:
        raise refresh.RefreshError("there are no posts up to that date")
    starts = np.concatenate([[0], np.cumsum(np.concatenate(lengths))])
    columns = np.concatenate(columns)
    posts = sp.csr_matrix((np.ones(len(columns), np.int32), columns, starts),
                          shape=(len(starts) - 1, len(names)))
    posts.sum_duplicates()  # a post with both a tag and its alias has the tag once
    posts.data[:] = 1
    return posts


# --------------------------------------------------------------------------- pairs

def related(posts: sp.csr_matrix, category: np.ndarray, keep: dict[int, int] = KEEP,
            least: int = MIN_TOGETHER, work: int = 20_000_000) -> Iterator[tuple[int, np.ndarray, np.ndarray]]:
    """For each tag, the tags it shares the most posts with, so many of each category, and
    how many posts."""
    by_tag = posts.T.tocsr()
    uses = np.diff(by_tag.indptr)
    # Blocks of tags of about the same work (posts x their tags).
    block = np.cumsum(by_tag @ np.diff(posts.indptr).astype(np.int64)) // work
    edges = [0, *(np.flatnonzero(np.diff(block)) + 1).tolist(), len(uses)]

    def count(first: int, last: int) -> list[tuple[int, np.ndarray, np.ndarray]]:
        together = by_tag[first:last] @ posts
        found = []
        for row in range(last - first):
            part = slice(together.indptr[row], together.indptr[row + 1])
            tags, shared = together.indices[part], together.data[part]
            wanted = (shared >= least) & (tags != first + row)
            tags, shared = tags[wanted], shared[wanted]
            order = np.lexsort((tags, -shared))
            kinds = category[tags[order]]
            order = order[np.sort(np.concatenate(
                [np.flatnonzero(kinds == kind)[:most] for kind, most in keep.items()]))]
            if len(order):
                found.append((first + row, tags[order], shared[order]))
        return found

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for found in pool.map(count, edges[:-1], edges[1:]):
            yield from found


def renamed(names: list[str], alias_records: list[dict], used: np.ndarray) -> dict[int, int]:
    """Tags of the index with no posts left because Danbooru now uses another one of the
    index in their place (`china_dress` -> `qipao`)."""
    number = {name: i for i, name in enumerate(names)}
    now = {r.get("antecedent_name"): r.get("consequent_name") for r in alias_records}
    found = {}
    for i in np.flatnonzero(used == 0):
        name, seen = now.get(names[i]), set()
        while name in now and name not in seen:
            seen.add(name)
            name = now[name]
        if name in number and used[number[name]]:
            found[int(i)] = number[name]
    return found


def kept(path: Path, names: list[str], used: np.ndarray) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """The rows of the table being replaced for tags that lost most of their posts since: a
    tag cannot share more posts with another than it has."""
    if not path.exists():
        return {}
    number = {name: i for i, name in enumerate(names)}
    found = {}
    with closing(sqlite3.connect(path)) as db:
        now = {i: number.get(name) for i, name in db.execute("SELECT id, name FROM tags")}
        for tag, blob in db.execute("SELECT id, found FROM related"):
            ids, shared = unpack(blob)
            if now[tag] is not None and shared[0] > 2 * used[now[tag]]:
                rows = [(now[i], count) for i, count in zip(ids.tolist(), shared.tolist())
                        if now[i] is not None]
                if rows:
                    found[now[tag]] = tuple(np.array(rows).T)
    return found


def write(path: Path, names: list[str], rows, same_as: dict[int, int]) -> int:
    """Write the table; returns how many tags have related tags. The same rows always make
    the same file."""
    part = path.with_suffix(".part")
    part.unlink(missing_ok=True)
    others: dict[int, list[int]] = {}
    for old, new in sorted(same_as.items()):
        others.setdefault(new, []).append(old)
    named = np.zeros(len(names), bool)
    packed = {}
    for tag, tags, shared in rows:
        named[tags] = True
        blob = pack(tags, shared)
        for each in (tag, *others.get(tag, ())):
            named[each] = True
            packed[each] = blob
    db = sqlite3.connect(part)
    try:
        with db:
            db.execute("CREATE TABLE tags (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE)")
            db.execute("CREATE TABLE related (id INTEGER PRIMARY KEY, found BLOB NOT NULL)")
            db.executemany("INSERT INTO tags VALUES (?, ?)",
                           ((int(i), names[i]) for i in np.flatnonzero(named)))
            db.executemany("INSERT INTO related VALUES (?, ?)", sorted(packed.items()))
        db.execute("VACUUM")
    finally:
        db.close()
    part.replace(path)
    return len(packed)


# --------------------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--until", type=dt.date.fromisoformat, required=True,
                        help="the image model's training-data cutoff, YYYY-MM-DD")
    parser.add_argument("--posts", type=Path, help="the posts file, when it is already here")
    args = parser.parse_args(argv)

    if args.until >= dt.date.today():
        parser.error("--until must be a day that is over")

    snapshot = refresh.read_snapshot()
    names = [tag[0] for tag in snapshot.tags]
    try:
        with httpx.Client(base_url=refresh.API, headers={"User-Agent": refresh.USER_AGENT},
                          timeout=60) as client:
            alias_records = refresh.fetch_aliases(client)
        posts = read_posts(snapshot, args.until, args.posts)
    except refresh.RefreshError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"Counting the pairs of {posts.shape[0]} posts ...", file=sys.stderr)
    used = np.bincount(posts.indices, minlength=len(names))
    same_as = renamed(names, alias_records, used)
    before = {tag: row for tag, row in kept(RELATED_DB, names, used).items() if tag not in same_as}
    category = np.array([tag[1] for tag in snapshot.tags])
    rows = [row for row in related(posts, category) if row[0] not in before]
    rows += [(tag, *row) for tag, row in before.items()]
    covered = write(RELATED_DB, names, rows, same_as)
    print(f"{covered} of {len(names)} tags have related tags: {len(same_as)} through the tag that "
          f"replaced them, {len(before)} as they had before losing their posts. "
          f"{RELATED_DB.stat().st_size / 1e6:.0f} MB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
