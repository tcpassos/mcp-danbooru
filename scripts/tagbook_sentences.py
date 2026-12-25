"""The sentences that draw the Tagbook's pictures: one line a tag, for every person.

    uv run python scripts/tagbook_sentences.py missing --min-posts 1000 --limit 100
    uv run python scripts/tagbook_sentences.py add block.txt
    uv run python scripts/tagbook_sentences.py check
    uv run python scripts/tagbook_sentences.py prompt "holding sword" --person young-man

`missing` lists the tags of the Tagbook with no line yet, the most used first, with what they
mean. `add` checks a file of new or corrected lines and, when none is wrong, puts them in
tagbook/sentences.txt, which stays in alphabetical order. `prompt` shows what is sent to the model.

The people, their clothes and the words that ask for other clothes are in tagbook/pictures.toml.
How to write a line: .agents/skills/update-tagbook/references/writing-sentences.md
"""
from __future__ import annotations

import argparse
import json
import re
import string
import sys
import tomllib
from functools import cache
from pathlib import Path

from comfyui_models import Wrong

ROOT = Path(__file__).resolve().parents[1]
KEPT = ROOT / "tagbook"
SENTENCES, SETTINGS, TAGS = KEPT / "sentences.txt", KEPT / "pictures.toml", KEPT / "tags.json"

KEYS = ("tag", "frame", "gives", "who", "background", "sentence")
FRAMES = {"F": "portrait", "U": "upper body", "C": "cowboy shot", "B": "full body", "L": "lower body",
          "X": "close-up", "O": "no humans"}
PARTS = {"hair", "bangs", "beard", "eyes", "face", "top", "legs", "feet"}
KINDS = {"one", "two", "same", "group", "object"}
GROUNDS = {"green": "pure emerald green, like a film green screen",
           "blue": "pure bright blue, like a film blue screen"}
NONE = "-"

#: Slots: what a sentence can ask of the person, of two people, and to wear.
PRONOUNS = {"f": {"they": "she", "them": "her", "their": "her"}, "m": {"they": "he", "them": "him", "their": "his"}}
TOPS = {"sleeveless", "collared", "open_neck"}
PLACES = {"swim", "sleep", "sport", "warm", "formal"}
SELF = {"they", "them", "their", "hair_color", "short"} | TOPS | PLACES
PAIR = {"person", "other"} | {f"o_{slot}" for slot in ("they", "them", "their", *PLACES)}

# What only one person can be called or have.
FIXED = re.compile(r"\b(she|hers?|herself|he|his|him|himself|wom[ae]n|m[ae]n|girls?|boys?)\b", re.I)
LOWER = re.compile(r"\b(dress|gown|robe|kimono|swimsuit|skirt|leotard|bodysuit|jeans)\b", re.I)


@cache
def settings() -> dict:
    try:
        return tomllib.loads(SETTINGS.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise Wrong(f"{SETTINGS.name}: {exc}") from exc


def read(path: Path | None = None) -> list[dict[str, str]]:
    """The lines of a file, of sentences.txt when none is given."""
    path = path or SENTENCES
    found = []
    try:
        text = path.read_text(encoding="utf-8-sig")   # some editors begin a file with a mark
    except UnicodeDecodeError as exc:
        raise Wrong(f"{path.name} is not UTF-8: save it again as UTF-8") from exc
    for number, line in enumerate(text.splitlines(), 1):
        if line.strip() and not line.startswith("# "):
            # From the right: a tag can have the separator in its name ("| |").
            parts = [part.strip() for part in line.rsplit(" | ", len(KEYS) - 1)]
            if len(parts) != len(KEYS):
                raise Wrong(f"{path.name}:{number}: {len(parts)} parts, and it needs {len(KEYS)}: {line[:80]}")
            found.append(dict(zip(KEYS, parts, strict=True)))
    return found


def write(items: list[dict[str, str]]) -> None:
    head = next(line for line in SENTENCES.read_text(encoding="utf-8").splitlines() if line.startswith("# "))
    lines = [" | ".join(item[key] for key in KEYS) for item in sorted(items, key=lambda item: item["tag"])]
    SENTENCES.write_text("\n".join([head, *lines]) + "\n", encoding="utf-8", newline="\n")


def slots(item: dict[str, str]) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(item["sentence"]) if name is not None}


def gives(item: dict[str, str]) -> set[str]:
    return {part.strip() for part in item["gives"].split(",")} - {NONE}


@cache
def place_words() -> dict[str, re.Pattern]:
    return {place: re.compile(r"\b(" + "|".join(words) + r")\b", re.I)
            for place, words in settings()["places"].items() if place != "everyday" and words}


def problem(item: dict[str, str]) -> str | None:
    """What is wrong with a line, or None."""
    said, gone = item["sentence"], gives(item)
    kind, _, sex = item["who"].partition(":")
    if kind not in KINDS or sex not in ("", "f", "m"):
        return f"who cannot be {item['who']!r}"
    if said == NONE:
        return None
    try:
        asks = slots(item)
    except ValueError as exc:
        return f"the slots: {exc}"
    if item["frame"] not in FRAMES:
        return f"frame cannot be {item['frame']!r}"
    if item["background"] not in (*GROUNDS, "none"):
        return f"background cannot be {item['background']!r}"
    if gone - PARTS:
        return f"gives way cannot have {sorted(gone - PARTS)}"
    if asks - SELF - PAIR:
        return f"no such slot: {sorted(asks - SELF - PAIR)}"
    if (kind == "object") != (item["frame"] == "O"):
        return "the frame O and the who object go together"
    if not said.endswith(".") or said[0].isupper():
        return "the sentence goes on from the person: it begins with a small letter and ends with a period"
    if kind in ("object", "group"):
        return "slots without a person" if asks else None
    own = said.replace(item["tag"], "")
    if not sex and (found := FIXED.search(own)):
        return f"{found[0]!r} is not true of everyone: use a slot"
    if kind == "one" and asks & PAIR or kind != "one" and not {"person", "other"} <= asks:
        return "a picture of two needs {person} and {other}, and one of one cannot have them"
    if asks & (TOPS | PLACES) and "top" not in gone:
        return "two tops: `top` has to give way"
    if (asks & {"short"} or asks & (PLACES - {"warm"}) and item["frame"] in "UCB") and "legs" not in gone:
        return "two pairs of trousers: `legs` has to give way"
    if kind == "one":
        if item["frame"] in "UCB" and "legs" not in gone and (found := LOWER.search(own)):
            return f"{found[0]!r} over the trousers: `legs` has to give way"
        for part in ("hair", "bangs"):   # one of the six is bald and three have no bangs
            if part not in gone and re.search(rf"\b{part}\b", own):
                return f"not everyone has {part}: it has to give way, and the sentence says what it is like"
    return out_of_place(item, own)


def out_of_place(item: dict[str, str], own: str) -> str | None:
    """Everyday clothes where nobody would wear them."""
    if item["frame"] not in "FUCB" or item["tag"] in settings()["places"]["everyday"]:
        return None
    if item["who"].startswith("one"):
        dressed = "top" in gives(item)
    else:   # "in sports clothes" is of both
        dressed = any({place, f"o_{place}"} <= slots(item) for place in PLACES) or "clothes" in own
    for place, words in place_words().items():
        if not dressed and (found := words.search(f"{item['tag']} {own}")):
            wear = f"{{{place}}}" + ("" if item["who"].startswith("one") else f" and {{o_{place}}}")
            return (f"{found[0]!r} in everyday clothes: wear {wear}, say what is worn, or list the tag "
                    f"under `everyday` in {SETTINGS.name}")
    return None


def problems(items: list[dict[str, str]]) -> list[str]:
    seen, found = set(), []
    for item in items:
        if item["tag"] in seen:
            found.append(f"{item['tag']}: two lines")
        seen.add(item["tag"])
        if what := problem(item):
            found.append(f"{item['tag']}: {what}")
    return found


# --------------------------------------------------------------------------- the prompt

def listed(each: list[str]) -> str:
    return ", ".join(each[:-1]) + " and " + each[-1] if len(each) > 1 else "".join(each)


def capital(text: str) -> str:
    return text[0].upper() + text[1:]


def person(name: str) -> dict:
    found = settings()["people"].get(name)
    if found is None:
        raise Wrong(f"nobody is called {name!r}: {', '.join(settings()['people'])}")
    return found | PRONOUNS[found["sex"]]


def described(who: dict, gone: set[str], frame: str) -> str:
    look = [who[part] for part in ("hair", "bangs", "beard", "eyes", "face") if part not in gone and part in who]
    wear = listed([who[part] for part, frames in (("top", "FUCB"), ("legs", "UCBL"), ("feet", "BL"))
                   if part not in gone and frame in frames])
    only = f", only {who['their']} legs and feet in the picture" if frame == "L" else ""
    return who["who"] + only + (" with " + ", ".join(look) if look and frame not in "LX" else "") + (
        f", wearing {wear}" if wear else "")


def prompt(item: dict[str, str], name: str, ground: str | None = None) -> str:
    """What is sent to the model for a line and a person. `ground` takes the place of the line's background."""
    who, kind, frame, gone = person(name), item["who"].partition(":")[0], item["frame"], gives(item)
    beside = person(who["same" if kind == "same" else "other"])
    fill = {**who, "person": who["noun"], "other": beside["noun"],
            **{slot: beside[slot[2:]] for slot in PAIR if slot.startswith("o_")}}
    said = item["sentence"].format(**fill)
    looks = [who[tag] for tag, part in (("hair_tag", "hair"), ("beard_tag", "beard"))
             if tag in who and part not in gone and frame not in "LX"]
    tags = {"one": ", ".join([who["tags"], *looks]), "two": "1girl, 1boy, adult",
            "same": ("2girls" if who["sex"] == "f" else "2boys") + ", adult",
            "group": "multiple others, adult", "object": ""}[kind]
    if kind == "one":
        body = f"{described(who, gone, frame)}, {said}"
    elif kind in ("two", "same"):
        # The clothes of the other person only give way when the sentence says what they are.
        others = gone if any(f"o_{place}" in slots(item) for place in PLACES) else set()
        body = (f"{said} {capital(who['noun'])} is {described(who, gone, frame)}. "
                f"{capital(beside['noun'])} is {described(beside, others, frame)}.")
    else:
        body = said
    ground = ground or item["background"]
    flat = f"simple background, {ground} background" if ground in GROUNDS else ""
    first = ", ".join(part for part in (settings()["model"]["quality"], tags, item["tag"], FRAMES[frame], flat) if part)
    return f"{first}\n\n{capital(body)}" + (
        f" The whole background is one flat, saturated, {GROUNDS[ground]}.\n\n"
        f"flat background, {ground} screen, {FRAMES[frame]}" if flat else "")


# --------------------------------------------------------------------------- what is missing

@cache
def tags() -> dict[str, dict]:
    """The tags of the Tagbook, as scripts/build_tagbook.py left them."""
    return json.loads(TAGS.read_text(encoding="utf-8"))


def meaning(tag: str) -> str:
    from mcp_danbooru import tag_search
    return _meanings().get(tag) or tag_search.describe(tag) or ""


@cache
def _meanings() -> dict[str, str]:
    return json.loads((KEPT / "meanings.json").read_text(encoding="utf-8"))


def missing(min_posts: int) -> list[str]:
    """The tags with no line, the most used first. The sexual ones get no picture and need none."""
    have, known = {item["tag"] for item in read()}, tags()
    return sorted((tag for tag, facts in known.items()
                   if tag not in have and not facts.get("sexual") and facts["posts"] >= min_posts),
                  key=lambda tag: (-known[tag]["posts"], tag))


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")   # the console of Windows has another one
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    what = parser.add_subparsers(dest="what", required=True)
    lack = what.add_parser("missing", help="the tags with no line yet")
    lack.add_argument("--min-posts", type=int, default=1000)
    lack.add_argument("--limit", type=int, default=100)
    adding = what.add_parser("add", help="put the lines of a file in sentences.txt")
    adding.add_argument("file", type=Path)
    what.add_parser("check", help="what is wrong in sentences.txt")
    show = what.add_parser("prompt", help="what is sent to the model")
    show.add_argument("tag")
    show.add_argument("--person", default="young-woman")
    args = parser.parse_args(argv)
    try:
        return {"missing": _missing, "add": _add, "check": _check, "prompt": _prompt}[args.what](args)
    except (Wrong, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def _missing(args) -> int:
    found = missing(args.min_posts)
    print(f"# {len(found)} tags with {args.min_posts} posts or more have no line; here are {min(args.limit, len(found))}")
    print("# tag | posts | group | who has it (f, m or both) | what it means")
    for tag in found[:args.limit]:
        facts = tags()[tag]
        print(" | ".join([tag, str(facts["posts"]), facts["group"], facts.get("who", "both"), meaning(tag)[:300]]))
    return 0


def _add(args) -> int:
    new = read(args.file)
    if not new:
        raise Wrong(f"{args.file} has no lines")
    known = tags()
    wrong = problems(new) + [f"{item['tag']}: not a tag of the Tagbook" for item in new if item["tag"] not in known]
    wrong += [f"{item['tag']}: filed as sexual, so it gets no picture and needs no line" for item in new
              if known.get(item["tag"], {}).get("sexual") and item["sentence"] != NONE]
    if wrong:
        print("\n".join(wrong))
        print(f"nothing was added: {len(wrong)} wrong of {len(new)} lines")
        return 1
    kept = {item["tag"]: item for item in read()}
    changed = sum(item["tag"] in kept for item in new)
    write(list((kept | {item["tag"]: item for item in new}).values()))
    print(f"{len(new) - changed} lines added, {changed} replaced")
    return 0


def _check(args) -> int:
    items = read()
    wrong = problems(items)
    if [item["tag"] for item in items] != sorted(item["tag"] for item in items):
        wrong.append("the lines are not in alphabetical order: `add` puts them in order")
    print("\n".join([*wrong, f"{len(items)} lines, {len(wrong)} wrong, "
                     f"{sum(item['sentence'] == NONE for item in items)} with no picture"]))
    return bool(wrong)


def _prompt(args) -> int:
    item = next((item for item in read() if item["tag"] == args.tag), None)
    if item is None or item["sentence"] == NONE:
        raise Wrong(f"{args.tag!r} has no sentence")
    print(prompt(item, args.person))
    return 0


if __name__ == "__main__":
    sys.exit(main())
