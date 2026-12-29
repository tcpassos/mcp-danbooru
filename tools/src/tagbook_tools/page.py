"""Build the data of the Tagbook page: every tag group of the Danbooru wiki, what each tag means and
what it goes with.

Nothing is asked of Danbooru: the page is built from the files of this repository and from the posts
file (5 GB, downloaded once, of a fixed revision), so the same commit always gives the same bytes. The
last line printed is a fingerprint of them, to compare two runs.

`read_wiki`, a part of `tagbook tags`, reads what only this page uses:

  tagbook/sources.json   which tag is a kind of which, and the wiki pages that point to each group
  tagbook/meanings.json  the wiki's text for the tags descriptions.json does not explain,
                         empty when it had none
  tagbook/closest.json   the groups closest in meaning to the tags in no group that the
                         suggest_tags embeddings leave out for having few posts

and gives the sentences and the pictures of renamed tags the name of today.

No list says which tag is in which group. A group holds the tags its page lists, the kinds of
those tags, the tags whose own page points to the group and, last, the tags in no group whose
kinds it lists, unless those kinds sit in two groups at once. The other general tags with enough
posts go to "No group": a `[[place]]` rule of rules.toml, the kinds of a parent in no group, or
the group whose tags mean the closest, never a group the wiki marks explicit. A place rule may
name such a group. What is kept by
hand is tagbook/rules.toml (which tags enter the page, and where a tag in no group is shown) and
the words `Safety` keeps apart in the suggestions.

What is called `own` has a name of ours and not of the wiki. Those names stay in English, like the groups.

It writes, in build/tagbook, index.json (names, posts, groups and sections), search.json (other
names), about.json (meanings) and t/<n>.json (what the tags mean and go with, some at a time). It also
writes tagbook/tags.json, the tags that entered, for the sentences and the pictures. The page itself is
page/, and `tagbook publish` sends both to Hugging Face. It takes about two minutes and 9 GB of memory.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import time
import tomllib
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

import httpx
import numpy as np
import scipy.sparse as sp

from mcp_danbooru import tag_search, vocab

from . import meanings as wiki
from . import related, tags as reading
from .errors import Wrong
from .index import API, DELAY, USER_AGENT, fetch_all, read_snapshot
from .paths import BUILD, KEPT, ROOT
from .pictures import follow_names

SOURCES = KEPT / "sources.json"
MEANINGS = KEPT / "meanings.json"
CLOSEST = KEPT / "closest.json"
PICTURES = KEPT / "pictures.json"
TAGS = KEPT / "tags.json"
PEOPLE = KEPT / "pictures.toml"
RULES = KEPT / "rules.toml"   # which tags enter the page

#: What the page reads, as `build` writes it.
BUILT = BUILD / "tagbook"
#: What it was made from, by the digest of each.
MADE_FROM = BUILD / "tagbook.json"
REPORT = BUILD / "tagbook.md"
#: Everything the build reads. Not tags.json, which it writes, nor what only the pictures use. The
#: revision of the posts file is in the code.
INPUTS = {
    "the tags": ["data/vocabulary", "data/tag_vocab", "tagbook/sources.json", "tagbook/meanings.json",
                 "tagbook/closest.json"],
    "the rules": ["tagbook/rules.toml"],
    "the pictures": ["tagbook/pictures.json", "tagbook/pictures.toml"],
    "the code": ["tools/src", "src/mcp_danbooru"]}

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
PER_FILE = 250       # tags in each file of t/: the page counts on it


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
    with httpx.Client(base_url=API, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        for record in fetch_all(client, "/tag_implications.json", {
                "search[status]": "active", "only": "id,antecedent_name,consequent_name"}):
            tag, kind = known(record["antecedent_name"], index), known(record["consequent_name"], index)
            if tag and kind and tag != kind:
                kinds[tag].add(kind)
        for group in index.groups:
            time.sleep(DELAY)
            pointing: dict[str, list[str]] = {}
            for page in sorted(fetch_all(client, "/wiki_pages.json", {
                    "search[linked_to]": "tag_group:" + group["name"].replace(" ", "_"),
                    "only": "id,title,body"}), key=lambda page: page["title"]):
                if tag := known(page["title"], index):
                    links = (known(link, index) for link in re.findall(r"\[\[([^\]|]+)", page["body"]))
                    pointing.setdefault(tag, [link for link in dict.fromkeys(links) if link])
            pages[group["name"]] = pointing
    return {"kinds": {tag: sorted(kinds[tag]) for tag in sorted(kinds)}, "pages": pages}


def write_kept(path: Path, what: dict, levels: int = 3) -> None:
    """One entry a line, down to these levels, for a diff that can be read."""
    def text(value, deep: int) -> str:
        if deep and isinstance(value, dict) and value:
            inside = ",\n".join(f"{json.dumps(k, ensure_ascii=False)}: {text(v, deep - 1)}" for k, v in value.items())
            return "{\n" + inside + "\n}"
        return json.dumps(value, ensure_ascii=False)

    path.parent.mkdir(exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(text(what, levels) + "\n", encoding="utf-8", newline="\n")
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

    def __init__(self, name: str, area: str, entries: list, explicit: bool = False) -> None:
        self.name, self.area, self.explicit = name, area, explicit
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

        self.groups = {g["name"]: Group(g["name"], g["area"], g["under"], bool(g.get("explicit")))
                       for g in index.groups}
        for name, group in self.groups.items():
            group.grow(self.above, sources["pages"].get(name, {}), self.posts)
        self._file_parents()

        self.member: dict[str, list[str]] = defaultdict(list)
        for name, group in self.groups.items():
            for tag in group.nodes:
                self.member[tag].append(name)
        #: The one group that says the most of a tag.
        self.home = {tag: self.smallest(tag, names) for tag, names in self.member.items()}
        self.loose = sorted((tag for tag, (category, count) in index.tags.items()
                             if category == "general" and tag not in self.member
                             and too_rare(count) is None),
                            key=lambda tag: (-self.posts[tag], tag))
        self.all = sorted({*self.member, *self.loose})

    def smallest(self, tag: str, names: list[str]) -> str:
        """Of these groups the smallest that lists the tag, the most precise.
        Character count lists breasts and penis to say how to count them: a group of the body wins."""
        found = [n for n in names if tag in self.groups[n].listed] or list(names)
        body = [n for n in found if self.groups[n].area == "body"]
        if "character count" in found and body:
            found = body
        return min(found, key=lambda n: (len(self.groups[n].listed), n))

    def _file_parents(self) -> None:
        """A tag in no group goes to the group and section that list most of its kinds.
        When two groups list as many, the kinds disagree and the tag stays in no group."""
        filed = {tag for group in self.groups.values() for tag in group.nodes}
        for tag in sorted((tag for tag in self.below if tag not in filed), key=lambda t: (len(self.below[t]), t)):
            kinds = sorted(self.below[tag])
            votes = Counter(group.name for group in self.groups.values() for kind in kinds if kind in group.listed)
            if not votes:
                continue
            (best, n), *rest = votes.most_common()
            if rest and rest[0][1] == n:
                continue
            group = self.groups[best]
            hits = [kind for kind in kinds if kind in group.listed]
            group.add(tag, group.section_of(hits), top=not any(node.is_title for node in group.top))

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
    as `read_wiki` left them for the others."""
    vectors, at = shipped_vectors()
    tags = [tag for tag in tree.loose if tag in at]
    kept = json.loads(CLOSEST.read_text(encoding="utf-8"))
    if new := [tag for tag in tree.loose if tag not in at and tag not in kept]:
        # Their closest group also tells whether they are about sex: never show them without it.
        raise Wrong(f"{len(new)} tags are not in {CLOSEST.name}, such as {new[0]}: `tagbook tags --only wiki --new-meanings`")
    rare = {tag: [(group, vote) for group, vote in kept.get(tag, ()) if group in tree.groups]
            for tag in tree.loose if tag not in at}
    return closest(tree, tags, vectors[[at[tag] for tag in tags]], vectors, at) | rare


def closest_of_rare(tree: Tree, meanings: dict[str, str]) -> dict[str, list[tuple[str, float]]]:
    """The closest groups of the loose tags without a shipped embedding. Only when the wiki is read:
    the model's numbers can change a little from one machine to another."""
    from fastembed import TextEmbedding

    vectors, at = shipped_vectors()
    tags = sorted(tag for tag in tree.loose if tag not in at)
    if not tags:
        return {}
    # Worded as meanings.py words the shipped ones.
    texts = [f"Danbooru tag '{tag}'. {meanings[tag]}" if meanings.get(tag) else tag for tag in tags]
    try:
        model = TextEmbedding(model_name=wiki.MODEL_NAME)
    except ValueError as exc:   # what fastembed raises when it cannot download it
        raise Wrong(str(exc)) from exc
    asked = np.asarray(list(model.embed(texts)))
    found = closest(tree, tags, whole(asked), vectors, at)
    return {tag: [(group, round(vote, 3)) for group, vote in votes] for tag, votes in found.items()}


# --------------------------------------------------------------------------- rules

#: What a rule can ask, and what it takes: a value, or the name of a list of that section.
ASKED = {"grouped": bool, "sexual": bool, "posts_below": int,
         "name": "words", "first_word": "words", "last_word": "words", "meaning": "words",
         "in": "groups", "near": "groups", "kinds_in": "groups"}


def words(*each: str) -> re.Pattern:
    return re.compile(r"\b(" + "|".join(each) + r")\b", re.I)


@cache
def rules() -> dict:
    """What rules.toml says, checked: the file is edited by hand."""
    def check(right: bool, what: str) -> None:
        if not right:
            raise Wrong(f"{RULES.name}: {what}")

    def texts(value) -> bool:
        return isinstance(value, list) and bool(value) and all(isinstance(each, str) and each for each in value)

    try:
        read = tomllib.loads(RULES.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise Wrong(f"{RULES.name}: {exc}") from exc
    check(set(read) <= {"rule", "hidden", "words", "groups", "place"}
          and {"rule", "hidden", "words", "groups"} <= set(read),
          "it needs [[rule]], [hidden], [words] and [groups], and nothing else besides [[place]]")
    names = {tag["name"] for tag in vocab.default().groups}
    areas = {group["area"] for group in vocab.default().groups}
    for name, found in read["words"].items():
        if isinstance(found, dict):
            check(found.keys() == {"first_words_of", "like"}, f"the words {name!r} need first_words_of and like")
            check(found["first_words_of"] in names, f"no group {found['first_words_of']!r}, in the words {name!r}")
            found = [found["like"]]
        check(texts(found), f"the words {name!r} are not a list of texts")
        try:
            words(*found)
        except re.error as exc:
            check(False, f"the words {name!r}: {exc}")
    for where, found in {"[hidden]": read["hidden"],
                         **{f"the groups {name!r}": found for name, found in read["groups"].items()}}.items():
        for key, valid in {"areas": areas, "groups": names}.items():
            check(found.get(key) == [] or texts(found.get(key)), f"{where} needs a list of {key}")
            check(set(found[key]) <= valid, f"no {key} {sorted(set(found[key]) - valid)}, in {where}")
    seen = set()
    for rule in read["rule"]:
        asked = rule.get("include", rule.get("exclude"))
        check(rule.keys() in ({"name", "include"}, {"name", "exclude"}) and isinstance(asked, dict) and bool(asked),
              f"a rule needs a name and one of include and exclude: {rule}")
        check(rule["name"] not in seen, f"two rules with the name {rule['name']!r}")
        seen.add(rule["name"])
        for what, value in asked.items():
            check(what in ASKED, f"the rule {rule['name']!r} asks for {what!r}, which does not exist")
            takes = ASKED[what]
            right = value in list(read[takes]) if isinstance(takes, str) else type(value) is takes
            check(right, f"the rule {rule['name']!r}: {what} cannot be {value!r}")
    seen = set()
    for rule in read.get("place", []):
        asked = {what: value for what, value in rule.items() if what not in {"name", "section"}}
        check(rule.keys() >= {"name", "section"} and asked and set(asked) <= {"called", "first_word", "last_word"},
              f"a place rule needs a name, a section and called, a first word or a last word: {rule}")
        check(rule["name"] not in seen, f"two place rules with the name {rule['name']!r}")
        seen.add(rule["name"])
        check(rule["section"] in names, f"no group {rule['section']!r}, in the place {rule['name']!r}")
        for what, value in asked.items():
            takes = "words" if what == "called" else ASKED[what]
            right = value in list(read[takes]) if isinstance(takes, str) else type(value) is takes
            check(right, f"the place {rule['name']!r}: {what} cannot be {value!r}")
    return read


def groups_in(found: dict[str, list[str]], groups: dict[str, Group]) -> set[str]:
    """The names of the groups that a list of rules.toml has, whole areas included."""
    return {name for name, group in groups.items() if group.area in found["areas"] or name in found["groups"]}


def too_rare(posts: int) -> str | None:
    """The rule that leaves out a tag in no group for its posts alone, if one does. Only of the
    rules before the first that asks for more: those tags need no closest groups."""
    for rule in rules()["rule"]:
        asked = rule.get("exclude", {})
        if not asked or asked.keys() - {"grouped", "posts_below"}:
            return None
        if not asked.get("grouped", False) and posts < asked.get("posts_below", math.inf):
            return rule["name"]
    return None


def filed_as_sexual(tree: Tree) -> set[str]:
    explicit = set(tree.index.explicit)
    sexual = {tag for tag in tree.all if tag in explicit or tree.above.get(tag, set()) & explicit
              or tag in tree.home and tree.groups[tree.home[tag]].area == "sex"}
    sexual |= {target for alias, target in tree.index.aliases.items()
               if alias in explicit and target in tree.all}
    return sexual


def meanings_of(tree: Tree, meanings: dict[str, str]) -> dict[str, str]:
    return {tag: meanings.get(tag) or tag_search.describe(tag) or "" for tag in tree.all}


def names_of(tree: Tree) -> dict[str, list[str]]:
    """The names of each tag, the former ones too: a tag is judged the same after it is renamed."""
    names = {tag: [tag] for tag in tree.all}
    for alias, tag in tree.index.aliases.items():
        if tag in names:
            names[tag].append(plain(alias))
    return names


def placed(tree: Tree, close: dict[str, list[tuple[str, float]]],
           names: dict[str, list[str]]) -> dict[str, str | None]:
    """The section of "No group" for each loose tag: a place rule, then the kinds of a parent
    in no group, then the group whose tags mean the closest. A guess never uses a hidden or
    explicit group. A place rule may. A tag about the young is not placed in an explicit group."""
    read = rules()
    compiled = {}
    for name, found in read["words"].items():
        if isinstance(found, dict):
            first = {tag.split()[0] for tag in tree.groups[found["first_words_of"]].listed}
            found = [re.escape(word) for word in sorted(first) if re.fullmatch(found["like"], word)]
        compiled[name] = words(*found)
    called = {name: re.compile("|".join(found if isinstance(found, list) else [found["like"]]), re.I)
              for name, found in read["words"].items()}
    hidden = groups_in(read["hidden"], tree.groups)
    explicit = {name for name, group in tree.groups.items() if group.explicit or group.area == "sex"}
    blocked = hidden | explicit
    young = words(*read["words"]["young"])

    def about_young(tag: str) -> bool:
        return any(young.search(name) for name in names[tag])

    def meets(tag: str, rule: dict) -> bool:
        if "called" in rule and not any(called[rule["called"]].search(n) for n in names[tag]):
            return False
        if "first_word" in rule and not compiled[rule["first_word"]].fullmatch(tag.split()[0]):
            return False
        if "last_word" in rule and not compiled[rule["last_word"]].fullmatch(tag.split()[-1]):
            return False
        return True

    near: dict[str, str | None] = {}
    ruled = set()
    for tag in tree.loose:
        rule = next((rule for rule in read.get("place", []) if meets(tag, rule)), None)
        if rule and rule["section"] not in hidden and not (rule["section"] in explicit and about_young(tag)):
            near[tag] = rule["section"]
            ruled.add(tag)
        else:
            votes = [vote for vote in close.get(tag, ()) if vote[0] not in blocked]
            # Holding tags is for holding something. A bag or a book is not that.
            if votes and votes[0][0] == "holding tags" and tag.split()[0] != "holding":
                votes = votes[1:]
            near[tag] = votes[0][0] if votes and votes[0][1] >= CLOSE else None
    for tag in sorted(tree.loose, key=lambda tag: (len(tree.above.get(tag, ())), tag)):
        if tag in ruled:
            continue
        parents = [parent for parent in tree.above.get(tag, ()) if parent in near]
        if parents:
            dest = near[sorted(parents)[0]]
            if dest in explicit and about_young(tag):
                continue
            near[tag] = dest
    return near


class Rules:
    """The rules of rules.toml, which explains them, and what they decide for each tag."""

    def __init__(self, tree: Tree, meanings: dict[str, str], close: dict[str, list[tuple[str, float]]]) -> None:
        self.tree, self.close = tree, close
        self.said, self.sexual, self.shown = meanings_of(tree, meanings), filed_as_sexual(tree), set(tree.all)
        self.names = names_of(tree)
        self.words = {name: self._words(found) for name, found in rules()["words"].items()}
        self.groups = {name: groups_in(found, tree.groups) for name, found in rules()["groups"].items()}
        self.hidden = groups_in(rules()["hidden"], tree.groups)
        #: The name of the rule that decided each tag, None when it met none, and the tags that enter.
        self.decided: dict[str, str | None] = {}
        self.included = set()
        for tag in tree.all:
            rule = next((rule for rule in rules()["rule"] if self._meets(tag, rule)), None)
            self.decided[tag] = rule and rule["name"]
            if rule and "include" in rule:
                self.included.add(tag)

    def _words(self, found: list[str] | dict[str, str]) -> re.Pattern:
        if isinstance(found, dict):
            first = {tag.split()[0] for tag in self.tree.groups[found["first_words_of"]].listed}
            found = [re.escape(word) for word in sorted(first) if re.fullmatch(found["like"], word)]
        return words(*found)

    def _meets(self, tag: str, rule: dict) -> bool:
        return all(self._is(tag, what, value) for what, value in (rule.get("include") or rule["exclude"]).items())

    def _is(self, tag: str, what: str, value) -> bool:
        match what:
            case "grouped":
                return (tag in self.tree.member) == value
            case "sexual":
                return (tag in self.sexual) == value
            case "posts_below":
                return self.tree.posts.get(tag, 0) < value
            case "name":
                return any(self.words[value].search(name) for name in self.names[tag])
            case "first_word":
                return bool(self.words[value].fullmatch(tag.split()[0]))
            case "last_word":
                return bool(self.words[value].fullmatch(tag.split()[-1]))
            case "meaning":
                return bool(self.words[value].search(self.said[tag]))
            case "in":
                return not self.groups[value].isdisjoint(self.tree.member.get(tag, ()))
            case "near":
                votes = self.close.get(tag, ())
                inside = sum(vote for group, vote in votes if group in self.groups[value])
                return 0 < sum(vote for _, vote in votes) <= 2 * inside
            case "kinds_in":
                kinds = [kind for kind in self.tree.below.get(tag, ()) if kind in self.shown]
                inside = sum(self._is(kind, "in", value) or self._is(kind, "near", value) for kind in kinds)
                return len(kinds) > 1 and 2 * inside >= len(kinds)
        raise AssertionError(what)


# --------------------------------------------------------------------------- safety


class Safety:
    """Children: nothing sexual or about undressing is suggested beside a child or a school, in
    either direction. Which tags are shown at all is for the rules.

    A tag is told by all its names, its meaning and its groups."""
    CHILD = words("child", "children", "toddler", "baby", "babies", "infant", "kindergarten", "elementary",
                  "randoseru", "aged down", "age regression")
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
        about_sex = {name for name, group in tree.groups.items() if group.area == "sex" or group.explicit}
        said, names = meanings_of(tree, meanings), names_of(tree)

        def called(tag: str, what: re.Pattern) -> bool:
            return any(what.search(name) for name in names[tag])

        self.sexual = filed_as_sexual(tree)
        young = words(*rules()["words"]["young"])
        #: The group a loose tag is shown under, never one about sex: closeness is a guess.
        self.near = placed(tree, close, names)
        for tag, votes in close.items():
            if votes and votes[0][0] in about_sex and not called(tag, young) and not self.INFANT_MEANING.search(said[tag]):
                self.sexual.add(tag)
        self.young = {tag for tag in tree.all if called(tag, young) or self.YOUNG_MEANING.search(said[tag])
                      or any("school" in name for name in names[tag]) or tree.home.get(tag) in self.SCHOOL_GROUPS}
        self.child = {tag for tag in tree.all if called(tag, self.CHILD)}
        self.lewd = {tag for tag in tree.all if tag in self.sexual or called(tag, self.LEWD) or self.LEWD_MEANING.search(said[tag])
                     or self.LEWD_GROUPS & {*tree.member.get(tag, ()), self.near.get(tag)}}

    def fit(self, a: str, b: str) -> bool:
        """Whether `b` can be suggested beside `a`."""
        if a in self.child or b in self.child:
            return False
        if a in self.young and b in self.lewd or a in self.lewd and b in self.young:
            return False
        return True


# --------------------------------------------------------------------------- what goes with what

class Pairs:
    """How often two tags share a post, against chance.

    A tag of one person (most poses and clothes) is counted in the posts of one person only,
    where its partners are its own and not those of someone else in the picture."""

    def __init__(self, tree: Tree) -> None:
        self.tree = tree
        posts, column = posts_matrix()
        # A series or a person goes with everything it is drawn in: only general tags are matched.
        self.tags = [tag for tag in tree.all if tag in column and tree.index.tags[tag][0] == "general"]
        self.at = {tag: i for i, tag in enumerate(self.tags)}
        alone = np.zeros(posts.shape[0], bool)
        alone[posts[:, [column["solo"]]].tocoo().row] = True
        every = posts[:, [column[tag] for tag in self.tags]].tocsr()
        del posts   # the largest thing in memory
        # Hundreds of millions of ones: the four tables share them.
        ones = np.ones(every.nnz, np.int32)

        def both_ways(rows: sp.csr_matrix) -> tuple[sp.csr_matrix, sp.csc_matrix, np.ndarray]:
            rows.data = ones[:rows.nnz]
            columns = rows.tocsc()
            columns.data = rows.data
            return rows, columns, np.diff(columns.indptr).astype(float)

        one = every[alone]
        #: (posts x tags, the same by tag, posts of each tag), of every post and of one person.
        self.every, self.one = both_ways(every), both_ways(one)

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

    def __init__(self, tree: Tree, rules: Rules, safety: Safety, pictures: set[str]) -> None:
        self.tree, self.rules, self.pictures = tree, rules, pictures
        self.out = set(tree.all) - rules.included
        self.groups = [entry for name, group in tree.groups.items()
                       if name not in rules.hidden and (entry := self._group(group))]
        self.groups.append(self._loose(safety.near))
        number = {entry["group"]: i for i, entry in enumerate(self.groups)}
        self.ids: dict[str, int] = {}
        for entry in self.groups:
            for section in entry["sections"]:
                for tag, _ in section["tags"]:
                    self.ids.setdefault(tag, len(self.ids))
        #: The list a tag is shown under.
        self.home = {tag: number[title(tree.smallest(tag, [n for n in tree.member[tag] if n not in rules.hidden]))]
                     if tag in tree.home else len(self.groups) - 1 for tag in self.ids}

    def _tags(self, nodes: list[Node], deep: int = 0) -> list[tuple[str, int]]:
        """The tags of a section and how deep each is: the drawn ones first, then the most used,
        each family by its best."""
        def best(node: Node) -> tuple[bool, int]:
            inside = tags_in([node])
            return (not any(tag in self.pictures for tag in inside),
                    -max((self.tree.posts.get(tag, 0) for tag in inside), default=0))

        found: list[tuple[str, int]] = []
        for node in sorted(nodes, key=best):
            shown = not node.is_title and node.name not in self.out
            if shown:
                found.append((node.name, deep))
            found += self._tags(node.under, deep + shown)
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
                    self._section("Others", group.rest, own="others")]
        size = len(set(group.nodes) - self.out)
        return {"group": title(group.name), "area": title(group.area), "size": size,
                "sections": [section for section in sections if section]} if size else None

    def _loose(self, near: dict[str, str | None]) -> dict:
        under: dict[str | None, list] = defaultdict(list)
        for tag in self.tree.loose:
            if tag not in self.out:
                under[near[tag] if near[tag] not in self.rules.hidden else None].append((tag, 0))
        named = sorted((name for name in under if name), key=lambda name: -len(under[name]))
        sections = [{"name": title(name), "level": 0, "size": len(under[name]), "tags": under[name]} for name in named]
        sections.append({"name": "Others", "own": "others", "level": 0, "size": len(under[None]), "tags": under[None]})
        return {"group": "No group", "own": "no_group", "area": None, "size": sum(map(len, under.values())),
                "sections": sections}

    def goes(self, tag: str, matches: list[tuple[str, int, float]], safety: Safety) -> list[list[int]]:
        """What a tag goes with, by group from the strongest: [group, tag, tag, ...]. Of each group
        it is the strongest ones, and the ones most often drawn together come first."""
        by: dict[int, list] = defaultdict(list)
        strong: Counter = Counter()
        for other, together, lift in matches:
            if other in self.ids and safety.fit(tag, other):
                weight = round(math.log(lift) * math.log(together), 6)
                by[self.home[other]].append((-weight, other, together))
                strong[self.home[other]] += round(weight * lift ** .25, 6)
        found = []
        for group, _ in sorted(strong.items(), key=lambda each: (-round(each[1], 4), each[0])):
            near = sorted(sorted(by[group])[:MANY], key=lambda each: (-each[2], each[1]))
            found.append([group, *(self.ids[other] for _, other, _ in near)])
        return found


def packed(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def files(page: Page, pairs: Pairs, goes: dict[str, list[list[int]]], meanings: dict[str, str]) -> dict[str, str]:
    """What to write: path -> text."""
    tree, names, ids = page.tree, list(page.ids), page.ids
    nicknames: dict[str, list[str]] = defaultdict(list)
    for alias, tag in tree.index.aliases.items():
        if alias.isascii():
            nicknames[tag].append(alias)
    moods = {ids[tag]: mood for tag in names if tag in page.pictures and (mood := pairs.mood(tag))}
    # A tag is its number in the names, with how deep it is when below another.
    groups = [{**group, "sections": [
        {**section, "tags": [[ids[tag], deep] if deep else ids[tag] for tag, deep in section["tags"]]}
        for section in group["sections"]]} for group in page.groups]
    said = [about(tag, meanings) for tag in names]
    before = {ids[tag]: former for tag in names if (former := tree.index.former(tag))}
    retired = {ids[tag]: day for tag in names if (day := tree.index.retired.get(tag))}
    found = {
        "index.json": packed({"names": names, "homes": [page.home[tag] for tag in names],
                              "posts": [tree.posts[tag] for tag in names], "moods": moods, "tree": groups,
                              "former": before, "retired": retired}),
        "search.json": packed([" ".join(nicknames[tag]) for tag in names]),
        "about.json": packed(said)}
    for start in range(0, len(names), PER_FILE):
        part = {i: [said[i], goes[names[i]]]
                for i in range(start, min(start + PER_FILE, len(names)))}
        found[f"t/{start // PER_FILE}.json"] = packed(part)
    return found


def committed() -> dict[str, dict]:
    """The tags of the Tagbook as last committed, to tell what changed however many times this
    runs. Without git, or before the first commit, as the last run left them."""
    git = subprocess.run(["git", "show", f"HEAD:{TAGS.relative_to(ROOT).as_posix()}"], cwd=ROOT,
                         capture_output=True, check=False)
    if git.returncode == 0:
        return json.loads(git.stdout)
    return json.loads(TAGS.read_text(encoding="utf-8")) if TAGS.is_file() else {}


def report(before: dict[str, dict], page: Page) -> str:
    """What the page has, and what changed since the last commit."""
    now = set(page.ids), {group["group"] for group in page.groups}
    lines = [f"{len(now[0])} tags in {len(now[1])} lists, {len(page.groups[-1]['sections'])} of them sections "
             f"of the {page.groups[-1]['size']} tags in no group",
             "by the first rule each tag meets:"]
    met = Counter(page.rules.decided.values())
    met.update(rule for tag, (category, count) in page.tree.index.tags.items()
               if category == "general" and tag not in page.tree.member and (rule := too_rare(count)))
    for rule in rules()["rule"]:
        lines.append(f"  {'include' if 'include' in rule else 'exclude'} {met[rule['name']]}: {rule['name']}")
    lines += [f"  exclude {met[None]}: meets no rule", "groups in no list of the rules: "
              + ", ".join(sorted(set(page.tree.groups).difference(page.rules.hidden, *page.rules.groups.values())))]
    if unseen := sorted(page.rules.included - set(page.ids)):
        lines.append(f"let in, but only in hidden groups, so not shown ({len(unseen)}): {', '.join(unseen)}")
    if before:
        lines.append("changes since the last commit, or since the last run where git has none:")
        groups = [{facts["group"] for facts in before.values()}, {page.groups[i]["group"] for i in page.home.values()}]
        for how, names in (("new", groups[1] - groups[0]), ("gone", groups[0] - groups[1])):
            lines.append(f"{how} groups ({len(names)}): {', '.join(sorted(names)) or 'none'}")
        for how, names in (("new", now[0] - set(before)), ("gone", set(before) - now[0])):
            lines.append(f"{how} tags ({len(names)}){'' if names else ': none'}")
            by: dict[str, list[str]] = defaultdict(list)   # which rule brought it or took it away
            for tag in sorted(names):
                by[page.rules.decided.get(tag, "not among the tags the rules see") or "meets no rule"].append(tag)
            lines += [f"  {rule} ({len(tags)}): {', '.join(tags)}" for rule, tags in by.items()]
    return "\n".join(lines) + "\n"


def decided(page: Page) -> dict[str, str | None]:
    """The rule that let each tag in or left it out, None for one that meets none."""
    return page.rules.decided | {tag: rule for tag, (category, posts) in page.tree.index.tags.items()
                                 if category == "general" and tag not in page.rules.decided and (rule := too_rare(posts))}


def left_out(page: Page) -> dict[str, str]:
    """The tags the rules see that are not in the page, and why."""
    return {tag: "only in groups that are hidden" if tag in page.rules.included
            else f"left out by the rule {rule!r}" if rule else "meets no rule"
            for tag, rule in decided(page).items() if tag not in page.ids}


# --------------------------------------------------------------------------- the tags, for the pictures

def one_sex(tags: Iterable[str], posts: sp.csr_matrix, column: dict[str, int]) -> dict[str, str]:
    """The tags seen almost only on one sex, "f" or "m", by the posts of one person. Posts of
    someone dressed as the other sex say nothing of it, and do not count."""
    limits = tomllib.loads(PEOPLE.read_text(encoding="utf-8"))["one_sex"]

    def have(tag: str) -> np.ndarray:
        found = np.zeros(posts.shape[0], bool)
        if tag in column:
            found[posts[:, [column[tag]]].tocoo().row] = True
        return found

    woman, man = have("1girl"), have("1boy")
    alone = have("solo")
    for other in ("crossdressing", "otoko no ko", "trap"):   # the last is the older name of the second
        alone &= ~have(other)
    counts, sizes = [], []
    for those in (alone & woman & ~man, alone & man & ~woman):
        counts.append(np.bincount(posts[those].indices, minlength=posts.shape[1]))
        sizes.append(int(those.sum()))
    found = {}
    for tag in tags:
        if tag in column:
            women, men = (int(count[column[tag]]) for count in counts)
            times = (men + .5) / sizes[1] / ((women + .5) / sizes[0])
            # Few posts of women would also leave a man with none.
            if times < limits["rarer"] and women * sizes[1] / sizes[0] >= limits["posts"]:
                found[tag] = "f"
            elif times > limits["oftener"] and men >= limits["posts"]:
                found[tag] = "m"
    return found


def together(page: Page, goes: dict[str, list[list[int]]], shared: dict[str, dict[str, int]]) -> dict[str, list[str]]:
    """The pairs to be drawn in one picture: tag -> the ones after it in the alphabet. They are what the
    page suggests, under [pairs] in pictures.toml."""
    asked = tomllib.loads(PEOPLE.read_text(encoding="utf-8"))["pairs"]
    names = list(page.ids)
    can = {tag for tag in names if page.groups[page.home[tag]]["group"] in asked["groups"]}
    found = {tuple(sorted((tag, names[i]))) for tag in can for group in goes[tag] for i in group[1:]
             if names[i] in can and shared[tag][names[i]] >= asked["posts"]}
    by = defaultdict(list)
    for tag, other in sorted(found):
        by[tag].append(other)
    return by


def for_pictures(page: Page, who: dict[str, str], pairs: dict[str, list[str]]) -> dict[str, dict]:
    """What the sentences and the pictures have to know of each tag."""
    return {tag: {"posts": page.tree.posts[tag], "group": page.groups[page.home[tag]]["group"],
                  **({"sexual": True} if tag in page.rules.sexual else {}),
                  **({"who": who[tag]} if tag in who else {}),
                  **({"with": pairs[tag]} if tag in pairs else {})} for tag in sorted(page.ids)}


# --------------------------------------------------------------------------- main

def posts_matrix() -> tuple[sp.csr_matrix, dict[str, int]]:
    snapshot = read_snapshot()
    names = [tag[0] for tag in snapshot.tags]
    kept = related.posts_file(snapshot)
    posts = sp.load_npz(kept).tocsr() if kept.is_file() else related.read_posts(snapshot)
    return posts, {plain(name): i for i, name in enumerate(names)}


def drawn() -> set[str]:
    """The tags with a picture, of anyone."""
    return {tag for tags in json.loads(PICTURES.read_text(encoding="utf-8")).values() for tag in tags}


def read_wiki(new_only: bool = False) -> str:
    """Asks Danbooru again for what only the page uses. `new_only`: of the meanings, those never asked for."""
    print("Reading the wiki ...", file=sys.stderr)
    index = vocab.default()
    sources = fetch_sources(index)
    tree = Tree(index, sources)
    lacking = missing(tree.all)
    kept = json.loads(MEANINGS.read_text(encoding="utf-8")) if new_only else {}
    asked = [tag for tag in lacking if tag not in kept]
    print(f"{len(asked)} meanings to ask for, {len(lacking) - len(asked)} kept", file=sys.stderr)
    found = wiki.fetch_wiki([tag.replace(" ", "_") for tag in asked])
    meanings = {tag: kept[tag] if tag in kept else found.get(tag.replace(" ", "_"), "") for tag in lacking}
    rare = closest_of_rare(tree, meanings)
    # All or none: the page is made of the three.
    write_kept(SOURCES, sources)
    write_kept(MEANINGS, meanings)
    write_kept(CLOSEST, rare)
    moved = follow_names()
    return "\n".join([f"## Sentences that follow a renamed tag ({len(moved)})", "",
                      *(f"- `{former}` is `{tag}` now" for former, tag in moved)]) + "\n"


def arranged() -> tuple[Page, Safety, dict[str, str]]:
    """The page with its tags in place, from the files of this repository alone."""
    tree = Tree(vocab.default(), json.loads(SOURCES.read_text(encoding="utf-8")))
    meanings = json.loads(MEANINGS.read_text(encoding="utf-8"))
    close, pictures = closest_groups(tree), drawn()
    safety = Safety(tree, meanings, close)
    return Page(tree, Rules(tree, meanings, close), safety, pictures), safety, meanings


def build() -> tuple[Page, dict[str, str], dict[str, dict]]:
    page, safety, meanings = arranged()
    print("Counting what goes with what ...", file=sys.stderr)
    who = one_sex(page.ids, *posts_matrix())
    pairs = Pairs(page.tree)
    matches = pairs.matches()
    goes = {tag: page.goes(tag, matches.get(tag, []), safety) for tag in page.ids}
    shared = {tag: {other: posts for other, posts, _ in found} for tag, found in matches.items()}
    return page, files(page, pairs, goes, meanings), for_pictures(page, who, together(page, goes, shared))


def digests() -> dict[str, str]:
    """What the build reads, now."""
    found = {}
    for what, paths in INPUTS.items():
        seen = hashlib.sha256()
        for path in paths:
            for file in sorted((ROOT / path).rglob("*") if (ROOT / path).is_dir() else [ROOT / path]):
                if file.is_file() and "__pycache__" not in file.parts:
                    seen.update(f"{file.relative_to(ROOT).as_posix()}\0{hashlib.sha256(file.read_bytes()).hexdigest()}\0".encode())
        found[what] = seen.hexdigest()
    return found


def stale() -> list[str] | None:
    """What changed since the page was built, or None when it was not built on this computer."""
    if not MADE_FROM.is_file() or not (BUILT / "index.json").is_file():
        return None
    made, now = json.loads(MADE_FROM.read_text(encoding="utf-8")), digests()
    changed = [what for what in now if made.get(what) != now[what]]
    names = json.loads((BUILT / "index.json").read_text(encoding="utf-8"))["names"]
    if not changed and sorted(names) != sorted(json.loads(TAGS.read_text(encoding="utf-8"))):
        changed = [TAGS.name]   # put back by hand, or by git
    return changed


def tell(text: str) -> None:
    print(text)
    REPORT.parent.mkdir(exist_ok=True)
    REPORT.write_text(text, encoding="utf-8", newline="\n")


def run(dry_run: bool = False) -> int:
    """`tagbook build`"""
    if left := reading.cut_short():
        raise Wrong(left)
    rules()   # a mistake in the file is told before the slow work
    if dry_run:
        tell(report(committed(), arranged()[0]))
        return 0
    made_from = digests()   # before: what changes meanwhile is not in it
    page, made, facts = build()
    text = report(committed(), page)
    MADE_FROM.unlink(missing_ok=True)
    write_kept(TAGS, facts, levels=1)
    (BUILT / "t").mkdir(parents=True, exist_ok=True)
    whole = hashlib.sha256()
    for name in sorted(made):
        (BUILT / name).write_text(made[name], encoding="utf-8", newline="\n")
        whole.update(f"{name}\0{made[name]}\0".encode())
    for old in (BUILT / "t").glob("*.json"):
        if f"t/{old.name}" not in made:
            old.unlink()
    MADE_FROM.write_text(json.dumps(made_from, indent=2) + "\n", encoding="utf-8")
    tell(text)
    print("fingerprint", whole.hexdigest()[:16])
    return 0
