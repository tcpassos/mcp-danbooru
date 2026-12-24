"""Build the data of the tag dictionary page: every tag group of the Danbooru wiki, what each
tag means and what it goes with.

    uv run --extra build python scripts/build_dictionary.py <page folder>
    uv run --extra build python scripts/build_dictionary.py <page folder> --refresh

Without `--refresh` nothing is asked of Danbooru: the page is built from the files of this
repository and from the posts file (5 GB, downloaded once, of a fixed revision), so the same
commit always gives the same bytes. The last line printed is a fingerprint of them, to compare
two runs. The one exception is a cutoff later than the posts file, whose newer posts come from
the Danbooru API and can change.

With `--refresh` it first runs refresh_snapshot.py (tags, groups, meanings, tags used
together) and reads again what only this page uses:

  dictionary/sources.json   which tag is a kind of which, and the wiki pages that point to each group
  dictionary/meanings.json  the wiki's text for the tags descriptions.json does not explain
  dictionary/closest.json   the groups closest in meaning to the tags in no group that the
                            suggest_tags embeddings leave out for having few posts

Read the report and the diff of these files before committing: from then on, they are what
the page is built from.

No list says which tag is in which group. A group holds the tags its page lists, the kinds of
those tags, the tags whose own page points to the group and, last, the tags in no group whose
kinds it lists. The other general tags with enough posts go to "Sem grupo", in a section named
after the group whose tags mean the closest. What is kept by hand is dictionary/pictures.json
(the drawn tags) and the rules of `Safety`.

It writes index.js (groups, sections and names), search.js, about.js and t/<n>.js (what the
tags mean and go with, some at a time). It takes about two minutes and 12 GB of memory.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import numpy as np
import scipy.sparse as sp

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_related  # noqa: E402
import build_tag_vocab as wiki  # noqa: E402
import refresh_snapshot as refresh  # noqa: E402

from mcp_danbooru import tag_search, vocab  # noqa: E402

KEPT = refresh.ROOT / "dictionary"
SOURCES = KEPT / "sources.json"
MEANINGS = KEPT / "meanings.json"
CLOSEST = KEPT / "closest.json"
PICTURES = KEPT / "pictures.json"

LOOSE_POSTS = 50     # posts a tag in no group needs to be shown
CLOSE = 1.2          # how close in meaning it has to be to a group to be shown under its name
WHOLE = 4096
NEIGHBOURS = 12      # tags that vote for that group

#: Two tags go together when they share this many posts, this part of the posts of the first,
#: and this many times more than by chance. A very common tag goes a little with many things
#: and a lot with none: it gets its best ones.
TOGETHER, SHARE, LIFT, FEW, LOOSER = 10, .01, 2, 8, 1.25
ALONE = .2           # a tag with this part of its posts of one person is counted in those only
MANY = 30            # tags shown of each group

#: The emotions a face can be drawn with, and the tag each is measured by.
MOODS = {"anger": "angry", "sad": "sad", "joy": "happy", "shy": "embarrassed", "fear": "scared",
         "wonder": "surprised"}
PER_FILE = 250       # tags in each file of t/


def plain(name: str) -> str:
    return " ".join(name.replace("_", " ").lower().split())


def title(name: str) -> str:
    return name[0].upper() + name[1:]


# --------------------------------------------------------------------------- sources

def known(name: str, index: vocab.Vocabulary) -> str | None:
    """The general tag the index has under this name, or None."""
    def general(tag: str | None) -> bool:
        return index.tags.get(tag, ("", 0))[0] == "general"

    tag = plain(name)
    if general(tag):
        return tag
    tag = index.aliases.get(tag)
    return tag if general(tag) else None


def fetch_sources(index: vocab.Vocabulary) -> dict:
    """What the wiki says today, by the names of the index and in alphabetical order, so that a
    diff shows only what changed."""
    kinds: dict[str, set[str]] = defaultdict(set)
    pages: dict[str, dict[str, list[str]]] = {}
    with httpx.Client(base_url=refresh.API, headers={"User-Agent": refresh.USER_AGENT}, timeout=60) as client:
        for record in refresh.fetch_all(client, "/tag_implications.json", {
                "search[status]": "active", "only": "id,antecedent_name,consequent_name"}):
            tag, kind = known(record["antecedent_name"], index), known(record["consequent_name"], index)
            if tag and kind and tag != kind:
                kinds[tag].add(kind)
        for group in index.groups:
            time.sleep(refresh.DELAY)
            pointing: dict[str, list[str]] = {}
            for page in sorted(refresh.fetch_all(client, "/wiki_pages.json", {
                    "search[linked_to]": "tag_group:" + group["name"].replace(" ", "_"),
                    "only": "id,title,body"}), key=lambda page: page["title"]):
                if tag := known(page["title"], index):
                    links = (known(link, index) for link in re.findall(r"\[\[([^\]|]+)", page["body"]))
                    pointing.setdefault(tag, [link for link in dict.fromkeys(links) if link])
            pages[group["name"]] = pointing
    return {"kinds": {tag: sorted(kinds[tag]) for tag in sorted(kinds)}, "pages": pages}


def write_kept(path: Path, what: dict) -> None:
    """One entry a line, for a diff that can be read."""
    def text(value, deep: int) -> str:
        if deep and isinstance(value, dict) and value:
            inside = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {text(v, deep - 1)}" for k, v in value.items())
            return "{\n" + inside + "\n}"
        return json.dumps(value, ensure_ascii=False)

    path.parent.mkdir(exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(text(what, 3) + "\n", encoding="utf-8", newline="\n")
    part.replace(path)


# --------------------------------------------------------------------------- groups

@dataclass(eq=False)
class Node:
    """A tag, or a title of the wiki, with what is below it."""
    name: str
    is_title: bool = False
    under: list[Node] = field(default_factory=list)


def outline(entries: list) -> list[Node]:
    """The levels of a group, as groups.json holds them."""
    return [Node(e) if isinstance(e, str) else Node(e.get("tag", e.get("name")), "name" in e, outline(e["under"]))
            for e in entries]


def walk(nodes: list[Node], section: Node | None = None) -> Iterator[tuple[Node, Node | None]]:
    """Each node with the title it is under."""
    for node in nodes:
        yield node, section
        yield from walk(node.under, node if node.is_title else section)


def tags_in(nodes: list[Node]) -> list[str]:
    return [node.name for node, _ in walk(nodes) if not node.is_title]


class Group:
    """A group of the wiki, grown with the tags its page does not list."""

    def __init__(self, name: str, area: str, entries: list) -> None:
        self.name, self.area = name, area
        self.top = outline(entries)
        self.rest: list[Node] = []           # tags that point to the group, near none of its sections
        self.nodes: dict[str, Node] = {}     # where each tag is first
        self.section: dict[str, Node | None] = {}
        for node, section in walk(self.top):
            if not node.is_title and node.name not in self.nodes:
                self.nodes[node.name], self.section[node.name] = node, section
        self.listed = set(self.nodes)

    def section_of(self, tags: list[str]) -> Node | None:
        """The section most of these tags are in."""
        found = Counter(self.section[tag] for tag in tags if self.section.get(tag))
        return found.most_common(1)[0][0] if found else None

    def add(self, tag: str, section: Node | None, below: Node | None = None, top: bool = False) -> None:
        node = Node(tag)
        (below.under if below else section.under if section else self.top if top else self.rest).append(node)
        self.nodes[tag], self.section[tag] = node, section

    def grow(self, above: dict[str, set[str]], pages: dict[str, list[str]], posts: dict[str, int]) -> None:
        """Add the kinds of the listed tags, each below its nearest one, and the tags whose page
        points here, in the section their page speaks most of."""
        kinds = (tag for tag in above if tag not in self.listed and above[tag] & self.listed)
        for tag in sorted(kinds, key=lambda tag: (len(above[tag]), tag)):
            near = min((up for up in above[tag] if up in self.nodes),
                       key=lambda up: (-len(above.get(up, ())), posts.get(up, 0), up))
            self.add(tag, self.section[near], below=self.nodes[near])
        for tag, links in pages.items():
            if tag not in self.nodes:
                self.add(tag, self.section_of([link for link in links if link in self.listed]))


class Tree:
    """Every group, and where each tag is."""

    def __init__(self, index: vocab.Vocabulary, sources: dict) -> None:
        self.index = index
        self.posts = {tag: count for tag, (_, count) in index.tags.items()}
        kinds = sources["kinds"]

        def up(tag: str, seen: frozenset = frozenset()) -> set[str]:
            found = {kind for kind in kinds.get(tag, ()) if kind not in seen}
            return found.union(*(up(kind, seen | {tag}) for kind in found)) if found else found

        #: Everything a tag is a kind of, and every kind of a tag.
        self.above = {tag: up(tag) - {tag} for tag in kinds}
        self.below: dict[str, set[str]] = defaultdict(set)
        for tag, ups in self.above.items():
            for each in ups:
                self.below[each].add(tag)

        self.groups = {g["name"]: Group(g["name"], g["area"], g["under"]) for g in index.groups}
        for name, group in self.groups.items():
            group.grow(self.above, sources["pages"].get(name, {}), self.posts)
        self._file_parents()

        self.member: dict[str, list[str]] = defaultdict(list)
        for name, group in self.groups.items():
            for tag in group.nodes:
                self.member[tag].append(name)
        #: The one group a tag is shown under: the smallest that lists it, the most precise.
        self.home = {
            tag: min([n for n in names if tag in self.groups[n].listed] or names,
                     key=lambda n: (len(self.groups[n].listed), n))
            for tag, names in self.member.items()}
        self.loose = sorted((tag for tag, (category, count) in index.tags.items()
                             if category == "general" and count >= LOOSE_POSTS and tag not in self.member),
                            key=lambda tag: (-self.posts[tag], tag))
        self.all = sorted({*self.member, *self.loose})

    def _file_parents(self) -> None:
        """A tag in no group goes to the group and section that list most of its kinds."""
        filed = {tag for group in self.groups.values() for tag in group.nodes}
        for tag in sorted((tag for tag in self.below if tag not in filed), key=lambda t: (len(self.below[t]), t)):
            kinds = sorted(self.below[tag])
            best = max(self.groups.values(), key=lambda g: (sum(k in g.listed for k in kinds), -len(g.nodes)))
            if hits := [kind for kind in kinds if kind in best.listed]:
                best.add(tag, best.section_of(hits), top=not any(node.is_title for node in best.top))

    def related(self, a: str, b: str) -> bool:
        """Whether one is a kind of the other: the pair says nothing."""
        return b in self.above.get(a, ()) or a in self.above.get(b, ())


# --------------------------------------------------------------------------- meanings

def missing(tags: list[str]) -> list[str]:
    return [tag for tag in tags if not wiki.says_something(tag_search.describe(tag))]


def about(tag: str, meanings: dict[str, str]) -> str:
    """The first sentences of what the wiki says, enough to tell what it is."""
    said = wiki.shorten(meanings.get(tag, "")) or tag_search.describe(tag)
    text = ""
    for sentence in re.split(r"(?<=[.!?])\s", re.sub(r"^1\. ", "", " ".join(said.split()))):
        if text and len(text) + len(sentence) > 240:
            break
        text = f"{text} {sentence}".strip()
        if len(text) >= 60:
            break
    return re.sub(r"\s*\.\.\.$", "…", text)


def whole(vectors: np.ndarray) -> np.ndarray:
    """In whole numbers, so that every machine gets the same sums whatever order it adds in."""
    vectors = vectors.astype(np.float64)
    return np.round(vectors / np.linalg.norm(vectors, axis=1, keepdims=True) * WHOLE)


def shipped_vectors() -> tuple[np.ndarray, dict[str, int]]:
    """The suggest_tags embeddings, and the row of each tag."""
    rows = json.loads(wiki.META_PATH.read_text(encoding="utf-8"))
    return whole(np.load(wiki.EMB_PATH)), {plain(row["tag"]): i for i, row in enumerate(rows)}


def closest(tree: Tree, tags: list[str], asked: np.ndarray,
            vectors: np.ndarray, at: dict[str, int]) -> dict[str, list[tuple[str, float]]]:
    """For each of the tags, the groups of the tags that mean the closest, the best first."""
    filed = [tag for tag in at if tag in tree.home]
    against = vectors[[at[tag] for tag in filed]]
    found = {}
    for start in range(0, len(tags), 500):
        some = slice(start, start + 500)
        for tag, near in zip(tags[some], asked[some] @ against.T / WHOLE ** 2, strict=True):
            votes: Counter = Counter()
            for i in np.argsort(-near, kind="stable")[:NEIGHBOURS]:
                votes[tree.home[filed[i]]] += float(near[i]) ** 4
            found[tag] = Counter({group: round(vote, 9) for group, vote in votes.items()}).most_common()
    return found


def closest_groups(tree: Tree) -> dict[str, list[tuple[str, float]]]:
    """The closest groups of every loose tag: counted here for those with a shipped embedding,
    as the last refresh left them for the others."""
    vectors, at = shipped_vectors()
    tags = [tag for tag in tree.loose if tag in at]
    kept = json.loads(CLOSEST.read_text(encoding="utf-8"))
    if new := [tag for tag in tree.loose if tag not in at and tag not in kept]:
        # Their closest group also tells whether they are about sex: never show them without it.
        raise refresh.RefreshError(f"{len(new)} tags are not in {CLOSEST.name}, such as {new[0]}: run it with --refresh")
    rare = {tag: [(group, vote) for group, vote in kept.get(tag, ()) if group in tree.groups]
            for tag in tree.loose if tag not in at}
    return closest(tree, tags, vectors[[at[tag] for tag in tags]], vectors, at) | rare


def closest_of_rare(tree: Tree, meanings: dict[str, str]) -> dict[str, list[tuple[str, float]]]:
    """The closest groups of the loose tags without a shipped embedding. Run on a refresh only:
    the model's numbers can change a little from one machine to another."""
    from fastembed import TextEmbedding

    vectors, at = shipped_vectors()
    tags = sorted(tag for tag in tree.loose if tag not in at)
    if not tags:
        return {}
    # Worded as build_tag_vocab.py words the shipped ones.
    texts = [f"Danbooru tag '{tag}'. {meanings[tag]}" if tag in meanings else tag for tag in tags]
    try:
        model = TextEmbedding(model_name=wiki.MODEL_NAME)
    except ValueError as exc:   # what fastembed raises when it cannot download it
        raise refresh.RefreshError(str(exc)) from exc
    asked = np.asarray(list(model.embed(texts)))
    found = closest(tree, tags, whole(asked), vectors, at)
    return {tag: [(group, round(vote, 3)) for group, vote in votes] for tag, votes in found.items()}


# --------------------------------------------------------------------------- safety

def words(*each: str) -> re.Pattern:
    return re.compile(r"\b(" + "|".join(each) + r")\b", re.I)


class Safety:
    """Children: no tag that makes them sexual is shown, and none that is sexual or about
    undressing is suggested beside a child or a school, in either direction.

    A tag is told by its name, its other names, its meaning and its groups."""
    BANNED = words("lolis?", "shotas?", "lolishota", "lolicon", "shotacon", "lolidom", "shotadom", "shotajiji",
                   "toddlercon", "lolibaba", "cunny", "osugaki")
    BANNED_MEANING = re.compile(r"prepubescent|\bunderaged?\b|\babout little girls\b|\byoung (girl|boy)\b.*\b(sexual|panties)", re.I)
    CHILD = words("child", "children", "toddler", "baby", "babies", "infant", "kindergarten", "elementary",
                  "randoseru", "aged down", "age regression")
    YOUNG = words("child", "children", "toddler", "baby", "babies", "infant", "kids?", "kindergarten", "elementary",
                  "school", "student", "randoseru", "aged down", "age regression", "ageplay", "diaper", "young",
                  "crib", "potty", "pacifier", "bib", "stroller", "cradle", "rattle", "swaddled",
                  "babywearing", "after birth", "serafuku", "uwabaki", "schoolgirl", "schoolboy", "kogal", "gakuran")
    YOUNG_MEANING = words("young girl", "young boy", "child", "children")
    INFANT_MEANING = words("baby", "babies", "infants?", "toddlers?", "child", "children")
    LEWD = words("penis", "penises", "pussy", "cum", "sex", "sexual", "anal", "erection", "orgasm", "masturbation",
                 "rape", "panty", "panties", "pantyshot", "upskirt", "underwear", "bra", "bras", "lingerie", "thong",
                 "cleavage", "nipples?", "nude", "naked", "topless", "bottomless", "breasts?", "cameltoe", "condom",
                 "crotch", "groin", "bondage", "bdsm", "love hotel", "see-through", "thighs?", "midriff", "ass",
                 "bulge", "pubic", "exposure", "aroused", "arousal", "seductive", "spread legs",
                 "(swimsuit|skirt|dress) lift",
                 "undressing", "revealing", "dick", "dildo", "vibrator", r"\w+job", "chastity", "strip poker", "stripping",
                 "wet dream", r"\w+philia")
    LEWD_MEANING = words("sex acts?", "sexual acts?", "sexual (?:intercourse|stimulation|pleasure|activity|favou?rs)",
                         r"masturbat\w+", "penis(?:es)?", "genitals?", "vaginas?", "dildos?")
    LEWD_GROUPS = {"nudity", "sexual attire", "sex objects", "pussy", "ass", "breasts tags"}
    SCHOOL_GROUPS = {"uniforms"}

    def __init__(self, tree: Tree, meanings: dict[str, str], close: dict[str, list[tuple[str, float]]]) -> None:
        explicit = set(tree.index.explicit)
        about_sex = {name for name, group in tree.groups.items() if group.area == "sex"}
        nicknames: dict[str, list[str]] = defaultdict(list)
        for alias, tag in tree.index.aliases.items():
            nicknames[tag].append(plain(alias))
        said = {tag: meanings.get(tag) or tag_search.describe(tag) or "" for tag in tree.all}

        self.sexual = {tag for tag in tree.all if tag in explicit or tree.home.get(tag) in about_sex
                       or tree.above.get(tag, set()) & explicit}
        self.out = {tag for tag in tree.all
                    if self.BANNED.search(tag) or any(self.BANNED.search(name) for name in nicknames[tag])
                    or self.BANNED_MEANING.search(said[tag]) or tag in self.sexual and self.YOUNG.search(tag)}
        #: The group a loose tag is shown under, never one about sex: closeness is a guess.
        self.near: dict[str, str | None] = {}
        for tag, votes in close.items():
            if votes and votes[0][0] in about_sex and not self.YOUNG.search(tag) and not self.INFANT_MEANING.search(said[tag]):
                self.sexual.add(tag)
            votes = [vote for vote in votes if vote[0] not in about_sex]
            self.near[tag] = votes[0][0] if votes and votes[0][1] >= CLOSE else None
        self.young = {tag for tag in tree.all if self.YOUNG.search(tag) or self.YOUNG_MEANING.search(said[tag])
                      or "school" in tag or tree.home.get(tag) in self.SCHOOL_GROUPS}
        self.lewd = {tag for tag in tree.all if tag in self.sexual or self.LEWD.search(tag) or self.LEWD_MEANING.search(said[tag])
                     or self.LEWD_GROUPS & {*tree.member.get(tag, ()), self.near.get(tag)}}

    def fit(self, a: str, b: str) -> bool:
        """Whether `b` can be suggested beside `a`."""
        if b in self.out or self.CHILD.search(a) or self.CHILD.search(b):
            return False
        if a in self.young and b in self.lewd or a in self.lewd and b in self.young:
            return False
        return a in self.sexual or b not in self.sexual


# --------------------------------------------------------------------------- what goes with what

class Pairs:
    """How often two tags share a post, against chance.

    A tag of one person (most poses and clothes) is counted in the posts of one person only,
    where its partners are its own and not those of someone else in the picture."""

    def __init__(self, tree: Tree, posts: sp.csr_matrix, column: dict[str, int]) -> None:
        self.tree = tree
        # A series or a person goes with everything it is drawn in: only general tags are matched.
        self.tags = [tag for tag in tree.all if tag in column and tree.index.tags[tag][0] == "general"]
        self.at = {tag: i for i, tag in enumerate(self.tags)}
        alone = np.zeros(posts.shape[0], bool)
        alone[posts[:, [column["solo"]]].tocoo().row] = True
        every = posts[:, [column[tag] for tag in self.tags]].tocsr()
        every.data = np.ones(len(every.data), np.int32)
        one = every[alone]
        #: (posts x tags, the same by tag, posts of each tag), of every post and of one person.
        self.every, self.one = ((m, m.tocsc(), np.asarray(m.sum(0)).ravel().astype(float)) for m in (every, one))

    def _where(self, i: int):
        return self.one if self.one[2][i] >= ALONE * self.every[2][i] else self.every

    def matches(self) -> dict[str, list[tuple[str, int, float]]]:
        """tag -> [(tag, posts shared, times more than by chance)]."""
        starts = range(0, len(self.tags), 100)
        with ThreadPoolExecutor(4) as pool:   # each part takes memory: a few at a time
            return {tag: found for part in pool.map(self._part, starts) for tag, found in part}

    def _part(self, start: int) -> list[tuple[str, list[tuple[str, int, float]]]]:
        end = min(start + 100, len(self.tags))
        shared = {id(kind): (kind[1][:, start:end].T.tocsr() @ kind[0]).tocsr() for kind in (self.one, self.every)}
        found = []
        for i in range(start, end):
            kind = self._where(i)
            counts, used, posts = shared[id(kind)][i - start], kind[2], kind[0].shape[0]
            if not used[i]:
                found.append((self.tags[i], []))
                continue
            together = counts.data.astype(float)
            lift = together * posts / (used[i] * used[counts.indices])
            keep = ((together >= TOGETHER) & (together / used[i] >= SHARE) & (lift >= LOOSER)
                    & (counts.indices != i))
            near = [(self.tags[j], int(n), float(times))
                    for j, n, times in sorted(zip(counts.indices[keep], together[keep], lift[keep], strict=True))
                    if not self.tree.related(self.tags[i], self.tags[j])]
            strong = [match for match in near if match[2] >= LIFT]
            found.append((self.tags[i], strong if len(strong) >= FEW else sorted(near, key=lambda m: -m[2])[:FEW]))
        return found

    def mood(self, tag: str) -> str | None:
        """The emotion a face is drawn with, when one clearly leads."""
        if tag not in self.at or "face tags" not in self.tree.member[tag]:
            return None
        for mood, anchor in MOODS.items():
            if tag == anchor or anchor in self.tree.above.get(tag, ()):
                return mood
        kind = self._where(self.at[tag])
        with_tag, used, posts = kind[1][:, self.at[tag]], kind[2], kind[0].shape[0]
        ranked = []
        for mood, anchor in MOODS.items():
            together = int((with_tag.T @ kind[1][:, self.at[anchor]]).sum())
            share = together / max(used[self.at[tag]], 1)
            lift = together * posts / max(used[self.at[tag]] * used[self.at[anchor]], 1)
            ranked.append((share * lift, together >= 30 and lift >= 2, mood))
        (first, clear, mood), (second, *_) = sorted(ranked, reverse=True)[:2]
        leads = first >= .25 and first >= 2 * second or first >= .03 and first >= 50 * second
        return mood if clear and leads else None


# --------------------------------------------------------------------------- the page

class Page:
    """The tree as the page shows it, with a number for each tag."""

    def __init__(self, tree: Tree, safety: Safety, pictures: dict[str, dict]) -> None:
        self.tree, self.out, self.pictures = tree, safety.out, pictures
        self.groups = [entry for group in tree.groups.values() if (entry := self._group(group))]
        self.groups.append(self._loose(safety.near))
        number = {entry["group"]: i for i, entry in enumerate(self.groups)}
        self.ids: dict[str, int] = {}
        for entry in self.groups:
            for section in entry["sections"]:
                for tag, _ in section["tags"]:
                    self.ids.setdefault(tag, len(self.ids))
        self.home = {tag: number[title(tree.home[tag])] if tag in tree.home else len(self.groups) - 1
                     for tag in self.ids}

    def _tags(self, nodes: list[Node], deep: int = 0) -> list[tuple[str, int]]:
        """The tags of a section and how deep each is: the drawn ones first, then the most used,
        each family by its best."""
        def best(node: Node) -> tuple[bool, int]:
            inside = tags_in([node])
            return (not any(tag in self.pictures for tag in inside),
                    -max((self.tree.posts.get(tag, 0) for tag in inside), default=0))

        found: list[tuple[str, int]] = []
        for node in sorted(nodes, key=best):
            if not node.is_title and node.name not in self.out:
                found.append((node.name, deep))
            found += self._tags(node.under, deep + (not node.is_title))
        return found

    def _section(self, name: str, nodes: list[Node], level: int = 0, **more) -> dict | None:
        """A section, counting the tags of its subsections and listing its own."""
        size = len(set(tags_in(nodes)) - self.out)
        own: dict[str, int] = {}
        for tag, deep in self._tags([node for node in nodes if not node.is_title]):
            own.setdefault(tag, deep)
        return {"name": name, "level": level, "size": size, "tags": list(own.items()), **more} if size else None

    def _sections(self, nodes: list[Node], level: int = 0) -> Iterator[dict]:
        for node in nodes:
            if node.is_title and (section := self._section(title(node.name), node.under, level)):
                yield section
                yield from self._sections(node.under, level + 1)

    def _group(self, group: Group) -> dict | None:
        bare = [node for node in group.top if not node.is_title]
        sections = [self._section(title(group.name), bare), *self._sections(group.top),
                    self._section("Outras", group.rest, pt=True)]
        size = len(set(group.nodes) - self.out)
        return {"group": title(group.name), "area": title(group.area), "size": size,
                "sections": [section for section in sections if section]} if size else None

    def _loose(self, near: dict[str, str | None]) -> dict:
        under: dict[str | None, list] = defaultdict(list)
        for tag in self.tree.loose:
            if tag not in self.out:
                under[near[tag]].append((tag, 0))
        named = sorted((name for name in under if name), key=lambda name: -len(under[name]))
        sections = [{"name": title(name), "level": 0, "size": len(under[name]), "tags": under[name]} for name in named]
        sections.append({"name": "Outras", "pt": True, "level": 0, "size": len(under[None]), "tags": under[None]})
        return {"group": "Sem grupo", "pt": True, "area": None, "size": sum(map(len, under.values())),
                "sections": sections}

    def goes(self, tag: str, matches: list[tuple[str, int, float]], safety: Safety) -> list[list[int]]:
        """What a tag goes with, by group from the strongest: [group, tag, tag, ...]. A few drawn
        ones come first."""
        by: dict[int, list] = defaultdict(list)
        strong: Counter = Counter()
        for other, together, lift in matches:
            if other in self.ids and safety.fit(tag, other):
                weight = round(math.log(lift) * math.log(together), 6)
                by[self.home[other]].append((-weight, other))
                strong[self.home[other]] += round(weight * lift ** .25, 6)
        found = []
        for group, _ in sorted(strong.items(), key=lambda each: (-round(each[1], 4), each[0])):
            near = [other for _, other in sorted(by[group])][:MANY]
            drawn = [other for other in near if other in self.pictures][:3]
            found.append([group, *(self.ids[other] for other in dict.fromkeys(drawn + near))])
        return found


def script(**values) -> str:
    return "".join(f"window.{name} = {packed(value)};\n" for name, value in values.items())


def packed(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def files(page: Page, pairs: Pairs, safety: Safety, meanings: dict[str, str]) -> dict[str, str]:
    """What to write: path -> text."""
    tree, names, ids = page.tree, list(page.ids), page.ids
    nicknames: dict[str, list[str]] = defaultdict(list)
    for alias, tag in tree.index.aliases.items():
        if alias.isascii():
            nicknames[tag].append(alias)
    pictures = {}
    for tag in names:
        if tag in page.pictures:
            mood = pairs.mood(tag)
            pictures[tag] = {**page.pictures[tag], **({"mood": mood} if mood else {}), "posts": tree.posts[tag]}
    # A tag is its number in NAMES, with how deep it is when below another.
    groups = [{**group, "sections": [
        {**section, "tags": [[ids[tag], deep] if deep else ids[tag] for tag, deep in section["tags"]]}
        for section in group["sections"]]} for group in page.groups]
    said = [about(tag, meanings) for tag in names]
    found = {
        "index.js": script(NAMES=names, HOMES=[page.home[tag] for tag in names], PICTURES=pictures, TREE=groups),
        "search.js": script(POSTS=[tree.posts[tag] for tag in names], ALSO=[" ".join(nicknames[tag]) for tag in names]),
        "about.js": script(ABOUT=said)}
    matches = pairs.matches()
    for start in range(0, len(names), PER_FILE):
        part = {i: [said[i], page.goes(names[i], matches.get(names[i], []), safety)]
                for i in range(start, min(start + PER_FILE, len(names)))}
        found[f"t/{start // PER_FILE}.js"] = f"Object.assign(window.MORE??={{}},{packed(part)});"
    return found


def names_in(folder: Path) -> tuple[set[str], set[str]]:
    """The tags and groups of the page as it is in the folder."""
    path = folder / "index.js"
    if not path.is_file():
        return set(), set()
    kept = dict(re.findall(r"^window\.(\w+) = (.*);$", path.read_text(encoding="utf-8"), re.M))
    try:
        return set(json.loads(kept["NAMES"])), {group["group"] for group in json.loads(kept["TREE"])}
    except (KeyError, ValueError):   # not a page of ours, or one cut short: nothing to compare with
        return set(), set()


def report(before: tuple[set[str], set[str]], page: Page) -> str:
    """What the page has, and what changed since the last run into the same folder."""
    now = set(page.ids), {group["group"] for group in page.groups}
    lines = [f"{len(now[0])} tags in {len(now[1])} lists, {len(page.groups[-1]['sections'])} of them sections "
             f"of the {page.groups[-1]['size']} tags in no group",
             "left out by the rules about children: " + ", ".join(sorted(page.out))]
    if before[0]:
        for what, old, new in (("groups", before[1], now[1]), ("tags", before[0], now[0])):
            for how, names in (("new", new - old), ("gone", old - new)):
                lines.append(f"{how} {what} ({len(names)}): {', '.join(sorted(names)) or 'none'}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- main

def posts_matrix(until: dt.date) -> tuple[sp.csr_matrix, dict[str, int]]:
    snapshot = refresh.read_snapshot()
    names = [tag[0] for tag in snapshot.tags]
    kept = build_related.posts_file(until, snapshot)
    posts = sp.load_npz(kept).tocsr() if kept.is_file() else build_related.read_posts(snapshot, until)
    return posts, {plain(name): i for i, name in enumerate(names)}


def build(refreshing: bool) -> tuple[Page, dict[str, str]]:
    index = vocab.default()
    if refreshing:
        print("Reading the wiki ...", file=sys.stderr)
        sources = fetch_sources(index)
        tree = Tree(index, sources)
        asked = missing(tree.all)
        found = wiki.fetch_wiki([tag.replace(" ", "_") for tag in asked])
        meanings = {tag: text for tag in asked if (text := found.get(tag.replace(" ", "_")))}
        rare = closest_of_rare(tree, meanings)
        # All or none: the page is made of the three.
        write_kept(SOURCES, sources)
        write_kept(MEANINGS, meanings)
        write_kept(CLOSEST, rare)
    tree = Tree(index, json.loads(SOURCES.read_text(encoding="utf-8")))
    meanings = json.loads(MEANINGS.read_text(encoding="utf-8"))
    safety = Safety(tree, meanings, closest_groups(tree))
    page = Page(tree, safety, json.loads(PICTURES.read_text(encoding="utf-8")))
    print("Counting what goes with what ...", file=sys.stderr)
    return page, files(page, Pairs(tree, *posts_matrix(refresh.last_until())), safety, meanings)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folder", type=Path, help="the page's folder")
    parser.add_argument("--refresh", action="store_true", help="read Danbooru again first (about half an hour)")
    parser.add_argument("--report", type=Path, help="also write the report here")
    args = parser.parse_args(argv)

    try:
        if args.refresh:
            subprocess.run([sys.executable, str(refresh.ROOT / "scripts" / "refresh_snapshot.py")], check=True)
        page, made = build(args.refresh)
    except (refresh.RefreshError, httpx.HTTPError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        if args.refresh:
            print("The page was not touched. Run it again, or `git restore data dictionary` to go back.",
                  file=sys.stderr)
        return 1

    text = report(names_in(args.folder), page)
    (args.folder / "t").mkdir(parents=True, exist_ok=True)
    whole = hashlib.sha256()
    for name in sorted(made):
        (args.folder / name).write_text(made[name], encoding="utf-8", newline="\n")
        whole.update(f"{name}\0{made[name]}\0".encode())
    for old in (args.folder / "t").glob("*.js"):
        if f"t/{old.name}" not in made:
            old.unlink()
    print(text)
    if args.report:
        args.report.write_text(text, encoding="utf-8", newline="\n")
    print("fingerprint", whole.hexdigest()[:16])
    return 0


if __name__ == "__main__":
    sys.exit(main())
