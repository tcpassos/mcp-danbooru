"""Bring the Danbooru tag index up to today.

The index follows Danbooru: the tags it uses now, under the names they have now. Models know
the names of the day their training data was made, so the index also keeps what each tag was
called before and until when. With that, `check_tags` answers for any date.

It reads every tag of the indexed categories (general, series, character), every alias, also
those that no longer hold, and when tags were retired. Then:

- a tag in use is indexed with today's number of posts (`--min-posts`, default 1);
- a tag that was renamed leaves the list and becomes a former name of the new one, with the day
  of the change and the posts it last had (`china_dress` became `qipao` on 2026-07-22);
- a tag that Danbooru retired (`black_footwear`) stays, with the day it was retired and the
  posts it last had;
- an indexed tag whose posts were all given other tags (`black_serafuku`) stays too, as retired
  on a day not known.

It rewrites:

  data/vocabulary/danbooru/tags.json   {"tags": [[name, category, posts, created, retired], ...],
                                        "aliases": {name: [tag, since, created, posts]},
                                        "past_aliases": [[name, tag, since, until], ...]}
                                       Days are YYYY-MM-DD. `retired` is there only for a retired
                                       tag, and "" when its day is not known. The posts of an alias are the ones it had as a tag of
                                       this index, or 0.
  data/danbooru_tags.csv               the same tags, with their aliases
  data/vocabulary/danbooru/info.json   gains `snapshot` (date, source, min_posts)

and then runs, in this order, what is built on that list:

  scripts/build_groups.py     the wiki's tag groups
  scripts/build_tag_vocab.py  the descriptions and the suggest_tags embeddings, which take
                              the general tags with enough posts to be good suggestions
  scripts/build_related.py    the tags used together

Not refreshed here: taxonomy.json (scripts/build_taxonomy.py, run on its own and read its
diff) and characters.jsonl, which has no source that can be refreshed this way. The report
counts the new characters it does not describe.

Run it from a home connection: Danbooru sits behind Cloudflare, which often turns away cloud
servers. It reads the public API, one request per second (about 12 minutes); the steps after it
read the wiki and download the posts (5 GB, once).

    uv run --extra build python scripts/refresh_snapshot.py --dry-run --report report.md
    uv run --extra build python scripts/refresh_snapshot.py --report report.md

Read the report (it makes a good pull request description) and the diff before committing.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
VOCAB = DATA / "vocabulary" / "danbooru"
TAGS_JSON = VOCAB / "tags.json"
INFO_JSON = VOCAB / "info.json"
TAGS_CSV = DATA / "danbooru_tags.csv"
CHARACTERS = DATA / "characters.jsonl"

API = "https://danbooru.donmai.us"
USER_AGENT = "mcp-danbooru-refresh/1.0 (+https://github.com/tcpassos/mcp-danbooru)"
PAGE = 1000          # the most Danbooru returns per request
DELAY = 1.0          # seconds between requests: polite to a public API
RETRIES = 4          # tries for a request Danbooru asks to slow down (HTTP 429)
#: `page=b<id>` returns the records below that id, newest first. Starting above any id
#: makes the first page follow the same order as the rest.
ABOVE_ANY_ID = 2**31 - 1
MIN_POSTS = 1

#: Danbooru tag categories kept in the index (artist 1 and meta 5 are left out).
CATEGORIES = {0: "general", 3: "series", 4: "character"}


class RefreshError(RuntimeError):
    """The API could not be read; the message says why and what to do."""


# --------------------------------------------------------------------------- fetching

def fetch_all(client: httpx.Client, path: str, params: dict[str, str],
              delay: float = DELAY) -> list[dict]:
    """Every record of a Danbooru index, newest id first.

    Pages by id (`page=b<id>`, records below that id) rather than by page number, which
    Danbooru caps and which shifts while records are added."""
    records: list[dict] = []
    before = ABOVE_ANY_ID
    while True:
        query = dict(params, limit=str(PAGE), page=f"b{before}")
        response = _get(client, path, query, delay)
        if response.status_code in (403, 503):
            raise RefreshError(
                f"Danbooru refused the request (HTTP {response.status_code}). It often turns "
                "away cloud servers; run this from a home connection.")
        if response.status_code != 200:
            raise RefreshError(f"{path} answered HTTP {response.status_code}: {response.text[:200]}")
        page = response.json()
        if not isinstance(page, list):
            raise RefreshError(f"{path} answered something that is not a list: {str(page)[:200]}")
        records.extend(page)
        print(f"  {path}: {len(records)} records", file=sys.stderr)
        if len(page) < PAGE:
            return records
        before = min(int(record["id"]) for record in page)
        time.sleep(delay)


def _get(client: httpx.Client, path: str, query: dict[str, str], delay: float) -> httpx.Response:
    for attempt in range(RETRIES):
        try:
            response = client.get(path, params=query)
        except httpx.HTTPError as exc:
            raise RefreshError(f"could not reach {API}: {exc}") from None
        if response.status_code != 429:
            return response
        time.sleep(delay * 5 * (attempt + 1))
    raise RefreshError(f"{path}: Danbooru kept asking to slow down (HTTP 429); try again later")


NAMES_PER_REQUEST = 50   # names asked for at once by `search[name_comma]`


@dataclass
class Read:
    """What Danbooru answered."""
    tags: list[dict]       # those with posts, the retired ones and those of the index before
    aliases: list[dict]    # of any status, each with the day its name was made
    retired: list[dict]    # the versions of tags in which they were retired


def fetch(client: httpx.Client, indexed: Iterable[str], delay: float = DELAY) -> Read:
    """`indexed`: the tags of the index before. Of the tags without posts, about as many as those
    with them, only these and the retired ones are asked for."""
    def ask(path: str, params: dict[str, str]) -> list[dict]:
        found = fetch_all(client, path, params, delay)
        time.sleep(delay)
        return found

    kept = {"search[category]": ",".join(str(c) for c in CATEGORIES),
            "only": "id,name,category,post_count,created_at,is_deprecated"}
    aliases = ask("/tag_aliases.json", {
        "only": "id,antecedent_name,consequent_name,status,created_at,updated_at,antecedent_tag[created_at]"})
    versions = ask("/tag_versions.json", {"search[is_deprecated]": "true", "only": "id,name,version,created_at"})
    tags = ask("/tags.json", {**kept, "search[post_count]": ">=1"})
    tags += ask("/tags.json", {**kept, "search[post_count]": "0", "search[is_deprecated]": "true"})
    found = {t["name"] for t in tags} | {a["antecedent_name"] for a in aliases if a["status"] == "active"}
    left = sorted(set(indexed) - found)
    for start in range(0, len(left), NAMES_PER_REQUEST):
        tags += ask("/tags.json", {**kept, "search[name_comma]": ",".join(left[start:start + NAMES_PER_REQUEST])})
    return Read(tags, aliases, versions)


# --------------------------------------------------------------------------- building

@dataclass
class Snapshot:
    tags: list[list]                    # [name, category, posts, created, retired if it was], most posts first
    aliases: dict[str, list]            # name -> [tag, since, created, posts], by name
    past_aliases: list[list] = field(default_factory=list)   # [name, tag, since, until], by name

    def names(self) -> dict[str, str]:
        """The tag that each alias leads to."""
        return {name: tag for name, (tag, *_) in self.aliases.items()}


def _day(record: dict, key: str = "created_at") -> str:
    return str(record.get(key) or "")[:10]


def retired_on(versions: list[dict]) -> dict[str, str]:
    """The day each tag was retired. One retired, brought back and retired again counts from the
    last time: between the two there is a version that is not among these."""
    of: dict[str, list[dict]] = defaultdict(list)
    for record in versions:
        of[record["name"]].append(record)
    found = {}
    for name, records in of.items():
        records.sort(key=lambda r: -r["version"])
        first = records[0]
        for record in records[1:]:
            if record["version"] != first["version"] - 1:
                break
            first = record
        found[name] = _day(first)
    return found


def build(read: Read, previous: Snapshot | None = None, min_posts: int = MIN_POSTS) -> Snapshot:
    """The snapshot the server reads. The previous one only gives what Danbooru no longer says:
    how many posts a tag had before it was renamed, retired or emptied, and that it existed."""
    before = {tag[0]: tag for tag in previous.tags} if previous else {}
    had = {name: tag[2] for name, tag in before.items()}
    if previous:
        had |= {name: alias[3] for name, alias in previous.aliases.items() if alias[3]}
    known = {record["name"]: record for record in read.tags if record["category"] in CATEGORIES}
    retired = retired_on(read.retired)

    now = {r["antecedent_name"]: r for r in read.aliases if r["status"] == "active"}

    def today(name: str) -> str:
        seen = {name}
        while name in now and now[name]["consequent_name"] not in seen:
            name = now[name]["consequent_name"]
            seen.add(name)
        return name

    tags: dict[str, list] = {}
    for name, record in known.items():
        posts = record["post_count"]
        gone = record["is_deprecated"] or not posts
        if today(name) == name and (posts >= min_posts or name in before or name in had):
            # Of a tag that is retired or emptied Danbooru only counts what is left to clean up.
            posts = max(posts, had.get(name, 0)) if gone else posts
            tags[name] = [name, record["category"], posts, _day(record), *([retired.get(name, "")] if gone else [])]
    # Danbooru moved these to a category the index does not have, or lost them.
    tags |= {name: tag for name, tag in before.items()
             if name not in tags and (name not in now or today(name) not in tags)}

    aliases = {}
    for name, record in now.items():
        tag = today(name)
        if tag in tags and name not in tags:
            aliases[name] = [tag, _day(record), _day(record.get("antecedent_tag") or {}), had.get(name, 0)]
    past = {(r["antecedent_name"], r["consequent_name"], _day(r), _day(r, "updated_at"))
            for r in read.aliases if r["status"] != "active"}
    indexed = tags.keys() | aliases.keys()
    return Snapshot(
        tags=sorted(tags.values(), key=lambda t: (-t[2], t[0])),
        aliases=dict(sorted(aliases.items())),
        # One that held for no whole day never named anything.
        past_aliases=sorted(list(p) for p in past if p[2] < p[3] and (p[0] in indexed or p[1] in indexed)))


def read_snapshot(path: Path = TAGS_JSON) -> Snapshot:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Snapshot(tags=data["tags"], aliases=data["aliases"], past_aliases=data["past_aliases"])


def write(snapshot: Snapshot, min_posts: int, today: dt.date) -> None:
    TAGS_JSON.write_text(json.dumps(asdict(snapshot), ensure_ascii=False), encoding="utf-8")

    by_tag: dict[str, list[str]] = defaultdict(list)
    for name, (tag, *_) in snapshot.aliases.items():
        by_tag[tag].append(name)
    with TAGS_CSV.open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["tag", "category", "count", "alias"])
        for name, category, posts, *_ in snapshot.tags:
            out.writerow([name, category, posts, ",".join(by_tag.get(name, []))])

    info = json.loads(INFO_JSON.read_text(encoding="utf-8"))
    info["snapshot"] = {"date": today.isoformat(), "source": API, "min_posts": min_posts}
    INFO_JSON.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- report

def _character_entries() -> set[str]:
    """Character tags that characters.jsonl describes."""
    if not CHARACTERS.exists():
        return set()
    with CHARACTERS.open(encoding="utf-8") as f:
        return {json.loads(line).get("name") for line in f if line.strip()}


def report(old: Snapshot, new: Snapshot, today: dt.date, *, described: set[str], show: int = 40) -> str:
    """What the refresh changes, in markdown. `described`: the character tags that
    characters.jsonl covers, by any name."""
    old_tags = {t[0]: t for t in old.tags}
    new_tags = {t[0]: t for t in new.tags}
    described = described | {new.aliases[name][0] for name in described if name in new.aliases}
    by_posts = lambda names: sorted(names, key=lambda n: (-new_tags[n][2], n))
    renamed = sorted((n for n in old_tags if n in new.aliases), key=lambda n: (-new.aliases[n][3], n))
    became = {new.aliases[name][0] for name in renamed}
    added = by_posts(n for n in new_tags if n not in old_tags and n not in became)
    retired = by_posts(n for n, t in new_tags.items() if len(t) > 4 and len(old_tags.get(n, ())) < 5)
    moved = by_posts(n for n in set(old_tags) & set(new_tags) if old_tags[n][1] != new_tags[n][1])
    undescribed = sum(new_tags[n][1] == 4 and n not in described for n in added)
    counts = Counter(CATEGORIES[new_tags[n][1]] for n in added)

    def part(title: str, names: list[str], line) -> list[str]:
        rest = [f"- ... and {len(names) - show} more"] if len(names) > show else []
        return ["", f"### {title} ({len(names)})", *(map(line, names[:show]) if names else ["none"]), *rest]

    about = lambda n: f"{CATEGORIES[new_tags[n][1]]}, {new_tags[n][2]} posts"
    return "\n".join([
        f"## Danbooru tags on {today.isoformat()}",
        "",
        f"- Tags: {len(old.tags)} -> {len(new.tags)}",
        f"- Added: {len(added)} ({', '.join(f'{counts[c]} {c}' for c in sorted(counts)) or 'none'})",
        f"- Aliases: {len(old.aliases)} -> {len(new.aliases)}",
        f"- New character tags that characters.jsonl does not describe: {undescribed}",
        *part("Renamed", renamed, lambda n: f"- `{n}` is now `{new.aliases[n][0]}`, since {new.aliases[n][1]}"),
        *part("Retired", retired, lambda n: f"- `{n}` ({about(n)}), on {new_tags[n][4] or 'a day not known'}"),
        *part("Added, the most used first", added, lambda n: f"- `{n}` ({about(n)})"),
        *part("Changed category", moved,
              lambda n: f"- `{n}`: {CATEGORIES.get(old_tags[n][1])} -> {CATEGORIES[new_tags[n][1]]}"),
    ]) + "\n"


# --------------------------------------------------------------------------- main

def rebuild() -> None:
    """Everything built on the tag list. The descriptions cover the tags of the groups, so
    the groups come first."""
    for script in ("build_groups.py", "build_tag_vocab.py", "build_related.py"):
        print(f"Running {script} ...", file=sys.stderr)
        subprocess.run([sys.executable, str(ROOT / "scripts" / script)], check=True, cwd=ROOT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="fetch and report, write nothing")
    parser.add_argument("--report", type=Path, help="also write the report (markdown) here")
    parser.add_argument("--min-posts", type=int, default=MIN_POSTS,
                        help=f"smallest post count a tag needs to be indexed (default {MIN_POSTS})")
    args = parser.parse_args(argv)

    today = dt.date.today()
    old = read_snapshot()
    print(f"Reading {API} ...", file=sys.stderr)
    try:
        with httpx.Client(base_url=API, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
            read = fetch(client, (tag[0] for tag in old.tags))
    except RefreshError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not read.tags or not read.aliases:
        print("error: the API returned no tags or no aliases; nothing written", file=sys.stderr)
        return 1

    new = build(read, old, args.min_posts)
    text = report(old, new, today, described=_character_entries())
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.dry_run:
        return 0

    write(new, args.min_posts, today)
    rebuild()
    print("Done. Read the report and `git diff --stat` before committing.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
