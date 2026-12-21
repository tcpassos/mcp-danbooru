"""Bring the Danbooru tag index up to an image model's training cutoff.

The index is there to match the tags the model learned. So a refresh is aimed at one
date, the model's training-data cutoff (`--until`), and follows three rules:

- it adds every tag of the indexed categories (general, series, character) that existed
  on Danbooru by that date and is still in use (`--min-posts`, default 1);
- it adds the active tag aliases that lead to an indexed tag (a later one can only lead
  to a tag that existed by then: `three-tone_hair` -> `multicolored_hair`);
- a tag renamed after that date into a name born after it (`pokemon_swsh` became
  `pokemon_sword_and_shield` in April 2026) is indexed under the old name, the one the
  model learned, and the new name becomes its alias. When both names existed by then
  (`china_dress` and `qipao`), both are indexed;
- it never removes a tag or an alias already in the index. Danbooru keeps renaming and
  retiring tags (in July 2026 `china_dress` became `qipao`), and a model trained before
  the change knows the old name. Changes made after `--until` are left out.

Post counts only rank results. A tag already indexed keeps its count; an added one gets
today's, which includes posts added after the cutoff.

It rewrites:

  data/vocabulary/danbooru/tags.json   the tags and the aliases
  data/danbooru_tags.csv               the same tags; the alias column holds the aliases
                                       (what used to be other names is gone: nothing reads
                                       that column)
  data/vocabulary/danbooru/info.json   gains `snapshot` (date, until, source, min_posts)

and then the suggest_tags embeddings (data/tag_vocab/, scripts/build_tag_vocab.py, which
takes the general tags with enough posts to be good suggestions).

Not refreshed here: taxonomy.json is built from the wiki's tag-group pages, not from the
tag list (scripts/build_taxonomy.py, run on its own and read its diff), and the
co-occurrence table and characters.jsonl have no source that can be refreshed this way.
The report counts what in them does not cover the new tags.

When to run it: when the image model the server feeds changes, with that model's cutoff.
Run it from a home connection: Danbooru sits behind Cloudflare, which often turns away
cloud servers. It reads the public API (about 500 requests, one per second), then the embeddings rebuild downloads the wiki descriptions and embeds them.

    uv run --extra build python scripts/refresh_snapshot.py --until 2025-09-30 --dry-run --report report.md
    uv run --extra build python scripts/refresh_snapshot.py --until 2025-09-30 --report report.md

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
from dataclasses import dataclass
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
VOCAB = DATA / "vocabulary" / "danbooru"
TAGS_JSON = VOCAB / "tags.json"
INFO_JSON = VOCAB / "info.json"
TAGS_CSV = DATA / "danbooru_tags.csv"
COOC_CSV = DATA / "danbooru_tags_cooccurrence.csv"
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


def fetch(client: httpx.Client, min_posts: int, until: dt.date, indexed: set[str],
          delay: float = DELAY) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Tags created on or before `until` (that whole day included); every active alias,
    with its creation time; for the tags renamed after `until` into a name born after it,
    the old names that existed by then, and the new names (for their post counts).
    `indexed`: names already in the index, not asked for again."""
    tags = fetch_all(client, "/tags.json", {
        "search[created_at]": f"..{until.isoformat()}",
        "search[post_count]": f">={min_posts}",
        "search[category]": ",".join(str(c) for c in CATEGORIES),
        "search[is_deprecated]": "false",
        "only": "id,name,category,post_count",
    }, delay)
    time.sleep(delay)
    aliases = fetch_all(client, "/tag_aliases.json", {
        "search[status]": "active",
        "only": "id,antecedent_name,consequent_name,created_at",
    }, delay)
    # Renamed after `until` into a name born after it: the old name is what the model
    # learned. It has no posts left, so the tag list above misses it.
    existed = indexed | {t["name"] for t in tags}
    late = [a for a in aliases if not _created_by(a, until) and a.get("consequent_name") not in existed]
    old_names = sorted({a["antecedent_name"] for a in late} - indexed)
    new_names = sorted({a["consequent_name"] for a in late})
    renamed = _fetch_names(client, old_names, {"search[created_at]": f"..{until.isoformat()}"}, delay)
    targets = _fetch_names(client, new_names, {}, delay)
    return tags, aliases, renamed, targets


def _fetch_names(client: httpx.Client, names: list[str], extra: dict[str, str],
                 delay: float) -> list[dict]:
    records: list[dict] = []
    for start in range(0, len(names), NAMES_PER_REQUEST):
        time.sleep(delay)
        records += fetch_all(client, "/tags.json", {
            "search[name_comma]": ",".join(names[start:start + NAMES_PER_REQUEST]),
            "search[category]": ",".join(str(c) for c in CATEGORIES),
            "only": "id,name,category,post_count",
            **extra,
        }, delay)
    return records


# --------------------------------------------------------------------------- building

@dataclass
class Snapshot:
    tags: list[list]                 # [name, category, post_count], most posts first
    aliases: dict[str, str]          # antecedent -> canonical tag, sorted by antecedent


def _created_by(record: dict, until: dt.date) -> bool:
    created = str(record.get("created_at") or "")[:10]
    return bool(created) and created <= until.isoformat()


def build(tag_records: list[dict], alias_records: list[dict], until: dt.date,
          min_posts: int = MIN_POSTS, previous: Snapshot | None = None,
          renamed_records: list[dict] | None = None,
          target_records: list[dict] | None = None) -> Snapshot:
    """The snapshot the server reads: the previous one, grown by the API records.

    Indexed: every previous tag, with its post count (today's counts hold years of posts
    the model never saw, so the older count is the closer one); every tag of the indexed
    categories created by `until` with at least `min_posts` posts, with today's count; and
    a tag renamed after `until` into a name born after it (`pokemon_swsh` ->
    `pokemon_sword_and_shield`), under the old name the model learned
    (`renamed_records`), with the new name's count (`target_records`), which is mostly
    the old name's posts.

    Aliases lead to an indexed tag from a name that is not itself one (an indexed tag is
    answered as itself, never as an alias): the previous ones, then Danbooru's (a later
    one can only lead to a tag that existed by `until`: `three-tone_hair` ->
    `multicolored_hair`), which win a conflict. A renamed tag's new name, and any alias
    into it, lead to the old name, when only one old name became it."""
    tags: dict[str, list] = {t[0]: list(t) for t in previous.tags} if previous else {}
    for record in tag_records:
        name, category, posts = record.get("name"), record.get("category"), record.get("post_count")
        if (name and name not in tags and category in CATEGORIES and isinstance(posts, int)
                and posts >= min_posts):
            tags[name] = [name, category, posts]

    late = [r for r in alias_records
            if not _created_by(r, until) and r.get("consequent_name") not in tags]
    old_names_of: dict[str, list[str]] = defaultdict(list)
    for record in late:
        old_names_of[record["consequent_name"]].append(record["antecedent_name"])
    target_counts = {r.get("name"): r.get("post_count") or 0 for r in target_records or []}
    existed = {r.get("name"): r.get("category") for r in renamed_records or []}
    for new, olds in old_names_of.items():
        for old in olds:
            if old not in tags and existed.get(old) in CATEGORIES:
                tags[old] = [old, existed[old], int(target_counts.get(new, 0))]
    # the new name -> the old one, where one indexed old name became it
    renamed = {new: olds[0] for new, olds in old_names_of.items()
               if len(olds) == 1 and olds[0] in tags}

    aliases: dict[str, str] = {}
    for antecedent, consequent in (previous.aliases if previous else {}).items():
        if consequent in tags and antecedent not in tags:
            aliases[antecedent] = consequent
    for record in alias_records:
        antecedent = record.get("antecedent_name")
        consequent = renamed.get(record.get("consequent_name"), record.get("consequent_name"))
        if antecedent and consequent in tags and antecedent not in tags and antecedent != consequent:
            aliases[antecedent] = consequent
    for new, old in renamed.items():
        aliases[new] = old
    return Snapshot(tags=sorted(tags.values(), key=lambda t: (-t[2], t[0])),
                    aliases={a: aliases[a] for a in sorted(aliases)})


def read_snapshot(path: Path = TAGS_JSON) -> Snapshot:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Snapshot(tags=[list(t) for t in data["tags"]], aliases=dict(data["aliases"]))


def write(snapshot: Snapshot, min_posts: int, today: dt.date, until: dt.date) -> None:
    TAGS_JSON.write_text(
        json.dumps({"tags": snapshot.tags, "aliases": snapshot.aliases}, ensure_ascii=False),
        encoding="utf-8")

    by_tag: dict[str, list[str]] = defaultdict(list)
    for antecedent, tag in snapshot.aliases.items():
        by_tag[tag].append(antecedent)
    with TAGS_CSV.open("w", encoding="utf-8", newline="") as f:
        out = csv.writer(f, lineterminator="\n")
        out.writerow(["tag", "category", "count", "alias"])
        for name, category, posts in snapshot.tags:
            out.writerow([name, category, posts, ",".join(by_tag.get(name, []))])

    info = json.loads(INFO_JSON.read_text(encoding="utf-8"))
    info["snapshot"] = {"date": today.isoformat(), "until": until.isoformat(), "source": API,
                        "min_posts": min_posts}
    INFO_JSON.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- report

def _character_entries() -> set[str]:
    """Character tags that characters.jsonl describes."""
    if not CHARACTERS.exists():
        return set()
    with CHARACTERS.open(encoding="utf-8") as f:
        return {json.loads(line).get("name") for line in f if line.strip()}


def _without_cooccurrence(snapshot: Snapshot) -> int:
    """General tags of the new snapshot that the co-occurrence table never mentions."""
    if not COOC_CSV.exists():
        return 0
    seen: set[str] = set()
    with COOC_CSV.open(encoding="utf-8", newline="") as f:
        rows = csv.reader(f)
        next(rows, None)
        for row in rows:
            seen.update(row[:2])
    return sum(1 for name, category, _ in snapshot.tags if category == 0 and name not in seen)


def report(old: Snapshot, new: Snapshot, today: dt.date, until: dt.date, *,
           described: set[str], without_cooccurrence: int, show: int = 40) -> str:
    """What the refresh adds, in markdown. `described`: the character tags that
    characters.jsonl covers."""
    old_tags = {t[0]: t for t in old.tags}
    new_tags = {t[0]: t for t in new.tags}
    added = sorted(set(new_tags) - set(old_tags), key=lambda n: (-new_tags[n][2], n))
    moved = sorted(n for n in set(old_tags) & set(new_tags) if old_tags[n][1] != new_tags[n][1])
    undescribed = [n for n in added if new_tags[n][1] == 4 and n not in described]
    alias_added = set(new.aliases) - set(old.aliases)
    alias_changed = [a for a in set(old.aliases) & set(new.aliases) if old.aliases[a] != new.aliases[a]]
    counts = Counter(CATEGORIES[new_tags[n][1]] for n in added)

    lines = [
        f"## Danbooru tags up to {until.isoformat()} (read {today.isoformat()})",
        "",
        f"- Tags: {len(old.tags)} -> {len(new.tags)}, +{len(added)} "
        f"({', '.join(f'{counts[c]} {c}' for c in sorted(counts)) or 'none'}); none removed",
        f"- Tags that changed category: {len(moved)}",
        f"- Aliases: {len(old.aliases)} -> {len(new.aliases)} "
        f"(+{len(alias_added)}, {len(alias_changed)} now lead elsewhere)",
        f"- New character tags that characters.jsonl does not describe: {len(undescribed)}",
        f"- General tags with no co-occurrence data: {without_cooccurrence}",
        "",
        "### Most used of the added tags",
        *[f"- `{n}` ({CATEGORIES[new_tags[n][1]]}, {new_tags[n][2]} posts)" for n in added[:show]],
    ]
    if len(added) > show:
        lines.append(f"- ... and {len(added) - show} more")
    if not added:
        lines.append("none")
    if moved:
        lines += ["", "### Changed category",
                  *[f"- `{n}`: {CATEGORIES.get(old_tags[n][1])} -> {CATEGORIES.get(new_tags[n][1])}"
                    for n in moved[:show]]]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- main

def rebuild_embeddings() -> None:
    print("Running build_tag_vocab.py ...", file=sys.stderr)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_tag_vocab.py")], check=True, cwd=ROOT)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="fetch and report, write nothing")
    parser.add_argument("--report", type=Path, help="also write the report (markdown) here")
    parser.add_argument("--until", type=dt.date.fromisoformat, required=True,
                        help="the image model's training-data cutoff, YYYY-MM-DD")
    parser.add_argument("--min-posts", type=int, default=MIN_POSTS,
                        help=f"smallest post count a tag needs to be indexed (default {MIN_POSTS})")
    args = parser.parse_args(argv)

    today = dt.date.today()
    print(f"Reading {API} ...", file=sys.stderr)
    try:
        with httpx.Client(base_url=API, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
            old = read_snapshot()
            tag_records, alias_records, renamed_records, target_records = fetch(
                client, args.min_posts, args.until, {t[0] for t in old.tags})
    except RefreshError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if not tag_records:
        print("error: the API returned no tags; nothing written", file=sys.stderr)
        return 1
    new = build(tag_records, alias_records, args.until, args.min_posts, previous=old,
                renamed_records=renamed_records, target_records=target_records)
    text = report(old, new, today, args.until, described=_character_entries(),
                  without_cooccurrence=_without_cooccurrence(new))
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8")
    if args.dry_run:
        return 0

    write(new, args.min_posts, today, args.until)
    rebuild_embeddings()
    print("Done. Read the report and `git diff --stat` before committing.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
