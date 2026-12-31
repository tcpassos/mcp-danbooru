"""Build data/vocabulary/danbooru/taxonomy.json from Danbooru's tag-group wiki pages.

The taxonomy says what KIND of thing a tag is (appearance, garment, pose, framing,
lighting, background), which lets `search_tags` filter by kind and lets the character
builder keep only appearance and clothing.

Two rules shape it, both learned from getting them wrong:

1. A wiki page is not a kind. Pages mix things: the eyes page holds iris colours,
   gazes, expressions and accessories. So the mapping is by (page, subsection), and a
   subsection that is not listed is left out rather than guessed.
2. "Explicit" is a flag, not a kind. A tag that appears on a sexual page is flagged
   `explicit` whatever its kind, so a consumer can drop it without losing, say, every
   garment. Pages are also read in a fixed order and the first accepted listing sets
   the kind, with the sexual pages last, so a plain tag they happen to mention keeps
   its plain kind.

When a section that PAGES names is gone from its page, nothing is written: its tags would lose their
kind without a word. `discover` shows what the sections are called now.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Iterable

import httpx

from .errors import Wrong
from .index import API as SITE, fetch_all
from .paths import VOCAB

API = "https://danbooru.donmai.us/wiki_pages/{}.json"
USER_AGENT = "tag-taxonomy-builder/1.0"
TRIES = 4

#: Accept every subsection of a page.
ALL = "*"
#: Accept the tags listed before the first subsection header.
TOP = "<top>"

# Pages in priority order: the first accepted listing of a tag sets its kind.
# Each entry: (page, kind, explicit, accepted subsections). A subsection is accepted
# when one of the given lowercase needles occurs in its header; ALL accepts the page.
PAGES: list[tuple[str, str, bool, list[str] | str]] = [
    ("lighting", "lighting", False, ALL),
    ("backgrounds", "background", False, ALL),
    ("posture", "pose", False, ALL),
    ("gestures", "pose", False, ALL),
    # Where a character looks. The posture page had some of these, and now sends to this one.
    ("eyes_tags", "pose", False, ["gazes"]),
    ("hair_color", "appearance", False, ["specific colors", "multiple colors"]),
    # Not "head hair over the body" (hair used as cover) nor "misc" (alternate styles).
    ("hair_styles", "appearance", False, [
        "front of the head", "ponytails", "braids", "elaborately", "hair buns", "hair texture",
        "top of the head", "length and volume", "big hair", "traditional chinese",
        "short hair", "long hair", "medium hair", "back of the head"]),
    # Iris, pupil and sclera only. Expressions and eye accessories are actions or objects, not what a
    # character looks like.
    ("eyes_tags", "appearance", False, ["colors", "form of the pupils", "sclera", "number of eyes",
                                        "inhuman eyes"]),
    ("ears_tags", "appearance", False, ["animal ears", "other ears"]),
    ("skin_color", "appearance", False, ["natural colors", "unnatural colors", "quantity"]),
    ("hair", "appearance", False, ["facial hair", "fantasy"]),
    # Only the sizes: the rest of the page is acts and clothes.
    ("breasts_tags", "appearance", False, ["ranges of breast sizes"]),
    ("wings", "appearance", False, [TOP, "types", "colors (solid)", "insect wings",
                                    "elemental wings", "location (body)", "color variations"]),
    ("attire", "garment", False, ALL),
    ("headwear", "garment", False, ALL),
    ("legwear", "garment", False, ALL),
    ("eyewear", "garment", False, ALL),
    # Not the sections of what is done with them: "neckwear actions", "glove interactions".
    ("neck_and_neckwear", "garment", False, [
        "chokers", "other standalone", "collar designs", "accessories", "ties", "ascots", "neckerchiefs",
        "necklaces", "scarf"]),
    ("sleeves", "garment", False, ["colors", "patterns", "length", "trim", "type", "sleeveless", "abnormal sleeves"]),
    ("handwear", "garment", False, [
        "gloves", "glove prints", "glove accessories", "glove trims", "glove materials", "glove colors",
        "other handwear", "rings"]),
    ("accessories", "garment", False, ["head", "neck", "arms", "legs", "torso", "jewelry", "decorations"]),
    ("hair", "garment", False, ["accessories for the hair"]),
    ("image_composition", "framing", False, ALL),
    # What a face shows. "Drawing styles" is how a face is drawn, and "meme faces",
    # "looking at..." and "misc" mix in things that are not expressions.
    ("face_tags", "expression", False, ["emotions", "smile", "smug", "surprised", "emotes"]),
    ("eyes_tags", "expression", False, ["emotions and expressions", "eyes closed"]),
    # Sexual pages last: they only set the kind of tags no other page claimed, and
    # they flag every tag they list.
    ("sexual_attire", "garment", True, ALL),
    ("nudity", "exposure", True, ALL),
    ("sexual_positions", "act", True, ALL),
    ("sex_acts", "act", True, ALL),
    # Where hands rest. "Strange hands" is anatomy. Last, so the tags other pages list keep
    # the kind those give them.
    ("hands", "pose", False, ["hands on", "hands somewhere else"]),
]

# Plain tags that a sexual page mentions in passing; they are not explicit themselves.
NOT_EXPLICIT: set[str] = {"tail", "tan"}
# Tags about sex that a plain page lists among the others.
EXPLICIT: set[str] = {"rape face"}

# (page, needle in subsection) -> body region a garment covers. Longest needle wins.
REGION_RULES: list[tuple[str, str, str]] = [
    ("attire", "topwear", "top"), ("attire", "shirt", "top"), ("attire", "outerwear", "top"),
    ("attire", "bottomwear", "bottom"), ("attire", "pants", "bottom"),
    ("attire", "legs and feet", "other"), ("attire", "legwear", "other"),
    ("attire", "shoes", "other"), ("attire", "footwear", "other"),
    ("attire", "dress", "full"), ("attire", "swimsuit", "full"), ("attire", "bodysuit", "full"),
    ("attire", "uniform", "full"), ("attire", "costume", "full"), ("attire", "traditional", "full"),
    ("headwear", "", "other"), ("legwear", "", "other"), ("eyewear", "", "other"),
]

# Tags no page lists as a bare tag: parent garments the wiki gives only through their
# variants, and a few common traits that have no tag-group page. These override the pages.
CURATED: dict[str, dict] = {
    "dress": {"kind": "garment", "region": "full"},
    "gown": {"kind": "garment", "region": "full"},
    "robe": {"kind": "garment", "region": "full"},
    "turtleneck": {"kind": "garment", "region": "top"},
    "hakama": {"kind": "garment", "region": "bottom"},
    "one-piece swimsuit": {"kind": "garment", "region": "full"},
    "china dress": {"kind": "garment", "region": "full"},
    "tail": {"kind": "appearance", "slot": "tail"},
    "horns": {"kind": "appearance", "slot": "horns"},
    "single horn": {"kind": "appearance", "slot": "horns"},
    "fang": {"kind": "appearance", "slot": "face"},
    "freckles": {"kind": "appearance", "slot": "face"},
    "mole under eye": {"kind": "appearance", "slot": "face"},
    "facial mark": {"kind": "appearance", "slot": "face"},
    "scar on face": {"kind": "appearance", "slot": "face"},
    # The "sexual" part of the face page: a face, or something done with a mouth. Listed
    # here because the page does not tell one from the other.
    **{tag: {"kind": "expression", "slot": "face", "explicit": True} for tag in (
        "aroused", "ohhoai", "ohogao", "seductive smile")},
    # Poses no page lists.
    **{tag: {"kind": "pose"} for tag in ("dogeza", "looking back", "sitting backwards")},
    # Parts of a body that tell a character apart. Their page lists them among all the others.
    **{tag: {"kind": "appearance", "slot": "body"} for tag in (
        "abs", "biceps", "claws", "digitigrade", "doll joints", "long legs", "muscular", "narrow waist", "no nose",
        "pectorals", "robot joints", "scar", "tattoo", "tentacles", "thick thighs", "wide hips")},
    **{tag: {"kind": "appearance", "slot": "face"} for tag in (
        "bags under eyes", "colored eyelashes", "eyebrows", "forehead mark", "long eyelashes", "mole", "no mouth",
        "sharp teeth", "whisker markings")},
    **{tag: {"kind": "appearance", "slot": "hair"} for tag in (
        "asymmetrical hair", "braid", "hair bun", "ponytail", "sidecut")},
    # What clothes have or leave bare. The page of nudity has some of them too.
    **{tag: {"kind": "garment"} for tag in (
        "backpack", "bare shoulders", "bow", "off shoulder", "open clothes", "shoulder cutout", "side slit", "sleeveless")},
    # What every kind of them is, and the wiki only names in passing.
    **{tag: {"kind": "garment"} for tag in ("jewelry", "earrings", "eyeliner", "eyeshadow", "lipstick", "makeup", "nail polish")},
    "glasgow smile": {"kind": "appearance", "slot": "face"},  # a wound
    **{tag: {"kind": "expression", "slot": "face"} for tag in (
        "averting eyes", "biting own lip", "crying", "crying with eyes open", "empty eyes",
        "half-closed eyes", "happy tears", "jealous", "laughing", "narrowed eyes",
        "nervous smile", "nervous sweating", "pleading eyes", "sparkling eyes", "sweatdrop",
        "tearing up", "tongue out", "trembling", "wide-eyed", "yandere", "yawning")},
}

#: Something done with a garment or a part of the body, or a garment that is not on, and no kind of it.
DONE = re.compile(r"(?:adjusting|applying|between|biting|grabbed by|grabbing|hands? (?:in|on|under)|holding|hugging|licking|"
                  r"penis in|presenting|putting on|removed|removing|revealing|tearing|tying|unworn)\b.*|"
                  r".*\b(?:grab|lift|partially removed|pull|removed|tug|wag|wagging)")
_HEADER = re.compile(r"\s*h[1-6](?:#[\w-]+)?\.\s*(.+)")
# A link's bar is followed by the text to show, which can be empty: `[[palm (hand)|]]` shows
# "palm". In a face such as `[[:|]]` the bar is part of the tag.
_LINK = re.compile(r"\[\[((?:[^\]\w]|_)*\|(?:[^\]\w]|_)*|[^\]|]+)(?:\|[^\]]*)?\]\]")
_SKIP_SECTIONS = ("see also", "related")
_NOT_TAGS = ("tag group:", "list of ", "howto:", "help:", "about:")


def fetch_page(title: str) -> str:
    """The text of a wiki page."""
    url = API.format(urllib.parse.quote(title.replace(" ", "_"), safe=":"))
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for left in reversed(range(TRIES)):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.loads(response.read())["body"]
        except OSError as exc:   # urllib's errors included
            if not left or isinstance(exc, urllib.error.HTTPError) and exc.code != 429 and exc.code < 500:
                raise Wrong(f"could not read the wiki page {title!r}: {exc}") from exc
            time.sleep(5 * (TRIES - left))


def clean_header(text: str) -> str:
    """`[[Smile]]` and `[[helmet]]s` become `smile` and `helmets`."""
    return _LINK.sub(lambda m: m.group(1), text).strip().lower()


def parse(body: str) -> list[tuple[str, str]]:
    """(tag, subsection) for every tag bullet on a page, in page order.

    The table of contents (inside [expand]) and the "see also" / "related" sections are
    skipped. Every link on a bullet counts, not only the first."""
    found: list[tuple[str, str]] = []
    section, in_toc = "", False
    for line in body.splitlines():
        low = line.strip().lower()
        if low.startswith("[expand"):
            in_toc = True
            continue
        if in_toc:
            in_toc = not low.startswith("[/expand]")
            continue
        header = _HEADER.match(line)
        if header:
            section = clean_header(header.group(1))
            if section.startswith(_SKIP_SECTIONS):
                section = "__skip__"
            continue
        if section == "__skip__" or not line.lstrip().startswith("*"):
            continue
        for link in _LINK.findall(line):
            tag = " ".join(link.strip().lower().replace("_", " ").split())
            if tag and not tag.startswith(_NOT_TAGS):
                found.append((tag, section))
    return found


def accepted(section: str, rule: list[str] | str) -> bool:
    if rule == ALL:
        return True
    if not section:
        return TOP in rule
    return any(needle != TOP and needle in section for needle in rule)


def region_for(page: str, section: str) -> str | None:
    best: tuple[int, str] | None = None
    for rule_page, needle, region in REGION_RULES:
        if rule_page == page and needle in section and (best is None or len(needle) > best[0]):
            best = (len(needle), region)
    return best[1] if best else None


def build(bodies: dict[str, str]) -> dict[str, dict]:
    taxonomy: dict[str, dict] = {}
    explicit: set[str] = set()
    for page, kind, is_explicit, rule in PAGES:
        for tag, section in parse(bodies.get(page, "")):
            if not accepted(section, rule):
                continue
            if is_explicit:
                explicit.add(tag)
            if tag in taxonomy:
                continue
            entry: dict = {"kind": kind, "group": page}
            if section:
                entry["slot"] = section
            if kind == "garment":
                region = region_for(page, section)
                if region:
                    entry["region"] = region
            taxonomy[tag] = entry
    for tag, entry in CURATED.items():
        taxonomy[tag] = {"group": "curated", **entry}
    for tag in (explicit | EXPLICIT) - NOT_EXPLICIT:
        if tag in taxonomy:
            taxonomy[tag]["explicit"] = True
    return taxonomy


def fetch_implied() -> dict[str, set[str]]:
    """What each general tag is a kind of, as Danbooru has it: `white_dress` implies `dress`."""
    implied: dict[str, set[str]] = defaultdict(set)
    with httpx.Client(base_url=SITE, headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        for record in fetch_all(client, "/tag_implications.json", {
                "search[status]": "active", "search[antecedent_tag][category]": "0",
                "only": "id,antecedent_name,consequent_name"}):
            tag, kind = (record[name].replace("_", " ") for name in ("antecedent_name", "consequent_name"))
            implied[tag].add(kind)
    return implied


def inherit(taxonomy: dict[str, dict], implied: dict[str, set[str]]) -> None:
    """A tag no page lists is a look or a garment when what it implies is one: the wiki lists `dress`, and not
    each color of it. Not the other kinds, where what implies a tag is seldom a kind of it: a rifle implies
    `gun`, which the page of the backgrounds has."""
    listed = set(taxonomy)

    def above(tag: str, seen: set[str]) -> list[str]:
        """The nearest tags with a kind."""
        found = []
        for each in sorted(implied.get(tag, set()) - seen):
            seen.add(each)
            found += [each] if each in listed else above(each, seen)
        return found

    for tag in implied:
        nearest = above(tag, {tag}) if tag not in listed and not DONE.fullmatch(tag) else []
        kinds = {taxonomy[each]["kind"] for each in nearest}
        if kinds in ({"appearance"}, {"garment"}):
            taxonomy[tag] = {"kind": kinds.pop(), "group": "implied", "slot": nearest[0]}
            if any(taxonomy[each].get("explicit") for each in nearest):
                taxonomy[tag]["explicit"] = True


def keep_renamed(taxonomy: dict[str, dict], before: dict[str, dict], known: set[str],
                 bodies: dict[str, str]) -> list[str]:
    """Put back the tags of the previous taxonomy that no page mentions any more but the
    index still has, such as the retired ones, and return them. A tag a page
    still lists, a CURATED one, or one that was of the kind of what it implied, is out because of the rules
    above, and stays out."""
    listed = {tag for body in bodies.values() for tag, _ in parse(body)}
    kept = sorted(tag for tag, entry in before.items()
                  if tag not in taxonomy and tag in known and tag not in listed
                  and entry.get("group") not in ("curated", "implied"))
    for tag in kept:
        taxonomy[tag] = before[tag]
    return kept


def lost_sections(bodies: dict[str, str]) -> list[str]:
    """The names of PAGES that no section of their page has any more. Their tags would lose their
    kind without a word."""
    lost = []
    for page, _, _, rule in PAGES:
        sections = {section for _, section in parse(bodies.get(page, ""))}
        if rule == ALL:
            lost += [] if sections else [f"{page}: no tags at all"]
        else:
            lost += [f"{page}: {name!r}" for name in rule if not any(accepted(section, [name]) for section in sections)]
    return lost


def read_pages(names: Iterable[str]) -> dict[str, str]:
    bodies = {}
    for name in dict.fromkeys(names):   # a page can be listed twice, for two kinds
        if bodies:
            time.sleep(1.0)  # polite to a public API
        bodies[name] = fetch_page(f"tag_group:{name}")
    return bodies


def discover(extra: list[str]) -> str:
    """The sections of each page and which ones are taken, to write PAGES from. The pages of `extra`
    are shown whole."""
    listed = [*PAGES, *((page, "?", False, ALL) for page in extra)]
    bodies, lines = read_pages(page for page, *_ in listed), []
    for page, kind, is_explicit, rule in listed:
        sections: dict[str, list[str]] = defaultdict(list)
        for tag, section in parse(bodies[page]):
            sections[section].append(tag)
        total = sum(len(tags) for tags in sections.values())
        lines.append(f"\n=== {page} -> {kind}{' (explicit)' if is_explicit else ''}: {total} tags")
        lines += [f"  {'  ' if accepted(section, rule) else 'x '}[{section}] {len(tags)}: {', '.join(tags[:6])}"
                  for section, tags in sorted(sections.items(), key=lambda kv: -len(kv[1]))]
    return "\n".join(lines) + "\n"


def report(before: dict[str, dict], now: dict[str, dict], kept: list[str]) -> str:
    counts = [Counter(entry["kind"] for entry in each.values()) for each in (before, now)]
    lost = sorted(set(before) - set(now))
    moved = [f"{tag} ({before[tag]['kind']} to {now[tag]['kind']})" for tag in sorted(set(before) & set(now))
             if before[tag]["kind"] != now[tag]["kind"]]
    flags = [sum(bool(entry.get("explicit")) for entry in each.values()) for each in (before, now)]
    return "\n".join([
        "## Kinds of tags", "", f"- Tags with a kind: {len(before)} -> {len(now)}",
        *(f"- {kind}: {counts[0][kind]} -> {counts[1][kind]}" for kind in sorted(counts[0] | counts[1])),
        f"- explicit: {flags[0]} -> {flags[1]}", "",
        *(f"{what} ({len(which)}): {', '.join(which) or 'none'}" for what, which in (
            ("Lost their kind", lost), ("New", sorted(set(now) - set(before))), ("Changed kind", moved),
            ("Kept, though no page has them any more", kept)))]) + "\n"


def run(dry_run: bool = False) -> str:
    """Reads the pages again, and says which tags gained, lost or changed a kind."""
    bodies = read_pages(page for page, *_ in PAGES)
    if lost := lost_sections(bodies):
        raise Wrong("the wiki has no such sections any more, so nothing was written:\n  " + "\n  ".join(lost)
                    + "\nSee what they are called now with `tagbook tags --only taxonomy --discover`, and correct PAGES "
                      "in taxonomy.py")
    out = VOCAB / "taxonomy.json"
    known = {tag.replace("_", " ") for tag, *_ in
             json.loads((VOCAB / "tags.json").read_text(encoding="utf-8"))["tags"]}
    before = json.loads(out.read_text(encoding="utf-8")) if out.is_file() else {}
    taxonomy = build(bodies)
    inherit(taxonomy, fetch_implied())
    kept = keep_renamed(taxonomy, before, known, bodies)
    if not dry_run:
        out.write_text(json.dumps(taxonomy, ensure_ascii=False, indent=0, sort_keys=True) + "\n",
                       encoding="utf-8")
    return report(before, taxonomy, kept)
