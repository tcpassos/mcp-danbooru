"""Write data/characters.jsonl: what the characters of Danbooru look like and wear, and where they are from.

Every character tag in use with `MIN_POSTS` posts gets a line, the most used first:

  {"name", "post_count", "gender", "characteristics", "clothing", "copyright", "parents"}

- `characteristics` and `clothing`: the tags of kind appearance and garment (taxonomy.py) of the posts where
  the character is alone, since in the others a tag can be about somebody else. A tag needs a share of
  those posts, and `LEAST` of them: in two pictures it is chance. Alone is with `solo` and no other
  character tag, which would be of a cosplay or of a version with its own clothes; with fewer than `ENOUGH`
  such posts, all those with `solo` count.
- `gender`: `1girl` or `1boy`, when at least half of those posts have it and not the other too, or "", as for a
  robot or an animal.
- `copyright`: the series that at least half of all its posts have, one before the wider one it is part of.
- `parents`: the characters it is a version of, from Danbooru's implications.

A character seldom drawn alone has few looks or none, but always its name, and its series if there is one.

The posts are those of the posts file (related.py) and the ones made after it (posts.py).
"""
from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

import httpx
import numpy as np
import scipy.sparse as sp

from . import posts as new_posts
from .errors import Wrong
from .index import API, CHARACTERS, USER_AGENT, Snapshot, fetch_all, read_snapshot
from .paths import VOCAB
from .related import download, dump_posts, matrix, posts_matrix
from .taxonomy import DONE

MIN_POSTS = 20
#: The share of the posts of the character that must have the tag.
LOOKS, CLOTHES, GENDER, SERIES = .35, .15, .5, .5
#: Posts alone that must have a tag, however few there are.
LEAST = 3
#: Posts with no other character that are enough to leave out the rest.
ENOUGH = 10


def kinds(names: list[str]) -> np.ndarray:
    """The kind of each tag, or ""."""
    taxonomy = json.loads((VOCAB / "taxonomy.json").read_text(encoding="utf-8"))
    plain = [name.replace("_", " ") for name in names]
    return np.array(["" if DONE.fullmatch(name) else taxonomy.get(name, {}).get("kind", "") for name in plain])


def fetch_parents(client: httpx.Client) -> dict[str, list[str]]:
    """The characters that each one is a version of, and the series each one is part of: `yuki_miku` implies
    `hatsune_miku`."""
    parents = defaultdict(list)
    for record in fetch_all(client, "/tag_implications.json", {
            "search[status]": "active", "search[antecedent_tag][category]": "3,4",
            "only": "id,antecedent_name,consequent_name"}):
        parents[record["antecedent_name"]].append(record["consequent_name"])
    return parents


def above(name: str, parents: dict[str, list[str]]) -> set[str]:
    """All that a tag implies, however many steps away."""
    found, left = set(), [name]
    while left:
        left += (new := set(parents.get(left.pop(), ())) - found - {name})
        found |= new
    return found


def by_itself(alone: sp.csr_matrix, who: np.ndarray, characters: np.ndarray, over: dict[int, list[int]]) -> sp.csr_matrix:
    """Posts x characters of `who`: 1 where the character is alone. `alone`: the posts with `solo`; `over`: the
    characters that each one is a version of, which its posts have too."""
    column = {tag: i for i, tag in enumerate(characters.tolist())}
    pairs = [(column[tag], row) for row, one in enumerate(who.tolist()) for tag in (one, *over.get(one, ())) if tag in column]
    own = sp.csr_matrix((np.ones(len(pairs), np.int32), tuple(zip(*pairs))), shape=(len(characters), len(who)))
    named = alone[:, characters]
    all_solo = alone[:, who]
    total = np.asarray(named.sum(1)).ravel()
    strict = named @ own                                  # how many of the characters of the post are it or over it
    strict.data = (strict.data == np.repeat(total, np.diff(strict.indptr))).astype(np.int32)
    strict = strict.multiply(all_solo).tocsr()            # and the post has the character, not only what is over it
    few = np.asarray(strict.sum(0)).ravel() < ENOUGH
    return (strict @ sp.diags(~few, dtype=np.int32) + all_solo @ sp.diags(few, dtype=np.int32)).tocsr()


def shares(together: sp.csr_matrix, of: np.ndarray, share: float, least: int = 1) -> list[list[int]]:
    """For each row, the columns with at least this share of its posts, most posts first."""
    found = []
    for row, total in enumerate(of):
        part = slice(together.indptr[row], together.indptr[row + 1])
        columns, counts = together.indices[part], together.data[part]
        enough = (counts >= share * total) & (counts >= least)
        columns, counts = columns[enough], counts[enough]
        found.append(columns[np.lexsort((columns, -counts))].tolist())
    return found


def describe(posts: sp.csr_matrix, snapshot: Snapshot, kind: np.ndarray, parents: dict[str, list[str]],
             min_posts: int = MIN_POSTS) -> list[dict]:
    """The lines of the file. `posts`: the posts x tags matrix, in the order of the snapshot."""
    names = [tag[0] for tag in snapshot.tags]
    number = {name: i for i, name in enumerate(names)}
    category = np.array([tag[1] for tag in snapshot.tags])
    who = np.array([i for i, tag in enumerate(snapshot.tags)
                    if tag[1] == 4 and tag[2] >= min_posts and len(tag) == 4], dtype=int)
    entered = {names[i] for i in who}
    today = snapshot.names()
    now = defaultdict(list)
    for name, theirs in parents.items():
        now[today.get(name, name)] += [today.get(each, each) for each in theirs]

    theirs = posts[:, who]
    tags_alone = posts[np.asarray(posts[:, [number["solo"]]].todense()).ravel() > 0]
    theirs_alone = by_itself(tags_alone, who, np.flatnonzero(category == 4),
                             {i: [number[each] for each in above(names[i], now) if each in number] for i in who.tolist()})
    count, count_alone = (np.asarray(part.sum(0)).ravel() for part in (theirs, theirs_alone))

    def pick(of: sp.csr_matrix, tags: sp.csr_matrix, columns: np.ndarray, *asked) -> list[list[str]]:
        together = (of.T.tocsr() @ tags[:, columns]).tocsr()
        return [[names[columns[i]] for i in row] for row in shares(together, *asked)]

    looks = pick(theirs_alone, tags_alone, np.flatnonzero(kind == "appearance"), count_alone, LOOKS, LEAST)
    clothes = pick(theirs_alone, tags_alone, np.flatnonzero(kind == "garment"), count_alone, CLOTHES, LEAST)
    genders = pick(theirs_alone, tags_alone, np.array([number["1girl"], number["1boy"]]), count_alone, GENDER, LEAST)
    series = pick(theirs, posts, np.flatnonzero(category == 3), count, SERIES)

    def narrow_first(found: list[str]) -> list[str]:
        wider = [each for name in found for each in above(name, now)]
        return sorted(found, key=wider.count)

    return [{"name": names[i], "post_count": snapshot.tags[i][2], "gender": genders[row][0] if len(genders[row]) == 1 else "",
             "characteristics": looks[row], "clothing": clothes[row], "copyright": narrow_first(series[row]),
             "parents": sorted(entered.intersection(now.get(names[i], ())))}
            for row, i in enumerate(who)]


def write(rows: list[dict], path: Path = CHARACTERS) -> None:
    part = path.with_suffix(".part")
    part.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows),
                    encoding="utf-8", newline="\n")
    part.replace(path)


def report(before: list[dict], now: list[dict], show: int = 40) -> str:
    old, new = ({row["name"]: row for row in rows} for rows in (before, now))
    came = [row["name"] for row in now if row["name"] not in old]
    left = [row["name"] for row in before if row["name"] not in new]
    bare = sum(not row["characteristics"] and not row["clothing"] for row in now)
    lines = lambda names: [*(f"- `{name}`" for name in names[:show]),
                           *([f"- ... and {len(names) - show} more"] if len(names) > show else [])] or ["none"]
    return "\n".join([
        "## Characters", "", f"- Characters: {len(before)} -> {len(now)}",
        f"- With no looks or clothes known: {bare}",
        f"- With no series: {sum(not row['copyright'] for row in now)}",
        "", f"### New ({len(came)}), the most used first", *lines(came),
        "", f"### Gone ({len(left)})", *lines(left)]) + "\n"


def run() -> str:
    """Describes the characters again, and says who came and who left."""
    snapshot = read_snapshot()
    names, aliases = [tag[0] for tag in snapshot.tags], snapshot.names()
    before = []
    if CHARACTERS.exists():
        with CHARACTERS.open(encoding="utf-8") as lines:
            before = [json.loads(line) for line in lines]
    with httpx.Client(base_url=API, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        parents = fetch_parents(client)
    if not parents:
        raise Wrong("the API returned no versions of characters; nothing was written")
    after = new_posts.update(download())
    all_posts = sp.vstack([posts_matrix(snapshot), *(matrix(dump_posts(path), names, aliases) for path in after)],
                          format="csr")
    print(f"Describing the characters of {all_posts.shape[0]} posts ...", file=sys.stderr)
    rows = describe(all_posts, snapshot, kinds(names), parents)
    write(rows)
    return report(before, rows)
