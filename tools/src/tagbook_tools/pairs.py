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
    both = (a, b)
    if any(item["sentence"] == sentences.NONE or not item["who"].startswith("one") or item["frame"] not in FRAMES
           or item["background"] == "none" for item in both) or sentences.gives(a) & sentences.gives(b) & ONCE:
        return None
    frame = max((item["frame"] for item in both), key=FRAMES.index)
    grounds = {item["background"] for item in both} - {"green"}
    ground = "green" if not grounds else "white" if frame in sentences.FLOOR else min(grounds)
    line = {"tag": name(item["tag"] for item in both), "frame": frame,
            "gives": ", ".join(sorted(sentences.gives(a) | sentences.gives(b))) or sentences.NONE,
            "who": "one", "background": ground,
            "sentence": f"{a['sentence'].removesuffix('.')}, and {b['sentence']}"}
    return None if sentences.problem(line) else line


def lines() -> Iterator[tuple[dict[str, str], tuple[dict[str, str], dict[str, str]]]]:
    """The line of each pair, with the ones of its tags. The most used come first."""
    of, known = {item["tag"]: item for item in sentences.read()}, sentences.tags()
    for tags in sorted(suggested(), key=lambda tags: (-min(known[tag]["posts"] for tag in tags), tags)):
        if all(tag in of for tag in tags) and (line := of.get(name(tags)) or joined(*(of[tag] for tag in tags))):
            if line["sentence"] != sentences.NONE:
                yield line, tuple(of[tag] for tag in tags)
