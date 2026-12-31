"""The posts made after the posts file (related.py), read from the API.

Of each only the id and the tags are kept, in the cache folder, in files of `CHUNK` posts. A run goes
on after the last one kept, so one cut short loses little, and the next update asks only for what is new.
A post gets most of its tags in its first days: the ones younger than `SETTLED` wait for another run.
"""
from __future__ import annotations

import datetime as dt
import sys
import time
from pathlib import Path

import httpx
import pyarrow as pa
import pyarrow.parquet as pq

from .index import API, DELAY, USER_AGENT, read_page
from .related import SHA256, cache_dir

PAGE = 200          # the most Danbooru returns of posts per request
CHUNK = 50 * PAGE
SETTLED = dt.timedelta(days=7)


def folder() -> Path:
    """Of the posts after this posts file: a newer one has some of them inside."""
    return cache_dir() / f"after-{SHA256[:12]}"


def kept() -> list[Path]:
    """The files, by the id of the last post of each."""
    return sorted(folder().glob("*.parquet"), key=lambda path: int(path.stem))


def last_of(path: Path) -> int:
    """The highest id of a file of posts."""
    found = pq.ParquetFile(path)
    column = found.schema_arrow.get_field_index("id")
    return max(found.metadata.row_group(part).column(column).statistics.max for part in range(found.num_row_groups))


def _keep(records: list[dict]) -> None:
    path = folder() / f"{records[-1]['id']}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")   # a run cut short leaves no broken file behind
    pq.write_table(pa.table({name: [record[name] for record in records] for name in ("id", "tag_string")}), part)
    part.replace(path)


def read_new(client: httpx.Client, after: int, until: dt.datetime, delay: float = DELAY) -> int:
    """Keeps the posts with an id above `after` made before `until`; returns how many."""
    waiting: list[dict] = []
    count, more = 0, True
    while more:
        page = read_page(client, "/posts.json", {
            "only": "id,created_at,tag_string", "limit": str(PAGE), "page": f"a{after}"}, delay)
        page.sort(key=lambda record: record["id"])
        old = [record for record in page if dt.datetime.fromisoformat(record["created_at"]) < until]
        more = len(page) == PAGE == len(old)
        waiting += old
        if waiting and (len(waiting) >= CHUNK or not more):
            _keep(waiting)
            count += len(waiting)
            waiting = []
            print(f"  posts: {count} new, of {old[-1]['created_at'][:10] if old else 'before'}", file=sys.stderr, flush=True)
        if more:
            after = page[-1]["id"]
            time.sleep(delay)
    return count


def update(base: Path) -> list[Path]:
    """Reads what is new after the posts file and what is kept, and returns all the files after it."""
    after = int(files[-1].stem) if (files := kept()) else last_of(base)
    print("Reading the new posts ...", file=sys.stderr)
    with httpx.Client(base_url=API, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        read_new(client, after, dt.datetime.now(dt.timezone.utc) - SETTLED)
    return kept()
