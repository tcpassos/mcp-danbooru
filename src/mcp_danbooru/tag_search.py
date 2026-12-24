"""Search the Danbooru general tags by meaning.

Turns a natural-language concept ("camera angled low, looking up at her") into
native Danbooru tags ("from below", ...) so an image-prompt agent can use the
model's trained vocabulary instead of weak free-text.

Three signals are added up for every tag:

- words: BM25 over the tag's name, its Danbooru aliases and the start of its wiki
  description. This is what finds `kabedon` for "pinning someone against the wall".
- meaning: cosine similarity of the concept to the precomputed embedding of the
  description (data/tag_vocab/), which handles paraphrase ("god rays" -> light rays).
  Runtime is fastembed (onnx all-MiniLM-L6-v2, no torch) and only embeds the query.
- posts: a tag the model saw often is one it draws reliably, so it wins a close call.

A tag, or an alias of one, that the concept says word for word gets a lift, and one that
is the whole concept comes first.

Regenerate the data with scripts/build_tag_vocab.py, and measure a change with
scripts/eval_tag_vocab.py.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np

try:
    from mcp_danbooru import vocab
except ImportError:
    import vocab  # type: ignore[no-redef]  # run as a script: python server.py

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
MIN_COUNT = 200  # drop tags the model barely saw

# Inside the package when installed from a wheel; the repository's data/ otherwise.
_ART_DIR = (Path(__file__).resolve().parent / "data" if (Path(__file__).resolve().parent / "data").is_dir() else Path(__file__).resolve().parents[2] / "data") / "tag_vocab"
EMB_PATH = _ART_DIR / "embeddings.npy"
META_PATH = _ART_DIR / "meta.json"
DESC_PATH = _ART_DIR / "descriptions.json"

# Weights of the three signals; similarity itself has weight 1.
W_WORDS = 0.6
W_POSTS = 0.4
#: Added for a tag or alias said word for word, per word of it up to three.
W_PHRASE = 0.25
#: Added for a tag filed under the kind that was asked for, over one filed under none.
W_KIND = 0.2
# BM25's usual constants.
_K1, _B = 1.2, 0.6

_WORD = re.compile(r"[a-z0-9']+")
#: Words that say nothing about which tag is meant. "own" and "another's" are how
#: Danbooru tells whose hand it is, and nobody asks in those words.
_STOP = frozenset(
    "a an the of in on at to with and or her his she he they them their it its is are be "
    "for from by as into someone something person people character characters who when own "
    "another another's one that this while about".split())


#: What a sentence puts between the words of a tag: "hands on her hips".
_FILLERS = frozenset("a an the her his their its my your own".split())
#: Punctuation that ends a word of a sentence, and not the one in `:3` or `> <`.
_ENDING = re.compile(r"(?<=[a-z0-9)])[.,;:!?]+$")


def lex_norm(t: str) -> str:
    """Lexical-match normalization: underscores AND hyphens -> spaces, lowercase."""
    return (t or "").strip().lower().replace("_", " ").replace("-", " ")


def _stem(word: str) -> str:
    """Just enough to make "crossed", "crossing" and "crosses" one word."""
    word = word.removesuffix("'s")
    for ending in ("ing", "ed", "es", "s", "ly"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            word = word.removesuffix(ending)
            if len(word) > 3 and word[-1] == word[-2] and word[-1] not in "sl":
                word = word[:-1]
            break
    return word[:-1] if word.endswith("e") and len(word) > 3 else word


def _terms(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(lex_norm(text)) if w not in _STOP]


@dataclass
class _Index:
    """The tags and everything a search reads about them, one position per tag."""

    tags: list[str]  # spaced
    counts: list[int]
    descriptions: list[str]
    vectors: np.ndarray  # rows are L2-normalized
    popularity: np.ndarray
    #: term -> (tag positions, how often each says it)
    postings: dict[str, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)
    #: BM25's length normalization
    length: np.ndarray = field(default_factory=lambda: np.zeros(0))
    #: names of a tag as said in a sentence -> its position
    phrases: dict[str, int] = field(default_factory=dict)


_index: _Index | None = None
_model = None


def _build(meta: list[dict], descriptions: dict[str, str], vectors: np.ndarray,
           aliases: dict[str, str]) -> _Index:
    counts = [int(m["count"]) for m in meta]
    names = [m["tag"].replace("_", " ") for m in meta]
    top = math.log10(max(counts, default=0) + 1) or 1.0
    index = _Index(
        tags=names, counts=counts, descriptions=[descriptions.get(m["tag"], "") for m in meta],
        vectors=vectors, popularity=np.log10(np.asarray(counts, dtype=np.float32) + 1) / top)
    position = {name: i for i, name in enumerate(names)}
    other_names: dict[int, list[str]] = defaultdict(list)
    for alias, tag in aliases.items():
        if tag in position:
            other_names[position[tag]].append(alias)
    postings: dict[str, tuple[list[int], list[int]]] = defaultdict(lambda: ([], []))
    lengths = np.zeros(len(names), dtype=np.float32)
    for i, name in enumerate(names):
        own, described = _terms(name), _terms(index.descriptions[i])
        # An alias counts once per term, however many aliases repeat it.
        alias_terms = {term for alias in other_names[i] for term in _terms(alias)}
        said = Counter(own) + Counter(alias_terms) + Counter(described)
        for term, times in said.items():
            where, often = postings[term]
            where.append(i)
            often.append(times)
        lengths[i] = len(own) / 2 + len(described)
        for phrase in (name, *other_names[i]):
            phrase = lex_norm(phrase)
            # A tag's own name is never taken over by another tag's alias.
            if phrase and (phrase not in index.phrases or phrase == lex_norm(name)):
                index.phrases[phrase] = i
    index.postings = {term: (np.asarray(where), np.asarray(often, dtype=np.float32))
                      for term, (where, often) in postings.items()}
    index.length = _K1 * (1 - _B + _B * lengths / (float(lengths.mean()) or 1.0))
    return index


@lru_cache(maxsize=1)
def _descriptions() -> dict[str, str]:
    return json.loads(DESC_PATH.read_text(encoding="utf-8"))


def describe(tag: str) -> str:
    """What the wiki says a tag means, or an empty string. It also knows the rarer tags of
    the tag groups, which the search leaves out."""
    return _descriptions().get(tag.replace(" ", "_"), "")


def _load_artifact() -> _Index:
    global _index
    if _index is None:
        for path in (EMB_PATH, META_PATH, DESC_PATH):
            if not path.exists():
                raise FileNotFoundError(f"{path.name} is missing under {_ART_DIR}. "
                                        "Build it with: python scripts/build_tag_vocab.py")
        _index = _build(
            json.loads(META_PATH.read_text(encoding="utf-8")),
            _descriptions(),
            np.load(EMB_PATH).astype(np.float32), vocab.default().aliases)
    return _index


def _embed_query(text: str) -> np.ndarray:
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        _model = TextEmbedding(model_name=MODEL_NAME)
    v = np.asarray(next(iter(_model.embed([text]))), dtype=np.float32)
    n = float(np.linalg.norm(v))
    return v / n if n else v


def warm() -> None:
    """Eagerly load the artifact + embedding model in the calling (main) thread.

    Call this at server startup, BEFORE the async MCP stdio loop starts. Loading
    onnxruntime lazily inside an async tool handler crashes the stdio server
    (native crash, no traceback); warming up front avoids it.
    """
    _load_artifact()
    _embed_query("warmup")


def _by_words(index: _Index, concept: str) -> np.ndarray:
    """BM25 of every tag for the concept, scaled so the best tag has 1."""
    scores = np.zeros(len(index.tags), dtype=np.float32)
    for term in set(_terms(concept)):
        found = index.postings.get(term)
        if found is None:
            continue
        where, often = found
        rarity = math.log(1 + (len(index.tags) - len(where) + 0.5) / (len(where) + 0.5))
        scores[where] += rarity * often * (_K1 + 1) / (often + index.length[where])
    best = float(scores.max(initial=0.0))
    return scores / best if best else scores


def _said(index: _Index, concept: str) -> dict[int, int]:
    """The tags the concept names word for word -> how many words of it they cover."""
    words = [_ENDING.sub("", word) for word in lex_norm(concept).split()]
    found: dict[int, int] = {}
    for said in (words, [word for word in words if word not in _FILLERS]):
        for start in range(len(said)):
            for size in range(1, min(6, len(said) - start) + 1):
                tag = index.phrases.get(" ".join(said[start:start + size]))
                if tag is not None and size > found.get(tag, 0):
                    found[tag] = size
    return found


def _named(index: _Index, concept: str) -> int | None:
    """The tag whose name, or alias, is the whole concept."""
    phrase = " ".join(lex_norm(concept).split())
    return index.phrases.get(phrase, index.phrases.get(_ENDING.sub("", phrase)))


def lookup(concept: str, k: int = 8, kind: str | None = None) -> list[dict]:
    """Up to `k` tags for `concept`, best first: `tag`, `posts`, `description` and, where
    the taxonomy knows it, `kind`. `kind` leaves out the tags known to be of another one
    and lifts those of that one. Most tags are filed under none, some of them good answers
    (`hands on own hips`), so these stay."""
    index = _load_artifact()
    if not concept.strip() or k < 1:
        return []
    scores = (index.vectors @ _embed_query(concept) + W_WORDS * _by_words(index, concept)
              + W_POSTS * index.popularity)
    for i, words in _said(index, concept).items():
        scores[i] += W_PHRASE * min(words, 3)
    named = _named(index, concept)
    if named is not None:
        scores[named] = np.inf
    kinds = vocab.default().kinds
    if kind:
        scores += np.fromiter((W_KIND * (kinds.get(tag) == kind) for tag in index.tags),
                              dtype=np.float32, count=len(index.tags))
    found: list[dict] = []
    for i in np.argsort(-scores, kind="stable"):
        tag = index.tags[i]
        of_kind = kinds.get(tag)
        if kind and of_kind and kind != of_kind:
            continue
        entry = {"tag": tag, "posts": index.counts[i], "description": index.descriptions[i]}
        if of_kind:
            entry["kind"] = of_kind
        found.append(entry)
        if len(found) == k:
            break
    return found


def search(concept: str, k: int = 8, kind: str | None = None) -> list[str]:
    """The names alone of what `lookup` finds."""
    return [entry["tag"] for entry in lookup(concept, k, kind)]
