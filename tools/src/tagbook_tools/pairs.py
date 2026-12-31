"""Pictures of two tags together, on one person.

Which pairs comes from `tagbook build`: the ones the page suggests, of the groups and with the posts
of [pairs] in tagbook/pictures.toml, listed in tagbook/tags.json under `with`. No tag has a comma in
its name, so a pair is called "a, b", in alphabetical order, everywhere a tag is.

Its line comes from the lines of both tags, and nothing is written for it. A line in sentences.txt
with the name of the pair takes its place: to correct it, or `-` for no picture.
"""
from __future__ import annotations

from collections.abc import Iterable, Iterator

from . import sentences

#: The frames that can be joined, from the closest to the widest.
FRAMES = "FUCB"
#: Of these, only one of the two can say what they are like.
ONCE = {"hair", "bangs", "beard", "top", "legs", "feet"}


def name(tags: Iterable[str]) -> str:
    return ", ".join(sorted(tags))


def suggested() -> Iterator[tuple[str, str]]:
    known = sentences.tags()
    return ((tag, other) for tag, facts in known.items() for other in facts.get("with", ()) if other in known)


def joined(a: dict[str, str], b: dict[str, str]) -> dict[str, str] | None:
    """The line of both, or None when they do not go in one picture."""
    return None if apart(a, b) else together(a, b)


def apart(a: dict[str, str], b: dict[str, str]) -> str | None:
    """Why two tags do not go in one picture, or None when they do."""
    for item in (a, b):
        if item["sentence"] == sentences.NONE:
            return f"{item['tag']} has no picture, with `-`"
        if item["sentence"].startswith(sentences.FAILED):
            return f"{item['tag']} could not be drawn, with `?`"
        if not item["who"].startswith("one"):
            return f"{item['tag']} is not of one person"
        if item["frame"] not in FRAMES:
            return f"{item['tag']} shows only a part, with the frame {item['frame']}"
        if item["background"] == "none":
            return f"{item['tag']} has a place of its own"
    if both := sentences.gives(a) & sentences.gives(b) & ONCE:
        return f"both say what the {' and the '.join(sorted(both))} is like"
    return sentences.problem(together(a, b))


def together(a: dict[str, str], b: dict[str, str]) -> dict[str, str]:
    both = (a, b)
    frame = max((item["frame"] for item in both), key=FRAMES.index)
    grounds = {item["background"] for item in both} - {"green"}
    ground = "green" if not grounds else "white" if frame in sentences.FLOOR else min(grounds)
    return {"tag": name(item["tag"] for item in both), "frame": frame,
            "gives": ", ".join(sorted(sentences.gives(a) | sentences.gives(b))) or sentences.NONE,
            "who": "one", "background": ground,
            "sentence": f"{sentences.kept(a['sentence']).removesuffix('.')}, and {sentences.kept(b['sentence'])}"}


def lines() -> Iterator[tuple[dict[str, str], tuple[dict[str, str], dict[str, str]]]]:
    """The line of each pair, with the ones of its tags. The most used come first."""
    of, known = {item["tag"]: item for item in sentences.read()}, sentences.tags()
    for tags in sorted(suggested(), key=lambda tags: (-min(known[tag]["posts"] for tag in tags), tags)):
        if all(tag in of for tag in tags) and (line := of.get(name(tags)) or joined(*(of[tag] for tag in tags))):
            if sentences.asks(line):
                yield line, tuple(of[tag] for tag in tags)
