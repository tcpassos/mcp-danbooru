"""Build data/vocabulary/<name>/groups.json: the tag groups of the Danbooru wiki, to browse by.

`tag_groups` is the wiki's index of its groups, filed under areas (Body, Objects, ...).
Every group on it is taken, so one the wiki adds later comes in with the next run and is
named in the report. A tag stays in every group and section
that lists it, unlike in taxonomy.json, which gives each tag a single kind. The levels are
the wiki's: titles inside titles, and tags listed below another tag.

The wiki uses today's names and the index stops at the model's cutoff, so a tag is kept
under the name the index knows; one the index does not have is left out.

    uv run python scripts/build_groups.py            write the file and print a report
    uv run python scripts/build_groups.py --dry-run  only print the report

One request per second, about two minutes. Read the diff before committing.
"""
from __future__ import annotations

import json
import re
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_taxonomy import _NOT_TAGS, CURATED, VOCAB, clean_header, fetch_page  # noqa: E402

from mcp_danbooru.vocab import tags_under, walk  # noqa: E402

INDEX = "tag_groups"

#: Areas of the index where every page linked is taken, whatever its name ("Eyebrows",
#: "List of weapons"). In the others, which list titles and characters, only tag groups are.
AREAS = {"image composition and style", "body", "attire and body accessories", "sex", "objects",
         "creatures", "plants", "games", "real world"}
#: A page of the other areas that shows what a picture has.
ALSO = {"list of uniforms"}

#: The kinds of tag a group takes: "general" ones, unless it is here. A page about uniforms
#: or dogs also links the series they come from, which are not tags for a uniform or a dog.
CATEGORIES = {"dances": {"general", "series"}, "legendary creatures": {"general", "character"},
              "holidays and celebrations": {"general", "character"},
              **dict.fromkeys((
                  "fine art parody", "companies and brand names", "people", "phrases", "pixiv projects",
                  "fighting games", "platform games", "role-playing games", "shooter games",
                  "visual novel games"), {"general", "series", "character"})}

#: Groups about sex.
EXPLICIT = {"ass", "breasts tags", "pussy", "sexual attire", "nudity", "sex acts",
            "simulated sex acts", "sexual positions", "bdsm and torture", "sex objects"}
#: Those where every tag is about sex. The others also list a bikini, a rope or bare shoulders, and
#: any group can list a naked body, so there a tag is told by its words.
ALL_EXPLICIT = {"sex acts", "sexual positions"}
EXPLICIT_WORDS = re.compile(
    r"\b(nipples?|areolae?|penis(es)?|pussy|vaginal?|anus|anal|clitor\w*|testicles?|scrotum|erections?|"
    r"foreskin|glans|pubic|cum|cumshot|ejaculat\w*|semen|sex|sexual|fellatio|cunnilingus|paizuri|"
    r"masturbat\w*|orgasm|rape|naked|nude|nudity|topless|bottomless|futanari|dildos?|vibrators?|condoms?|"
    r"butt plug|sybian|onahole|aneros|tenga|cock ring|fingering|cameltoe|crotchless|no panties|bondage|bdsm|"
    r"gang ?bang|orgy|vulva|labia|mons pubis|cleft of venus|gags?|chastity|strap-on|lube|gimp suit|"
    r"lactation|breasts? out|ass grab|groping|breast grab)\b")

#: Tags the group's own page does not list: (group, subsection) -> tags.
ADDED: dict[tuple[str, str], list[str]] = {
    ("posture", "basic positions"): ["sitting backwards"],
    ("posture", "other postures potentially involving the whole body"): ["dogeza"],
    ("posture", "posture of the head"): ["looking back"],
    ("posture", "hugging doable by two or more characters"): ["arm hug"],
    ("face tags", "emotions"): [tag for tag, entry in CURATED.items() if entry["kind"] == "expression"],
}

_HEADER = re.compile(r"\s*h([1-6])(?:#[\w-]+)?\.\s*(.+)", re.I)
# As in build_taxonomy, with the text shown.
_LINK = re.compile(r"\[\[((?:[^\]\w]|_)*\|(?:[^\]\w]|_)*|[^\]|]+)(?:\|([^\]]*))?\]\]")
#: Words that join the tags of a bullet, and how many others can come before the first tag.
_JOINING = {"or", "and", "aka", "also", "see", "vs", "with", "without", "types", "including", "often"}
_LEAD_WORDS = 3


def _clean(text: str) -> str:
    return " ".join(text.lower().replace("_", " ").split())


def _name(title: str) -> str:
    return re.sub(r"^(tag group:|list of )", "", title).strip()


def pages(index: str) -> tuple[list[tuple[str, str, str]], list[str]]:
    """(group, page, area) for every group the index lists, in its order, each group once,
    and the other lists it links that are not taken.

    A link can show the group's name over a page called something else:
    [[on|Tag group:On (object)]]."""
    found: dict[str, tuple[str, str]] = {}
    others: list[str] = []
    area = ""
    for line in index.splitlines():
        header = _HEADER.match(line)
        if header:
            area = clean_header(header.group(2))
            continue
        for page, label in _LINK.findall(line) if line.lstrip().startswith("*") else ():
            page, label = _clean(page), _clean(label)
            title = next((t for t in (page, label) if t.startswith("tag group:")), page)
            if title.startswith("tag group:") or area in AREAS or title in ALSO:
                found.setdefault(_name(title), (page, area))
            elif title.startswith("list of ") and not title.endswith("characters"):
                others.append(title)
    return [(group, page, area) for group, (page, area) in found.items()], others


def _bullet(line: str) -> list[str]:
    """The tags a bullet lists. Links inside the text that describes them are not tags:
    `* [[blush]]: more than a hint of [[makeup]]`, `* See [[tag group:eyes tags]] for [[wink]]`."""
    line = re.sub(r"\[tn\].*?\[/tn\]|!(?:post|asset) #\d+|(?<!\[)\[/?\w+\](?!\])|</?(?:b|i|u|s|br|em|strong)>", " ", line.lstrip("* "), flags=re.I)
    tags, end = [], 0
    for link in _LINK.finditer(line):
        between = re.findall(r"[^\W\d_]{2,}", line[end:link.start()].lower())
        if len([word for word in between if word not in _JOINING]) > (0 if tags else _LEAD_WORDS):
            break
        tag = _clean(link.group(1))
        if tag.startswith("tag group:") and not tags:
            break
        if tag and not tag.startswith(_NOT_TAGS):
            tags.append(tag)
        end = link.end()
    return tags


#: A bullet with more words than this is a remark, not a title for what is below it.
_TITLE_WORDS = 6


def _label(line: str) -> str:
    """The title a bullet or header gives to what is below it: its text, a link by its name."""
    text = re.sub(r"\[tn\].*?\[/tn\]|!(?:post|asset) #\d+|(?<!\[)\[/?\w+\](?!\])|</?\w+>", " ", line, flags=re.I)
    text = _LINK.sub(lambda link: _clean(link.group(2) or "") or _name(_clean(link.group(1))), text)
    text = re.sub(r'"([^"]+)":[^\s)]+', r"\1", text)  # "text":http://...
    return _name(_clean(text).replace("tag group:", "")).replace("( ", "(").replace(" )", ")").strip(" .:*")


def parse_group(body: str) -> list[dict]:
    """The outline of a page: its titles, and the bullets as they are nested, in page order.

    A node is {"text", "tags", "under"}: a title has no tags, and a bullet has those it lists,
    or none when it only names what is below it, and no text when that is a remark. It reads
    more than build_taxonomy.parse, whose sections decide kinds: folded lists, "see also", and
    a tag that is only named in the title of its section."""
    top: list[dict] = []
    titles: list[tuple[int, dict]] = []  # the titles open here, each with its level
    bullets: list[tuple[int, dict]] = []  # and the bullets, each with its depth
    folds: list[list[tuple[int, dict]]] = []  # the titles to go back to after a folded list
    in_toc = blank = False

    def add(text: str, tags: list[str]) -> dict:
        node: dict = {"text": text, "tags": tags, "under": []}
        above = bullets or titles
        (above[-1][1]["under"] if above else top).append(node)
        return node

    for line in body.splitlines():
        low = line.strip().lower()
        if in_toc:
            in_toc = "[/expand]" not in low
            continue
        folded = re.match(r"\[expand(?:=(.*?))?\]", low)
        if folded and "[/expand]" not in low:
            title = (folded.group(1) or "").strip(" .")
            if not title or "table of contents" in title:
                in_toc = True
            else:
                folds.append(list(titles))
                bullets.clear()
                titles.append((titles[-1][0] + 1 if titles else 1, add(title, [])))
            continue
        if "[/expand]" in low and folds:
            titles = folds.pop()
            bullets.clear()
            continue
        header = _HEADER.match(line)
        if header:
            level = int(header.group(1))
            bullets.clear()
            while titles and titles[-1][0] >= level:
                titles.pop()
            node = add(_label(header.group(2)), [])
            titles.append((level, node))
            if len(re.findall(r"\w{2,}", _LINK.sub("", header.group(2)))) == 0:
                for tag, _ in _LINK.findall(header.group(2)):
                    if not _clean(tag).startswith(_NOT_TAGS):
                        add(_clean(tag), [_clean(tag)])
            continue
        bullet = re.match(r"\s*(\*+)", line)
        if bullet:
            depth = len(bullet.group(1))
            if blank and bullets and depth > bullets[-1][0] + 1:
                bullets.clear()  # another list, which starts deep, and not part of the last bullet
            while bullets and bullets[-1][0] >= depth:
                bullets.pop()
            if not titles:
                titles.append((7, add("main", [])))  # below any title of the page
            text = _label(line.lstrip(" *"))
            if len(text.split()) > _TITLE_WORDS:
                text = text.split(" (")[0]  # the title of a long note
            bullets.append((depth, add(text if len(text.split()) <= _TITLE_WORDS else "", _bullet(line))))
        blank = not low
    return top


def _nodes(outline: list[dict]) -> Iterator[dict]:
    for node in outline:
        yield node
        yield from _nodes(node["under"])


def _join(found: list, nodes: list) -> list:
    """Add nodes to a list of them, each tag or title once: what a second one has below it
    joins the first."""
    for node in nodes:
        kind = "name" if isinstance(node, dict) and "name" in node else "tag"
        name, under = (node[kind], node["under"]) if isinstance(node, dict) else (node, [])
        at = next((i for i, there in enumerate(found)
                   if there == name and kind == "tag" or isinstance(there, dict) and there.get(kind) == name), None)
        if at is None:
            found.append(node)
        elif under:
            old = found[at]["under"] if isinstance(found[at], dict) else []
            found[at] = {kind: name, "under": _join(old, under)}
    return found


def _resolve(nodes: list[dict], name_of: Callable[[str], str | None]) -> list:
    """The outline as groups.json holds it: a tag is its name, or {"tag", "under"} with others
    below it; a title is {"name", "under"}.

    `name_of` gives the name the index has for a tag, or None. A tag it does not have stays as
    a title when there are tags below it. What is below a bullet of several tags goes below
    the first."""
    found: list = []
    for node in nodes:
        tags = [name for tag in node["tags"] if (name := name_of(tag))]
        under = _resolve(node["under"], name_of)
        if tags:
            under = [below for below in under if below != tags[0]]
            _join(found, [{"tag": tags[0], "under": under} if under else tags[0], *tags[1:]])
        elif under and node["text"]:
            _join(found, [{"name": node["text"], "under": under}])
        else:
            _join(found, under)
    return found


def build(bodies: dict[str, tuple[str, str]], tags: dict[str, str], aliases: dict[str, str]) -> dict:
    """What groups.json holds, from {group: (area, body)}. `tags` gives the category of each
    tag the index knows."""
    groups = []
    for name, (area, body) in bodies.items():
        def name_of(tag: str) -> str | None:
            tag = tag if tag in tags else aliases.get(tag, tag)
            return tag if tags.get(tag) in CATEGORIES.get(name, {"general"}) else None

        outline = parse_group(body)
        listed = list(_nodes(outline))
        already = {tag for node in listed for tag in node["tags"]}
        for (group, section), extra in ADDED.items():
            if group == name:
                title = next((node for node in listed if node["text"] == section and not node["tags"]), None)
                if title is None:
                    title = {"text": section, "tags": [], "under": []}
                    outline.append(title)
                title["under"] += [{"text": tag, "tags": [tag], "under": []} for tag in extra if tag not in already]
        under = _resolve(outline, name_of)
        if under:
            entry: dict = {"name": name, "area": area}
            if name in EXPLICIT:
                entry["explicit"] = True
            groups.append({**entry, "under": under})
    explicit = {tag for group in groups for tag in tags_under(group["under"])
                if group["name"] in ALL_EXPLICIT or EXPLICIT_WORDS.search(tag)}
    return {"groups": groups, "explicit": sorted(explicit)}


def main() -> None:
    from mcp_danbooru import vocab

    known = vocab.default()
    listed, others = pages(fetch_page(INDEX))
    bodies = {}
    for name, page, area in listed:
        time.sleep(1.0)  # polite to a public API
        bodies[name] = (area, fetch_page(page))
    built = build(bodies, {tag: category for tag, (category, _) in known.tags.items()}, known.aliases)
    groups = built["groups"]

    out = VOCAB / "groups.json"
    before = {g["name"] for g in json.loads(out.read_text(encoding="utf-8"))["groups"]} if out.is_file() else set()
    names = [g["name"] for g in groups]
    for group in groups:
        size = len(set(tags_under(group["under"])))
        print(f"{group['area']}: {group['name']}, {size} tags in {sum(kind == 'name' for _, kind, _, _ in walk(group['under']))} sections")
    print()
    print("other lists of the index, not taken:", ", ".join(others) or "none")
    unlisted = {group for _, body in bodies.values() for group, page, _ in pages(body)[0]
                if page.startswith("tag group:")} - {n for n, _, _ in listed}
    print("linked from a group but not on the index:", ", ".join(sorted(unlisted)) or "none")
    print("without any tag the index knows:", ", ".join(sorted(set(bodies) - set(names))) or "none")
    if before:
        print("new on the wiki:", ", ".join(n for n in names if n not in before) or "none")
        print("gone from the wiki:", ", ".join(sorted(before - set(names))) or "none")
    print("tags in a group:", len({t for g in groups for t in tags_under(g["under"])}))
    if "--dry-run" not in sys.argv:
        out.write_text(json.dumps(built, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
