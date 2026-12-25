"""Tag vocabularies: the tags of a site, by the names they have and the ones they had.

Moved here from the easel plugin, which now leaves everything Danbooru to this server.
A vocabulary is data in `data/vocabulary/<name>/`:

  tags.json      {"tags": [[tag, category, posts, created, retired], ...],
                  "aliases": {name: [tag, since, created, posts]},
                  "past_aliases": [[name, tag, since, until], ...]}
                 (tools/src/tagbook_tools/index.py explains them)
  taxonomy.json  {tag: {"kind", "slot", "group", "explicit"}}         (optional)
  groups.json    {"groups": [{"name", "area", "explicit", "under": [node, ...]}, ...],
                 "explicit": [tag, ...]}: the wiki's tag groups, to browse by, with its levels.
                 A node is a tag, {"tag", "under"} for a tag with others below it, or
                 {"name", "under"} for a section; a tag can be in several (optional)
  characters.json {tag: {"series", "count", "appearance", "outfit", "sample"}}  (optional)
  info.json      {"description", "search_kinds", "outside", "outside_reason"}  (optional)

Everything here is offline and in memory. The index follows the site as it is today. A model
knows the names of the day its training data was made: `check` takes that day.

The index holds a few hundred thousand tags, so nothing scans it whole: a
word index answers searches, a sorted list answers prefixes, and close spellings are
looked for among tags of about the same length that start with the same character.

An index is never the whole truth. "Not found" means "do not rely on this as a tag",
not "this word is forbidden" — the caller can still say the same thing in plain language.
"""
from __future__ import annotations

import bisect
import difflib
import json
import math
import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

# Danbooru category ids, as stored in tags.json.
_CATEGORIES = {0: "general", 1: "artist", 3: "series", 4: "character", 5: "meta"}
_WEIGHTED = re.compile(r"^\((.+):\s*-?\d+(?:\.\d+)?\)$")


class VocabularyError(ValueError):
    """A vocabulary that is missing or unreadable."""


#: How close a spelling must be to be offered as "did you mean" (difflib ratio).
_CLOSE = 0.82
#: The shortest/longest length ratio two strings can have and still reach _CLOSE:
#: ratio = 2*matches/(a+b) <= 2*min/(min+max), so min/max >= _CLOSE/(2-_CLOSE).
_LENGTH_SPAN = _CLOSE / (2 - _CLOSE)


def _words(tag: str) -> list[str]:
    """The words of a tag, brackets dropped: `fern (sousou no frieren)` -> fern, sousou, ..."""
    return tag.replace("(", " ").replace(")", " ").split()


def _prefixed(ordered: list[str], prefix: str) -> list[str]:
    """The strings of a sorted list that start with `prefix`."""
    start = bisect.bisect_left(ordered, prefix)
    end = bisect.bisect_left(ordered, prefix + "\U0010ffff", start)
    return ordered[start:end]


class _Index:
    """Lookup structures over a vocabulary's tags and aliases, built once."""

    def __init__(self, tags: dict[str, tuple[str, int]], aliases: dict[str, str]):
        self.names = sorted(tags)
        self.alias_names = sorted(aliases)
        postings: dict[str, list[str]] = defaultdict(list)
        #: (first character, length) -> tags, for close spellings
        self.shapes: dict[tuple[str, int], list[str]] = defaultdict(list)
        for tag in tags:
            for word in set(_words(tag)):
                postings[word].append(tag)
            self.shapes[(tag[0], len(tag))].append(tag)
        self.postings = dict(postings)
        self.words = sorted(postings)

    def starting(self, word: str) -> set[str]:
        """Tags with a word that starts with `word`."""
        found: set[str] = set()
        for match in _prefixed(self.words, word):
            found.update(self.postings[match])
        return found

    def close(self, tag: str, n: int) -> list[str]:
        """Up to `n` tags spelled like `tag`, closest first. A typo in the first character
        is not looked for: that is what keeps this from comparing against every tag."""
        low = math.ceil(len(tag) * _LENGTH_SPAN)
        high = math.floor(len(tag) / _LENGTH_SPAN)
        pool = [t for size in range(low, high + 1) for t in self.shapes.get((tag[0], size), ())]
        return difflib.get_close_matches(tag, pool, n=n, cutoff=_CLOSE)


def normalize(tag: str) -> str:
    """The canonical spelling of a tag: lowercase, spaces for underscores, and without
    prompt-weight syntax, so `(Princess_Carry:2)` and `princess carry` are one tag."""
    text = (tag or "").strip()
    weighted = _WEIGHTED.match(text)
    if weighted:
        text = weighted.group(1)
    return " ".join(text.lower().replace("_", " ").split())


def walk(nodes: list, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple[str, ...], str, str, list]]:
    """(path to it, "tag" or "name", its name, what is below it) for all of an outline of
    groups.json, in the wiki's order."""
    for node in nodes:
        kind = "name" if isinstance(node, dict) and "name" in node else "tag"
        name, under = (node[kind], node["under"]) if isinstance(node, dict) else (node, [])
        yield path, kind, name, under
        yield from walk(under, (*path, name))


def tags_under(nodes: list) -> Iterator[str]:
    """Every tag of an outline; one filed in two places comes twice."""
    return (name for _, kind, name, _ in walk(nodes) if kind == "tag")


_RARE = 50   # posts; below it a tag that holds every word of a search does not end it
_STILL = "9999"   # after any day


class Renamed(NamedTuple):
    """A name that leads to a tag. Days are written YYYY-MM-DD, so they compare as text."""
    tag: str
    since: str
    until: str = _STILL   # the day it stopped leading there
    created: str = ""     # the day the name itself was made, when that is known
    posts: int = 0        # how many it had as a tag, when it was one of the index


@dataclass
class Vocabulary:
    name: str
    description: str = ""
    #: tag -> (category name, post count)
    tags: dict[str, tuple[str, int]] = field(default_factory=dict)
    #: alias -> canonical tag
    aliases: dict[str, str] = field(default_factory=dict)
    #: name -> everything it has led to, the aliases of today among them
    history: dict[str, list[Renamed]] = field(default_factory=dict)
    #: tag -> the day it was made
    created: dict[str, str] = field(default_factory=dict)
    #: tag -> the day it was retired, or "" when that is not known
    retired: dict[str, str] = field(default_factory=dict)
    #: tag -> kind (appearance, garment, pose, framing, lighting, background, ...)
    kinds: dict[str, str] = field(default_factory=dict)
    #: The kinds a caller may filter a search by. Kinds left out still classify tags
    #: but are not offered as filters.
    search_kinds: list[str] = field(default_factory=list)
    #: character tag -> what the character looks like, precomputed.
    characters: dict[str, dict] = field(default_factory=dict)
    #: The tag groups of the wiki, in its order (see tools/src/tagbook_tools/groups.py).
    groups: list[dict] = field(default_factory=list)
    #: Tags that show nudity or sex.
    explicit: set[str] = field(default_factory=set)
    outside: list[re.Pattern[str]] = field(default_factory=list)
    outside_reason: str = ""

    def __post_init__(self) -> None:
        # Built once, here, so concurrent requests never race to build it.
        self._index = _Index(self.tags, self.aliases)
        self._led_by: dict[str, list[str]] = defaultdict(list)
        for name, steps in self.history.items():
            for step in steps:
                if name not in self._led_by[step.tag]:
                    self._led_by[step.tag].append(name)

    def filters(self) -> list[str]:
        """Every value `search(kind=...)` accepts: the tag categories that occur, plus
        the vocabulary's public kinds."""
        kinds = self.search_kinds or sorted(set(self.kinds.values()))
        return sorted({cat for cat, _ in self.tags.values()} | set(kinds))

    def group(self, name: str) -> dict | None:
        """The tag group called `name`, also when written as "eyes" or "tag group:eyes tags"."""
        wanted = normalize(name).removeprefix("tag group:").strip()
        return next((group for called in (wanted, f"{wanted} tags") for group in self.groups
                     if group["name"] == called), None)

    def groups_of(self, tag: str) -> list[tuple[str, ...]]:
        """Every place the wiki files `tag` under: the group, its sections and the tags above it."""
        return [(group["name"], *path) for group in self.groups
                for path, kind, name, _ in walk(group["under"]) if kind == "tag" and name == tag]

    def current(self, name: str) -> str:
        """The name a tag has today."""
        name = normalize(name)
        return name if name in self.tags else self.aliases.get(name, name)

    def former(self, tag: str) -> list[tuple[str, str]]:
        """The names a tag had while it was in this index, and the day each was changed, the
        latest first."""
        found = [(step.since, name) for name in self._led_by.get(tag, ()) if self.aliases.get(name) == tag
                 for step in self.history[name] if step.until == _STILL and step.posts]
        return [(name, day) for day, name in sorted(found, reverse=True)]

    def _made(self, name: str) -> str:
        """The day a name was made, or "" when it is not known."""
        return self.created.get(name) or max((step.created for step in self.history.get(name, ())), default="")

    def _led_to(self, name: str, day: str) -> str | None:
        """The tag that `name` was an alias of on a day."""
        return next((step.tag for step in self.history.get(name, ()) if step.since <= day < step.until), None)

    def _led_through(self, name: str, day: str) -> str:
        """The end of the aliases of a day, starting at `name`."""
        seen = {name}
        while (tag := self._led_to(name, day)) and tag not in seen:
            seen.add(name := tag)
        return name

    def names_on(self, name: str, day: str) -> list[str]:
        """What the tag of this name was called on a day: usually one name; several when they
        were joined since, the most used first; none when it did not exist."""
        if self._led_to(name, day):
            return [self._led_through(name, day)]
        made, now = self._made(name), self.current(name)
        if made and made <= day or not made and name in self.tags:
            return [name]
        if now != name and (self._led_to(now, day) or self._made(now) <= day):
            return [self._led_through(now, day)]   # only the name asked for is newer
        tags, found = {name, now}, {}
        for tag in tags:
            for old in self._led_by.get(tag, ()):
                for step in self.history[old]:
                    if step.tag == tag and step.since > day and "" < self._made(old) <= day and not self._led_to(old, day):
                        found[old] = max(found.get(old, 0), step.posts)
        return sorted(found, key=lambda old: (-found[old], old))

    def _entry(self, tag: str) -> dict:
        category, count = self.tags[tag]
        entry = {"tag": tag, "category": category, "posts": count}
        if tag in self.kinds:
            entry["kind"] = self.kinds[tag]
        return entry

    def check(self, raw: str, day: str | None = None) -> dict:
        """Look one tag up, as Danbooru is today or as it was on a day (YYYY-MM-DD). `status`
        is one of:

        ok           a tag in the index (with category and post count)
        alias        another name; `use` is the tag to write instead
        retired      Danbooru stopped using it, on the day in `since` when that is known
        too_new      it did not exist on that day; `suggestions` are the tags it was made from,
                     when there were several
        not_checked  a kind of tag this index does not cover (quality, rating, artist)
        not_found    not in the index; `suggestions` are the nearest real tags
        """
        tag = normalize(raw)
        if not tag:
            return {"input": raw, "status": "not_found", "suggestions": []}
        if day and (tag in self.tags or tag in self.aliases or self._led_to(tag, day)):
            names, now = self.names_on(tag, day), self.current(tag)
            if len(names) != 1:
                return {"input": raw, "status": "too_new", "suggestions": names[:6]}
            if names[0] != tag:
                return {"input": raw, "status": "alias", "use": names[0]}
            if now != tag and now in self.tags:
                return {"input": raw, "status": "ok", **self._entry(now), "tag": tag}
        if tag in self.tags:
            result = {"input": raw, "status": "ok", **self._entry(tag)}
            gone = self.retired.get(tag)
            if gone is not None and (day is None or gone and gone <= day):
                result |= {"status": "retired", **({"since": gone} if gone else {})}
            if tag in self.characters:
                result["character"] = self.characters[tag]
            # `fern` is a plant; the character is `fern (sousou no frieren)`. Point at
            # qualified names so a bare word is not mistaken for the character.
            qualified = sorted(_prefixed(self._index.names, tag + " ("),
                               key=lambda t: self.tags[t][1], reverse=True)[:4]
            if qualified and result["category"] not in ("character", "series"):
                result["see_also"] = qualified
            return result
        if tag in self.aliases:
            since = next((step.since for step in self.history.get(tag, ()) if step.tag == self.aliases[tag]), None)
            return {"input": raw, "status": "alias", "use": self.aliases[tag], **({"since": since} if since else {})}
        if any(pattern.match(tag) for pattern in self.outside):
            return {"input": raw, "status": "not_checked", "reason": self.outside_reason}
        suggestions = [hit["tag"] for hit in self.search(tag, limit=5)]
        for near in self._index.close(tag, n=3):
            if near not in suggestions:
                suggestions.append(near)
        return {"input": raw, "status": "not_found", "suggestions": suggestions[:6]}

    def search(self, query: str, kind: str | None = None, limit: int = 10) -> list[dict]:
        """Tags matching the words of `query`, most useful first.

        A tag matches when every query word starts one of its words ("hug behind" finds
        `hug from behind`); failing that, when most of them do. Popular tags rank higher,
        because a model draws reliably the tags it saw often. `kind` narrows the
        results to a category (character, series, general) or a taxonomy kind (pose,
        garment, framing, lighting, background). When no tag in use holds every word, the
        most common tags holding any one of them follow."""
        words = normalize(query).split()
        if not words or max(len(w) for w in words) < 2:
            return []
        phrase = " ".join(words)
        wanted = (kind or "").strip().lower() or None
        scored: dict[str, float] = {}
        partial: dict[str, float] = {}

        def offer(tag: str, base: float) -> None:
            score = base + math.log10(self.tags[tag][1] + 1)
            if score > scored.get(tag, -1.0):
                scored[tag] = score

        def allowed(tag: str) -> bool:
            return wanted is None or wanted in (self.tags[tag][0], self.kinds.get(tag))

        # Only tags holding at least one query word are looked at, from the word index.
        holding = {word: self._index.starting(word) for word in dict.fromkeys(words)}
        hits_of: dict[str, int] = defaultdict(int)
        for word, tags in holding.items():
            for tag in tags:
                hits_of[tag] += words.count(word)
        long_holding = set().union(*(tags for word, tags in holding.items() if len(word) >= 4))
        if phrase in self.tags and allowed(phrase):
            offer(phrase, 12.0)
        for tag, hits in hits_of.items():
            if tag == phrase or not allowed(tag):
                continue
            if hits == len(words):
                # Prefer tags that are little more than the query itself.
                offer(tag, 6.0 if tag.startswith(phrase) else 5.0 - 0.3 * (len(_words(tag)) - len(words)))
            elif len(words) > 2 and hits >= len(words) - 1:
                offer(tag, 2.0)
            elif tag in long_holding:
                partial[tag] = math.log10(self.tags[tag][1] + 1) - 0.5 * len(_words(tag))
        alias = self.aliases.get(phrase)
        if alias in self.tags and allowed(alias):
            offer(alias, 8.0)
        if len(words) == 1:
            for name in _prefixed(self._index.alias_names, phrase):
                tag = self.aliases[name]
                if name != phrase and tag in self.tags and allowed(tag):
                    offer(tag, 3.0)

        if phrase not in self.tags and phrase not in self.aliases \
                and all(self.tags[tag][1] < _RARE for tag in scored):
            # Nothing in use holds every word ("reading book" is only in the name of a rare
            # character): the most common short tags that hold any one of them follow.
            for tag, score in partial.items():
                scored.setdefault(tag, score - 100)
        # Equal scores: the more used tag first, then by name, so results never depend on order.
        ranked = sorted(scored, key=lambda t: (-scored[t], -self.tags[t][1], t))[:max(1, min(limit, 30))]
        return [self._entry(tag) for tag in ranked]


def _read(path: Path, required: bool):
    if not path.is_file():
        if required:
            raise VocabularyError(f"vocabulary file not found: {path}")
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise VocabularyError(f"{path} is not valid JSON: {exc}") from None


@lru_cache(maxsize=4)
def load(vocab_dir: Path, name: str) -> Vocabulary:
    """Load `vocabularies/<name>/` once and keep it in memory."""
    if not name or any(c in name for c in "/\\.:"):
        raise VocabularyError(f"'{name}' is not a vocabulary name")
    root = vocab_dir / name
    data = _read(root / "tags.json", required=True)
    try:
        tags, created, retired, history = {}, {}, {}, defaultdict(list)
        for written, category, posts, made, *gone in data["tags"]:
            tag = normalize(written)
            tags[tag] = (_CATEGORIES.get(category, "general"), int(posts))
            created[tag] = made
            if gone:
                retired[tag] = gone[0]
        aliases = {}
        for alias, (tag, since, made, posts) in data["aliases"].items():
            alias, tag = normalize(alias), normalize(tag)
            if alias not in tags:   # an alias that is also a real tag must not shadow it
                aliases[alias] = tag
                history[alias].append(Renamed(tag, since, created=made, posts=posts))
        for alias, tag, since, until in data["past_aliases"]:
            history[normalize(alias)].append(Renamed(normalize(tag), since, until))
    except (KeyError, TypeError, ValueError) as exc:
        raise VocabularyError(f"{root / 'tags.json'} has an unexpected shape: {exc!r}") from None
    taxonomy = _read(root / "taxonomy.json", required=False) or {}
    info = _read(root / "info.json", required=False) or {}
    characters = _read(root / "characters.json", required=False) or {}
    # The taxonomy is made on its own, so it can name a tag as it was before the last refresh:
    # that kind belongs to the tag of today. A tag's own entry wins.
    kinds: dict[str, str] = {}
    for raw, meta in taxonomy.items():
        if not isinstance(meta, dict) or not meta.get("kind"):
            continue
        tag = normalize(raw)
        if tag in tags:
            kinds[tag] = meta["kind"]
        elif aliases.get(tag) in tags:
            kinds.setdefault(aliases[tag], meta["kind"])
    grouped = _read(root / "groups.json", required=False) or {}
    return Vocabulary(
        name=name, description=info.get("description", ""), tags=tags,
        aliases=aliases, history=dict(history), created=created, retired=retired, kinds=kinds,
        search_kinds=list(info.get("search_kinds", [])),
        characters={normalize(tag): data for tag, data in characters.items()
                    if isinstance(data, dict) and normalize(tag) in tags},
        groups=grouped.get("groups", []),
        explicit=set(grouped.get("explicit", [])),
        outside=[re.compile(p) for p in info.get("outside", [])],
        outside_reason=info.get("outside_reason", ""))


#: Where the bundled vocabularies live.
# Inside the package when installed from a wheel; the repository's data/ otherwise.
VOCAB_DIR = (Path(__file__).resolve().parent / "data" if (Path(__file__).resolve().parent / "data").is_dir() else Path(__file__).resolve().parents[2] / "data") / "vocabulary"
DEFAULT = "danbooru"


def default() -> Vocabulary:
    """The bundled Danbooru vocabulary."""
    return load(VOCAB_DIR, DEFAULT)
