"""The sentences that draw the Tagbook's pictures: one line a tag, for every person.

`missing` lists the tags of the Tagbook with no line yet, the most used first, with what they mean.
`look` is for a tag whose meaning does not say what it looks like: it asks Danbooru for posts that
have it, and leaves a sheet of them in build/look/. `add` checks a file of new or corrected lines
and, when none is wrong, puts them in tagbook/sentences.txt, which stays in alphabetical order.
`remove` takes the `-` off tags and pairs. `fail` marks a sentence with `? `, so the picture is not
drawn and the sentence stays; `retry` takes that mark off. `tagbook show` lists them, in the format
of `add`. `prompt` shows what is sent to the model.

The people, their clothes and the words that ask for other clothes are in tagbook/pictures.toml.
How to write a line: .agents/skills/update-tagbook/references/writing-sentences.md
"""
from __future__ import annotations

import codecs
import io
import json
import re
import string
import time
import tomllib
from functools import cache
from pathlib import Path

from .errors import Wrong
from .paths import BUILD, KEPT, SETTINGS

SENTENCES, TAGS = KEPT / "sentences.txt", KEPT / "tags.json"

KEYS = ("tag", "frame", "gives", "who", "background", "sentence")
FRAMES = {"F": "portrait", "U": "upper body", "C": "cowboy shot", "B": "full body", "L": "lower body",
          "X": "close-up", "O": "no humans"}
#: The usual look of the pictures, which gives way to the one of `[cartoon]` in pictures.toml.
STYLE = "style"
PARTS = {"hair", "bangs", "beard", "eyes", "face", "top", "legs", "feet", STYLE}
KINDS = {"one", "two", "same", "pov", "group", "object"}
GROUNDS = {"green": "saturated, pure emerald green, like a film green screen",
           "blue": "saturated, pure bright blue, like a film blue screen",
           "white": "pure white"}
#: The grounds that are cut off.
CUT = {"green", "blue"}
#: The frames that show the floor, with the shadow of the person on it.
FLOOR = {"B", "L"}
NONE = "-"
#: A picture that stayed wrong: the sentence is kept after this, and `draw` does not ask for it.
FAILED = "? "
#: Said in a sentence of two, both lose the everyday clothes.
UNDRESSED = re.compile(r"\b(nude|naked|no clothes)\b", re.I)

#: Slots: what a sentence can ask of the person, of two people, and to wear.
PRONOUNS = {"f": {"they": "she", "them": "her", "their": "her"}, "m": {"they": "he", "them": "him", "their": "his"}}
TOPS = {"sleeveless", "collared", "open_neck"}
PLACES = {"swim", "sleep", "sport", "warm", "formal"}
SELF = {"they", "them", "their", "hair_color", "short"} | TOPS | PLACES
PAIR = {"person", "other"} | {f"o_{slot}" for slot in ("they", "them", "their", *PLACES)}

# What only one person can be called or have.
SEXES = {"f", "m"}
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
        # Some editors begin a file with a mark, and the `>` of Windows PowerShell writes UTF-16, with its own.
        data = path.read_bytes()
        text = data.decode("utf-16" if data[:2] in (codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE) else "utf-8-sig")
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
    return {name for _, name, _, _ in string.Formatter().parse(kept(item["sentence"])) if name is not None}


def limits(item: dict[str, str]) -> set[str]:
    """Who alone can have the tag: a sex, or people by their names. Empty for everyone."""
    return {part.strip() for part in item["who"].partition(":")[2].split(",")} - {""}


def fits(item: dict[str, str], name: str, seen: str | None = None) -> bool:
    """Whether this person can be drawn with the tag. `seen` is the only sex the posts show it on."""
    return bool((limits(item) or {seen or person(name)["sex"]}) & {name, person(name)["sex"]})


def gives(item: dict[str, str]) -> set[str]:
    return {part.strip() for part in item["gives"].split(",")} - {NONE}


def kept(said: str) -> str:
    """The sentence itself, without the mark of a picture that could not be drawn."""
    return said[len(FAILED):] if said.startswith(FAILED) else said


def asks(item: dict[str, str]) -> bool:
    """Whether a line asks for a picture: it has a sentence, and that sentence is not marked failed."""
    return item["sentence"] != NONE and not item["sentence"].startswith(FAILED)


@cache
def place_words() -> dict[str, re.Pattern]:
    return {place: re.compile(r"\b(" + "|".join(words) + r")\b", re.I)
            for place, words in settings()["places"].items() if place != "everyday" and words}


def problem(item: dict[str, str]) -> str | None:
    """What is wrong with a line, or None."""
    said, gone = item["sentence"], gives(item)
    kind, only = item["who"].partition(":")[0], limits(item)
    if kind not in KINDS or only - SEXES - set(settings()["people"]) or only and kind != "one":
        return f"who cannot be {item['who']!r}"
    if said == NONE:
        return None
    if said.startswith("?"):
        rest = kept(said)
        if not said.startswith(FAILED) or rest in ("", NONE) or rest.startswith("?"):
            return "a picture that could not be drawn keeps its sentence after `? `"
        return problem({**item, "sentence": rest})
    try:
        asks = slots(item)
    except ValueError as exc:
        return f"the slots: {exc}"
    if item["frame"] not in FRAMES:
        return f"frame cannot be {item['frame']!r}"
    if item["background"] not in (*GROUNDS, "none"):
        return f"background cannot be {item['background']!r}"
    if item["background"] == "blue" and item["frame"] in FLOOR:
        return "a shadow on a blue floor has the color of clothes, and they are cut off with it: use white"
    if gone - PARTS:
        return f"gives way cannot have {sorted(gone - PARTS)}"
    if STYLE in gone and (kind != "one" or sexual(item)):
        return "`style` only gives way in a picture of one person that is not sexual"
    if asks - SELF - PAIR:
        return f"no such slot: {sorted(asks - SELF - PAIR)}"
    if (kind == "object") != (item["frame"] == "O"):
        return "the frame O and the who object go together"
    if not said.endswith(".") or said[0].isupper():
        return "the sentence goes on from the person: it begins with a small letter and ends with a period"
    if kind in ("object", "group"):
        return "slots without a person" if asks else None
    own = said
    for tag in item["tag"].split(", "):   # two, in the line of a pair
        own = own.replace(tag, "")
    if len({person(name)["sex"] if name not in SEXES else name for name in only}) != 1 and (
            found := FIXED.search(own)):
        return f"{found[0]!r} is not true of everyone: use a slot"
    if kind in ("one", "pov") and asks & PAIR or kind not in ("one", "pov") and not {"person", "other"} <= asks:
        return "a picture of two needs {person} and {other}, and one of one cannot have them"
    if asks & (TOPS | PLACES) and "top" not in gone:
        return "two tops: `top` has to give way"
    if (asks & {"short"} or asks & (PLACES - {"warm"}) and item["frame"] in "UCB") and "legs" not in gone:
        return "two pairs of trousers: `legs` has to give way"
    if kind in ("one", "pov"):
        if item["frame"] in "UCB" and "legs" not in gone and (found := LOWER.search(own)):
            return f"{found[0]!r} over the trousers: `legs` has to give way"
        for part in ("hair", "bangs"):   # one of the six is bald and three have no bangs
            if part not in gone and re.search(rf"\b{part}\b", own):
                return f"not everyone has {part}: it has to give way, and the sentence says what it is like"
    return out_of_place(item, own)


def out_of_place(item: dict[str, str], own: str) -> str | None:
    """Everyday clothes where nobody would wear them."""
    if item["frame"] not in "FUCB" or set(item["tag"].split(", ")) & set(settings()["places"]["everyday"]):
        return None
    if item["who"].startswith("one") or item["who"] == "pov":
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


def sexual(item: dict[str, str]) -> bool:
    """Whether the picture is of a sexual tag. A pair is sexual when either of its tags is."""
    known = tags()
    names = item["tag"].split(", ")
    said = kept(item["sentence"]).lower()
    return any(
        known.get(name, {}).get("sexual")
        or "ohogao" in name
        or "penis" in name
        or "testicle" in name
        for name in names
    ) or bool(re.search(r"\b(penis|nude|naked|sex)\b", said))


def quality(item: dict[str, str]) -> str:
    """The quality tags of the prompt. Sexual pictures ask for `explicit`, not `safe`."""
    said = settings()["cartoon" if STYLE in gives(item) else "model"]["quality"]
    return re.sub(r"\bsafe\b", "explicit", said) if sexual(item) else said


def prompt(item: dict[str, str], name: str, ground: str | None = None) -> str:
    """What is sent to the model for a line and a person. `ground` takes the place of the line's background."""
    who, kind, frame, gone = person(name), item["who"].partition(":")[0], item["frame"], gives(item)
    beside = person(who["same" if kind == "same" else "other"])
    fill = {**who, "person": who["noun"], "other": beside["noun"],
            **{slot: beside[slot[2:]] for slot in PAIR if slot.startswith("o_")}}
    said = kept(item["sentence"]).format(**fill)
    looks = [who[tag] for tag, part in (("hair_tag", "hair"), ("beard_tag", "beard"))
             if tag in who and part not in gone and frame not in "LX"]
    tags = {"one": ", ".join([who["tags"], *looks]), "two": "1girl, 1boy, adult",
            "same": ("2girls" if who["sex"] == "f" else "2boys") + ", adult",
            "pov": ", ".join([who["tags"], *looks, "pov"]),
            "group": "multiple others, adult", "object": ""}[kind]
    if kind in ("one", "pov"):
        body = f"{described(who | who['cartoon'] if STYLE in gone else who, gone, frame)}, {said}"
    elif kind in ("two", "same"):
        # The clothes of the other person only give way when the sentence says what they are.
        others = gone if any(f"o_{place}" in slots(item) for place in PLACES) or UNDRESSED.search(said) else set()
        body = (f"{said} {capital(who['noun'])} is {described(who, gone, frame)}. "
                f"{capital(beside['noun'])} is {described(beside, others, frame)}.")
    else:
        body = said
    ground = ground or item["background"]
    flat = f"simple background, {ground} background" if ground in GROUNDS else ""
    style = settings()["cartoon"]["tags"] if STYLE in gone else ""
    first = ", ".join(part for part in (quality(item), tags, item["tag"], style, FRAMES[frame], flat) if part)
    return f"{first}\n\n{capital(body)}" + (
        f" The whole background is one flat, {GROUNDS[ground]}.\n\n"
        f"flat background, {ground} {'screen' if ground in CUT else 'background'}, {FRAMES[frame]}" if flat else "")


# --------------------------------------------------------------------------- what is missing

@cache
def tags() -> dict[str, dict]:
    """The tags of the Tagbook, as `tagbook build` left them."""
    return json.loads(TAGS.read_text(encoding="utf-8"))


def meaning(tag: str) -> str:
    from mcp_danbooru import tag_search
    return _meanings().get(tag) or tag_search.describe(tag) or ""


@cache
def _meanings() -> dict[str, str]:
    return json.loads((KEPT / "meanings.json").read_text(encoding="utf-8"))


def missing(min_posts: int) -> list[str]:
    """The tags with no line, the most used first."""
    have, known = {item["tag"] for item in read()}, tags()
    return sorted((tag for tag, facts in known.items()
                   if tag not in have and facts["posts"] >= min_posts),
                  key=lambda tag: (-known[tag]["posts"], tag))


# --------------------------------------------------------------------------- what a tag looks like

DANBOORU = "https://danbooru.donmai.us"
AGENT = "mcp-danbooru-tagbook/1.0 (+https://github.com/tcpassos/mcp-danbooru)"
LOOKED = BUILD / "look"
DELAY = 1.0   # seconds between requests: polite to a public site


def beside(tag: str, limit: int = 12) -> list[str]:
    """The tags that go with this one more than with others."""
    from mcp_danbooru.related_tags import CooccurrenceIndex
    known = tags()
    found = [(name.replace("_", " "), posts) for name, posts in CooccurrenceIndex().related(tag.replace(" ", "_"))]
    found = [(name, posts) for name, posts in found if name in known]
    enough = max((posts for _, posts in found), default=0) * .05
    found = [(posts / max(known[name]["posts"], 1), name) for name, posts in found if posts >= enough]
    return [name for _, name in sorted(found, reverse=True)[:limit]]


def thumbnail(post: dict) -> str | None:
    """The address of its small picture; a deleted or hidden post has none."""
    return next((one["url"] for one in (post.get("media_asset") or {}).get("variants") or []
                 if one["type"] == "360x360"), None)


def posts_of(client, tag: str, count: int) -> list[dict]:
    """The best liked posts that have it, one of each artist, those of a single person first."""
    query = {"limit": "100", "only": "id,tag_string,tag_string_artist,media_asset"}
    search = tag.replace(' ', '_')
    answer = client.get("/posts.json", params=query | {"tags": f"{search} order:score"})
    if answer.status_code == 500:   # too many posts to put in order: the newest ones
        time.sleep(DELAY)
        answer = client.get("/posts.json", params=query | {"tags": search})
    if answer.status_code != 200:
        raise Wrong(f"Danbooru answered HTTP {answer.status_code}"
                    + (": it often turns away cloud servers" if answer.status_code in (403, 503) else ""))
    found = [post for post in answer.json()
             if thumbnail(post)]
    found.sort(key=lambda post: "solo" not in post["tag_string"].split())
    artists, chosen = set(), []
    for post in found:
        if (artist := post["tag_string_artist"] or post["id"]) not in artists:
            artists.add(artist)
            chosen.append(post)
    return chosen[:count]


def look_sheet(client, tag: str, posts: list[dict]) -> Path:
    from PIL import Image, ImageDraw, ImageFont

    side, across = 360, 3
    sheet = Image.new("RGB", (side * across, (side + 24) * -(-len(posts) // across)), "#e9e6df")
    write, font = ImageDraw.Draw(sheet), ImageFont.load_default(14)
    for i, post in enumerate(posts):
        time.sleep(DELAY)
        answer = client.get(thumbnail(post))
        answer.raise_for_status()
        picture = Image.open(io.BytesIO(answer.content)).convert("RGB")
        picture.thumbnail((side - 8, side - 8))
        x, y = i % across * side, i // across * (side + 24)
        sheet.paste(picture, (x + (side - picture.width) // 2, y + (side - picture.height) // 2))
        write.text((x + 6, y + side + 2), f"post {post['id']}", "#222", font)
    LOOKED.mkdir(parents=True, exist_ok=True)
    file = LOOKED / f"{re.sub(r'[^a-z0-9]+', '-', tag.lower()).strip('-') or 'tag'}-{posts[0]['id']}.jpg"
    sheet.save(file, quality=88)
    return file


# --------------------------------------------------------------------------- commands

def show_missing(args) -> int:
    found = missing(args.min_posts)
    print(f"# {len(found)} tags with {args.min_posts} posts or more have no line; here are {min(args.limit, len(found))}")
    print("# tag | posts | group | who has it (f, m or both) | what it means")
    for tag in found[:args.limit]:
        facts = tags()[tag]
        print(" | ".join([tag, str(facts["posts"]), facts["group"], facts.get("who", "both"), meaning(tag)[:300]]))
    return 0


def look(args) -> int:
    import httpx

    tag = args.tag.replace("_", " ").strip().lower()
    if tag not in tags():
        raise Wrong(f"{tag!r} is not a tag of the Tagbook")
    print(f"meaning: {meaning(tag) or 'none'}")
    print(f"often with: {', '.join(beside(tag)) or 'nothing known'}")
    try:
        with httpx.Client(base_url=DANBOORU, headers={"User-Agent": AGENT}, timeout=30) as client:
            posts = posts_of(client, tag, args.posts)
            if not posts:
                print("sheet: none, there is no post of it to show")
                return 0
            for post in posts:
                print(f"post: {DANBOORU}/posts/{post['id']}")
            print(f"sheet: {look_sheet(client, tag, posts)}")
    except (httpx.HTTPError, OSError, ValueError) as exc:   # the last two: a broken picture or answer
        raise Wrong(f"could not get it from Danbooru: {exc}") from exc
    return 0


def add(args) -> int:
    new = read(args.file)
    if not new:
        raise Wrong(f"{args.file} has no lines")
    from . import pairs

    known = tags() | {pairs.name(each): {} for each in pairs.suggested()}
    wrong = problems(new) + [f"{item['tag']}: not a tag of the Tagbook" for item in new if item["tag"] not in known]
    if wrong:
        print("\n".join(wrong))
        print(f"nothing was added: {len(wrong)} wrong of {len(new)} lines")
        return 1
    kept = {item["tag"]: item for item in read()}
    changed = sum(item["tag"] in kept for item in new)
    if not args.dry_run:
        write(list((kept | {item["tag"]: item for item in new}).values()))
    print(f"{len(new) - changed} lines {'to add' if args.dry_run else 'added'}, {changed} {'to replace' if args.dry_run else 'replaced'}")
    return 0


def remove(args) -> int:
    """Takes the `-` off: a tag waits for a sentence again, and a pair is drawn from the lines of its tags."""
    from . import show

    kept = {item["tag"]: item for item in read()}
    can = show.chosen("no-picture", **show.filters(args)).keys()
    asked = set(map(show.named, args.names)) or can
    wrong = [f"{tag}: " + ("has no line" if tag not in kept else "has a sentence, and `add` changes it"
                           if kept[tag]["sentence"] != NONE else "not in the page")
             for tag in sorted(asked - can)]
    if wrong:
        print("\n".join(wrong))
        print(f"nothing was removed: {len(wrong)} wrong of {len(asked)}")
        return 1
    if not asked:
        raise Wrong("no tag or pair that passes these filters has `-`, so there is nothing to remove. A tag that a rule "
                    "leaves out of the page has no `-` either: `tagbook show --where left-out` lists those")
    if not args.dry_run:
        write([item for tag, item in kept.items() if tag not in asked])
    pairs = sum(", " in tag for tag in asked)
    print("\n".join(sorted(asked)))
    print(f"`-` {'to be taken' if args.dry_run else 'taken'} off {len(asked) - pairs} tags, which need a sentence, "
          f"and off {pairs} pairs, drawn from the lines of their tags when both have one")
    return 0


def why_not_failed(item: dict[str, str] | None) -> str | None:
    """Why this line cannot be marked as a picture that could not be drawn, or None."""
    if item is None:
        return "has no line"
    if item["sentence"] == NONE:
        return "has no picture, with `-`"
    if item["sentence"].startswith(FAILED):
        return "already marked with `?`"
    return None


def fail(args) -> int:
    """Marks sentences with `? `: `draw` leaves those pictures, and the sentences stay for a later try."""
    from . import show

    lines = {item["tag"]: item for item in read()}
    known = tags()
    can = {name for name, item in lines.items()
           if asks(item) and all(tag in known for tag in name.split(", "))}
    asked = set(map(show.named, args.names)) or show.only(can, **show.filters(args))
    wrong = [f"{tag}: " + (why_not_failed(lines.get(tag)) or "not in the page")
             for tag in sorted(asked - can)]
    if wrong:
        print("\n".join(wrong))
        print(f"nothing was marked: {len(wrong)} wrong of {len(asked)}")
        return 1
    if not asked:
        raise Wrong("no tag or pair that passes these filters has a sentence to keep, so there is nothing to mark")
    if not args.dry_run:
        write([{**item, "sentence": FAILED + item["sentence"]} if item["tag"] in asked else item
               for item in lines.values()])
    pairs = sum(", " in tag for tag in asked)
    print("\n".join(sorted(asked)))
    print(f"`?` {'to be put' if args.dry_run else 'put'} on {len(asked) - pairs} tags and {pairs} pairs; "
          f"the sentences stay, and `tagbook sentences retry` takes the mark off")
    return 0


def retry(args) -> int:
    """Takes the `? ` off: the sentence is still there, and `draw` asks for the picture again."""
    from . import show

    lines = {item["tag"]: item for item in read()}
    can = show.chosen("failed", **show.filters(args)).keys()
    asked = set(map(show.named, args.names)) or can
    wrong = [f"{tag}: " + ("has no line" if tag not in lines else "is not marked with `?`"
                           if not lines[tag]["sentence"].startswith(FAILED) else "not in the page")
             for tag in sorted(asked - can)]
    if wrong:
        print("\n".join(wrong))
        print(f"nothing was retried: {len(wrong)} wrong of {len(asked)}")
        return 1
    if not asked:
        raise Wrong("no tag or pair that passes these filters is marked with `?`, so there is nothing to retry")
    if not args.dry_run:
        write([{**item, "sentence": kept(item["sentence"])} if item["tag"] in asked else item
               for item in lines.values()])
    pairs = sum(", " in tag for tag in asked)
    print("\n".join(sorted(asked)))
    print(f"`?` {'to be taken' if args.dry_run else 'taken'} off {len(asked) - pairs} tags and {pairs} pairs; "
          f"`tagbook draw` asks for those pictures again")
    return 0


def check(args) -> int:
    items = read()
    wrong = problems(items)
    if [item["tag"] for item in items] != sorted(item["tag"] for item in items):
        wrong.append("the lines are not in alphabetical order: `add` puts them in order")
    print("\n".join([*wrong, f"{len(items)} lines, {len(wrong)} wrong, "
                     f"{sum(item['sentence'] == NONE for item in items)} with no picture, "
                     f"{sum(item['sentence'].startswith(FAILED) for item in items)} could not be drawn"]))
    return bool(wrong)


def show_prompt(args) -> int:
    from . import pairs

    item = next((item for item in read() if item["tag"] == args.tag), None) or next(
        (item for item, _ in pairs.lines() if item["tag"] == args.tag), None)
    if item is None or item["sentence"] == NONE:
        raise Wrong(f"{args.tag!r} has no sentence")
    item = {**item, "sentence": kept(item["sentence"])}
    seen = tags().get(item["tag"], {}).get("who")
    name = args.person or next(name for name in [*settings()["drawn"], *settings()["people"]] if fits(item, name, seen))
    print(prompt(item, name))
    return 0
