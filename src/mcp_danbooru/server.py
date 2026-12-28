from mcp.server.fastmcp import Context, FastMCP
from mcp.types import CallToolResult, TextContent
from pydantic import BeforeValidator
import json
import os
import re
import sys
import asyncio
from collections.abc import Iterable
from datetime import date
from typing import Annotated
from urllib.parse import urlencode

try:
    # Installed as package (e.g. via pip install -e .)
    from mcp_danbooru.related_tags import (
        CATEGORY_GENERAL,
        CATEGORY_ARTIST,
        CATEGORY_COPYRIGHT,
        CATEGORY_CHARACTER,
        CATEGORY_META,
        CooccurrenceIndex,
        get_related_tags as _get_related_tags,
    )
except ImportError:
    # Run as script: python server.py — sibling file in same directory
    from related_tags import (  # type: ignore[no-redef]
        CATEGORY_GENERAL,
        CATEGORY_ARTIST,
        CATEGORY_COPYRIGHT,
        CATEGORY_CHARACTER,
        CATEGORY_META,
        CooccurrenceIndex,
        get_related_tags as _get_related_tags,
    )

try:
    from mcp_danbooru import tag_search, tagbook_page, vocab
except ImportError:
    import tag_search  # type: ignore[no-redef]  # run as a script
    import tagbook_page  # type: ignore[no-redef]
    import vocab  # type: ignore[no-redef]

# Tags used together, from the bundled data/ directory (no env vars needed).
# Falls back to the Danbooru HTTP API only if the index cannot be made.
try:
    _cooc_index: CooccurrenceIndex | None = CooccurrenceIndex()
except Exception:
    _cooc_index = None

mcp = FastMCP(
    "Danbooru",
    instructions=(
        "This server knows Danbooru's tag vocabulary and 21,000+ Danbooru anime characters. "
        "Use it to write prompts for image models that take Danbooru tags.\n"
        "\n"
        "TAGS:\n"
        "- check_tags(tags) — check that each tag exists; another name comes back with the tag to write. "
        "With as_of, the names of that date, for a model trained up to then.\n"
        "- search_tags(query, kind) — find tags by the words in their names.\n"
        "- suggest_tags(concept, kind) — tags for a plain-language idea ('holding back tears'), with what each means.\n"
        "- browse_tags(group, section, tag) — Danbooru's own tag groups (posture, hands, food...), to see what exists.\n"
        "- get_related_tags(tags) — tags that often appear with the given ones.\n"
        "- open_tagbook(idea) — opens a page where the person sees a picture of each tag and chooses.\n"
        "\n"
        "CHARACTERS:\n"
        "1. get_character_tags(name) — exact lookup when you know the character tag.\n"
        "2. search_characters(query) — fuzzy search when the name is uncertain.\n"
        "3. find_characters_by_trait(traits) — search by visual traits (e.g. '1girl, blue hair, twintails').\n"
        "   If a trait returns suggestions instead of results, retry with a suggested tag name.\n"
        "4. get_character_appearance(name) / get_character_outfit(name) — split appearance vs. outfit\n"
        "   when you want to mix looks from different characters.\n"
        "5. get_character_variants(name) — list alternate versions of a character.\n"
        "6. list_series_characters(series) — list all characters from a franchise.\n"
        "7. open_characters(name, traits, series) — opens a page where the person sees the characters and chooses.\n"
        "\n"
        "OUTPUT FORMAT:\n"
        "  character_tag: <exact danbooru tag to use in the prompt>\n"
        "  prompt_tags:   <full comma-separated tag string ready for the prompt>\n"
        "\n"
        "PROMPT TIPS:\n"
        "- Always include the character_tag in your prompt so the model recognises the character.\n"
        "- Prepend quality boosters before the character tags:\n"
        "  masterpiece, best quality, absurdres, <character tags here>\n"
        "- To depict a specific outfit, append or override the clothing tags from get_character_outfit().\n"
        "- To depict a character with another character's look, combine appearance_tags from one\n"
        "  with outfit_tags from the other."
    ),
)

# ---------------------------------------------------------------------------
# Pre-load — runs once when the server starts
# ---------------------------------------------------------------------------

def _normalize(text: str) -> str:
    return re.sub(r"[^\w\s]", " ", text.lower())

def _display_name(raw_name: str) -> str:
    """Convert 'hatsune_miku' -> 'hatsune miku'."""
    return raw_name.replace("_", " ")

def _character_tag(record: dict) -> str:
    """Return the exact danbooru character tag (display name with spaces)."""
    return _display_name(record["name"])

def _format_entry(record: dict) -> str:
    """Format a single result with clearly separated character_tag and prompt_tags.
    character_tag is the exact tag to reference the character in a prompt.
    franchise_tag is the first copyright tag (underscore format, e.g. sono_bisque_doll_wa_koi_wo_suru).
    prompt_tags is the full comma-separated list ready for a prompt."""
    char_tag = _character_tag(record)
    copyrights = record.get("copyright") or []
    franchise_line = f"\nfranchise_tag: {copyrights[0]}" if copyrights else ""
    return f"character_tag: {char_tag}{franchise_line}\nprompt_tags: {_build_tag_string(record)}"

def _build_tag_string(record: dict) -> str:
    """Assemble a prompt-ready tag string from the structured record fields."""
    name = _display_name(record.get("name", ""))
    copyrights = [_display_name(c) for c in record.get("copyright", [])]
    gender = record.get("gender", "")
    characteristics = [_display_name(t) for t in record.get("characteristics", [])]
    clothing = [_display_name(t) for t in record.get("clothing", [])]

    parts = [name] + copyrights
    if gender:
        parts.append(gender)
    parts += characteristics + clothing
    return ", ".join(p for p in parts if p)

def _build_indexes(by_id):
    name_index = {}
    series_index = {}
    trait_index = {}

    for record in by_id.values():
        norm_name = _display_name(record["name"])
        copyrights_disp = [_display_name(c) for c in record.get("copyright", [])]

        text = _normalize(f"{norm_name} {' '.join(copyrights_disp)}")
        for word in set(text.split()):  # set deduplicates words already in name via disambiguation
            if word:
                name_index.setdefault(word, []).append(norm_name)

        for series in copyrights_disp:
            series_norm = _normalize(series)
            if series_norm:
                series_index.setdefault(series_norm, []).append(norm_name)

        all_traits = record.get("characteristics", []) + record.get("clothing", [])
        for tag in all_traits:
            tag_norm = _normalize(_display_name(tag))
            if tag_norm:
                trait_index.setdefault(tag_norm, []).append(norm_name)

        # Index gender separately (e.g. "1girl", "1boy")
        gender = record.get("gender", "")
        if gender:
            trait_index.setdefault(_normalize(gender), []).append(norm_name)

    return name_index, series_index, trait_index

def _renamed(name: str, category: str) -> str:
    """The name of today of a tag of this category, or the words as they came: `zelda` alone is
    another name of a character, not of the series."""
    now = vocab.default().current(name)
    return now if vocab.default().tags.get(now, ("",))[0] == category else name


def _with_current_names(record: dict) -> dict:
    """The record with the names its tags have today: the dataset keeps those of its time."""
    def now(name: str) -> str:
        current = vocab.default().current(name)
        return name if current == vocab.normalize(name) else current.replace(" ", "_")

    return record | {"name": now(record["name"])} | {
        part: list(dict.fromkeys(map(now, record.get(part) or [])))
        for part in ("copyright", "characteristics", "clothing")}


def _load():
    here = os.path.dirname(os.path.abspath(__file__))
    # Inside the package when installed from a wheel; the repository's data/ otherwise.
    data = os.path.join(here, "data")
    if not os.path.isdir(data):
        data = os.path.join(here, "..", "..", "data")
    path = os.path.join(data, "characters.jsonl")
    by_id = {}
    by_name = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            record = json.loads(line)
            record = _with_current_names(record)
            by_id[record["id"]] = record
            name = _display_name(record["name"])   # two that became one tag: the one with more posts
            if record.get("post_count", 0) >= by_name.get(name, {}).get("post_count", 0):
                by_name[name] = record

    name_idx, series_idx, trait_idx = _build_indexes(by_id)
    return by_id, by_name, name_idx, series_idx, trait_idx

_BY_ID, _BY_NAME, _INDEX, _SERIES_INDEX, _TRAIT_INDEX = _load()

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _intersect(index, keywords):
    candidates = None
    for word in keywords:
        hits = set(index.get(word, []))
        candidates = hits if candidates is None else candidates & hits
    return candidates

def _rank(candidates, query_words):
    """Sort by relevance score then post_count desc.
    Scores: 3=exact name | 2=name starts with query | 1=all words in name | 0=series match."""
    base_norm = " ".join(query_words)
    scored = []
    for norm_name in candidates:
        record = _BY_NAME.get(norm_name, {})
        name_norm = _normalize(norm_name)
        name_words = set(name_norm.split())
        if name_norm == base_norm:
            score = 3
        elif name_norm.startswith(base_norm):
            score = 2
        elif all(w in name_words for w in query_words):
            score = 1
        else:
            score = 0
        post_count = record.get("post_count", 0)
        scored.append((-score, -post_count, norm_name))
    scored.sort()
    return [norm_name for _, _, norm_name in scored]

# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

@mcp.tool()
def get_character_tags(tag: str) -> str:
    """Look up a character's visual tags by their exact Danbooru tag name.
    Accepts either underscored ('hatsune_miku') or spaced ('hatsune miku') format.
    Returns a prompt-ready tag string with name, series, gender, characteristics and clothing."""
    record = _BY_NAME.get(vocab.default().current(tag))
    if not record:
        return (
            f"Tag '{tag}' not found. "
            "Use search_characters() to find the correct tag name first."
        )
    return _format_entry(record)


@mcp.tool()
def search_characters(query: str, max_results: int = 5) -> str:
    """Search for Danbooru characters by name or series keywords and return their visual tags.
    Use this when you are not sure of the exact tag name.
    Results are ranked by relevance and post count (popularity).
    max_results: how many matches to return (default 5)."""
    keywords = _normalize(query.replace("_", " ")).split()
    if not keywords:
        return "No keywords provided."

    candidates = _intersect(_INDEX, keywords)
    if not candidates:
        return f"No character found for: {query}."

    ranked = _rank(candidates, keywords)
    results = []
    for norm_name in ranked[:max_results]:
        record = _BY_NAME[norm_name]
        results.append(_format_entry(record))
    return "Matches found:\n\n" + "\n\n".join(results)


@mcp.tool()
def list_series_characters(series_name: str, max_results: int = 20) -> str:
    """List characters from a given series/franchise (e.g. 'touhou', 'fate grand order').
    Results are sorted by post count (most popular first).
    max_results: how many unique character names to return (default 20)."""
    query_words = _normalize(_renamed(series_name, "series")).split()
    if not query_words:
        return "No series name provided."

    matching = []
    for series_norm, norm_names in _SERIES_INDEX.items():
        series_words = series_norm.split()
        if all(w in series_words for w in query_words):
            for norm_name in norm_names:
                record = _BY_NAME.get(norm_name, {})
                matching.append((record.get("post_count", 0), norm_name))

    if not matching:
        return f"No characters found for series: {series_name}."

    seen = set()
    unique = []
    for post_count, norm_name in matching:
        if norm_name not in seen:
            seen.add(norm_name)
            unique.append((post_count, norm_name))
    unique.sort(key=lambda x: -x[0])

    results = [norm_name for _, norm_name in unique[:max_results]]
    header = f"Characters in '{series_name}' ({len(unique)} total, showing {len(results)}):\n"
    return header + "\n".join(f"- {_character_tag(_BY_NAME[r])}" for r in results)


@mcp.tool()
def get_character_variants(character_name: str, max_results: int = 20) -> str:
    """Return all costume/form variants of a character using the relationship graph.
    For example, 'hatsune miku' returns all its children entries (outfit-specific variants).
    max_results: how many variants to return (default 20)."""
    norm = vocab.default().current(character_name)
    record = _BY_NAME.get(norm)
    if not record:
        return (
            f"Character '{character_name}' not found. "
            "Use search_characters() to find the correct name first."
        )

    children_ids = record.get("relationships", {}).get("children", [])
    if not children_ids:
        return f"'{character_name}' has no registered variants in the database."

    variants = []
    for child_id in children_ids:
        child = _BY_ID.get(child_id)
        if child:
            variants.append((child.get("post_count", 0), _character_tag(child)))

    variants.sort(key=lambda x: -x[0])
    lines = [f"- {tag}" for _, tag in variants[:max_results]]
    return f"Variants of '{character_name}' ({len(variants)} found):\n" + "\n".join(lines)


@mcp.tool()
def find_characters_by_trait(traits: str, max_results: int = 10) -> str:
    """Find characters that have specific visual traits.
    Pass comma-separated danbooru tag strings, e.g. 'blue hair, twintails, 1girl'.
    Traits are matched against each character's characteristics, clothing, and gender fields.
    Results are sorted by post count (most popular first).
    If a trait is not found, similar tag suggestions are returned instead of an empty result.
    max_results: how many characters to return (default 10)."""
    raw_traits = [t.strip() for t in traits.split(",") if t.strip()]
    if not raw_traits:
        return "No traits provided."

    candidates = None
    unmatched: list[tuple[str, list[str]]] = []

    for trait in raw_traits:
        trait_norm = _normalize(_renamed(trait, "general"))
        hits = set(_TRAIT_INDEX.get(trait_norm, []))
        if not hits:
            words = trait_norm.split()
            similar = [k for k in _TRAIT_INDEX if all(w in k for w in words)]
            similar.sort(key=lambda k: -len(_TRAIT_INDEX[k]))
            unmatched.append((trait, similar[:8]))
        else:
            candidates = hits if candidates is None else candidates & hits

    if unmatched:
        lines = []
        for trait, suggestions in unmatched:
            if suggestions:
                lines.append(f"  '{trait}' not found. Did you mean: {', '.join(suggestions)}")
            else:
                lines.append(f"  '{trait}' not found. No similar tags in the dataset.")
        return "Some traits had no exact match; retry with corrected tag names:\n" + "\n".join(lines)

    if not candidates:
        return f"No characters found with all of these traits: {traits}."

    ranked = sorted(
        candidates,
        key=lambda n: -_BY_NAME.get(n, {}).get("post_count", 0)
    )

    results = []
    for norm_name in ranked[:max_results]:
        record = _BY_NAME[norm_name]
        results.append(f"- {_character_tag(record)}")

    total = len(candidates)
    return f"Characters with [{traits}] ({total} total, showing {min(max_results, total)}):\n" + "\n".join(results)


def _resolve(name_or_tag: str) -> dict | None:
    """Look up a record by display name or underscored tag, return None if not found."""
    return _BY_NAME.get(vocab.default().current(name_or_tag))


@mcp.tool()
def get_character_appearance(character_name: str) -> str:
    """Return only the physical appearance tags of a character (gender + characteristics).
    Excludes clothing. Useful for prompts like 'character A with the look of character B'
    or when you want to describe what a character looks like without their outfit."""
    record = _resolve(character_name)
    if not record:
        return (
            f"Character '{character_name}' not found. "
            "Use search_characters() to find the correct name first."
        )
    gender = record.get("gender", "")
    characteristics = [_display_name(t) for t in record.get("characteristics", [])]
    parts = ([gender] if gender else []) + characteristics
    if not parts:
        return f"No appearance data found for '{character_name}'."
    char_tag = _character_tag(record)
    return f"character_tag: {char_tag}\nappearance_tags: " + ", ".join(parts)


@mcp.tool()
def get_character_outfit(character_name: str) -> str:
    """Return only the clothing/outfit tags of a character.
    Useful for prompts like 'character X wearing the outfit of character Y',
    or for mixing appearances and outfits from different characters."""
    record = _resolve(character_name)
    if not record:
        return (
            f"Character '{character_name}' not found. "
            "Use search_characters() to find the correct name first."
        )
    clothing = [_display_name(t) for t in record.get("clothing", [])]
    if not clothing:
        return f"No outfit data found for '{character_name}'."
    char_tag = _character_tag(record)
    return f"character_tag: {char_tag}\noutfit_tags: " + ", ".join(clothing)


@mcp.tool()
def check_tags(tags: list[str], as_of: str | None = None) -> str:
    """Check tags against Danbooru before using them.

    Check the tags that carry meaning: character names, series, poses, interactions,
    clothing, setting. Skip quality and rating tags; they come from the model's guide.

    Danbooru renames tags, and an image model knows the names of when it was trained. The other
    tools give today's names. When the model's guide says a date, pass it here, last, with all
    the tags of the prompt, and write the names that come back.

    Each result has a `status`:
      ok           a real tag. `posts` says how common it is today: under about 500 a model
                   knows it weakly, so also say the same thing in a sentence
      alias        not the name to use; write the tag in `use` instead. `since` is the day
                   the name changed
      retired      Danbooru stopped using it, on the day in `since` if it says one. A model trained before
                   that may still know it; otherwise say it in plain language
      too_new      it did not exist on the date in as_of. Pick one of `suggestions`, if there
                   are any, or describe it in plain language
      not_found    not a tag. Pick one of `suggestions`, or drop the tag and describe it in
                   plain language
      not_checked  a kind of tag the index does not cover (quality, rating, artist)

    Args:
        tags: The tags to check, with or without underscores or weight syntax.
        as_of: The date the model's training data ends, as YYYY-MM-DD. Leave it out for the
            tags of today.
    """
    if as_of:
        try:
            as_of = date.fromisoformat(as_of.strip()).isoformat()
        except ValueError:
            return json.dumps({"status": "error", "error": f"as_of is a date such as 2025-09-30, not '{as_of}'"},
                              ensure_ascii=False)
    vocabulary = vocab.default()
    results = [vocabulary.check(tag, as_of or None) for tag in tags[:60]]
    counts: dict[str, int] = {}
    for result in results:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    return json.dumps({"vocabulary": vocabulary.name, **({"as_of": as_of} if as_of else {}),
                       "summary": counts, "results": results}, ensure_ascii=False, indent=2)


@mcp.tool()
def search_tags(query: str, kind: str | None = None, limit: int = 10) -> str:
    """Find the Danbooru tags for an idea by the words in their names, most common first.

    Search with one to three plain words ("hug behind", "umbrella", "sailor"), not a
    sentence. A common tag is one a model draws reliably. For a free-text concept
    ("camera angled low looking up"), suggest_tags searches by meaning instead.

    Args:
        query: Words the tag should contain.
        kind: Narrow the results to one kind of tag: a category (general, character,
            series) or a taxonomy kind (appearance, garment, pose, expression, framing,
            lighting, background, ...). Omit to search everything.
        limit: How many results, up to 30.
    """
    vocabulary = vocab.default()
    wanted = (kind or "").strip().lower() or None
    if wanted and wanted not in vocabulary.filters():
        return json.dumps({"status": "error", "error": f"unknown kind '{kind}'. Use one "
                           f"of: {', '.join(vocabulary.filters())}"}, ensure_ascii=False)
    hits = vocabulary.search(query, kind=wanted, limit=limit)
    report: dict = {"vocabulary": vocabulary.name, "query": query, "results": hits}
    if wanted:
        report["kind"] = wanted
    if not hits:
        report["next"] = ("No tag matches. Try fewer or different words, or describe it "
                          "in a sentence instead of a tag.")
    return json.dumps(report, ensure_ascii=False, indent=2)


#: How much of a tag's wiki description a suggestion shows.
_MEANING_MAX = 140


#: A dot that does not end the sentence.
_ABBREVIATED = re.compile(r"\b(?:e\.g|i\.e|a\.k\.a|lit|vs|etc|esp|approx)\.$", re.I)


def _meaning(description: str) -> str:
    """The first sentence of a description that says something, cut at a word when long."""
    said = ""
    for part in re.split(r"(?<=[.!?])\s", description):
        said = f"{said} {part}".strip()
        if len(said) >= 25 and not _ABBREVIATED.search(said):
            break
    return said if len(said) <= _MEANING_MAX else said[:_MEANING_MAX].rsplit(" ", 1)[0] + "..."


@mcp.tool()
def suggest_tags(concept: str, max_results: int = 8, kind: str | None = None) -> str:
    """Find the Danbooru tags for an idea said in plain English, by meaning: a pose, a
    facial expression, a gesture, lighting, a camera angle, a place.

    Use it when you know what the picture should show but not the tag the image model
    learned for it ("holding back tears", "sitting backwards on a chair", "camera low
    looking up"). Give a short, concrete phrase, not a paragraph.

    Read the meanings before choosing: the first is not always the one. Under about 500
    posts the model knows a tag weakly, so also say it in a sentence.

    Not for who a character is or how they look: use search_characters and
    get_character_tags for that.

    Args:
        concept: The idea, in English.
        max_results: How many tags, up to 20.
        kind: Prefer tags of this kind, and leave out those of the others: expression, pose, framing,
            lighting, background, garment, appearance, act, exposure.

    Returns one tag per line, best first: the tag, how many posts have it, its kind when
    known, and what it means. A tag without a kind is not filed under any."""
    wanted = (kind or "").strip().lower() or None
    kinds = vocab.default().search_kinds
    if wanted and wanted not in kinds:
        return f"Error: unknown kind '{kind}'. Use one of: {', '.join(kinds)}"
    try:
        found = tag_search.lookup(concept, k=max(1, min(max_results, 20)), kind=wanted)
    except FileNotFoundError as exc:
        return f"Error: {exc}"
    except Exception as exc:  # keep the server alive on any embed/index failure
        return f"Error: tag search failed: {exc}"
    if not found:
        return f"No tags found for: {concept}"
    lines = []
    for entry in found:
        about = f"{entry['posts']} posts" + (f", {entry['kind']}" if "kind" in entry else "")
        meaning = _meaning(entry["description"])
        lines.append(f"{entry['tag']} ({about})" + (f": {meaning}" if meaning else ""))
    return "\n".join(lines)


#: How many tags browse_tags lists for a section, and names per section of a group.
_BROWSE_MAX = 80
_BROWSE_SAMPLE = 6


#: How many tags the Tagbook opens at when it is given an idea.
_TAGBOOK_TAGS = 12


def _tag_list(value: object) -> object:
    """Tags left out, or written as one text (`smirk, pout`), as a small model often does."""
    if value is None:
        return []
    return [tag for tag in value.strip("[] ").split(",") if tag.strip()] if isinstance(value, str) else value


def _shows_pages(ctx: Context) -> bool:
    """Whether the chat program said, when it connected, that it shows MCP App pages."""
    client = ctx.session.client_params
    extensions = getattr(client.capabilities, "extensions", None) if client else None
    return tagbook_page.EXTENSION in (extensions or {})


@mcp.resource(tagbook_page.URI, name="tagbook", title="Tagbook", mime_type=tagbook_page.MIME,
              description="Danbooru tags with a picture of each", meta=tagbook_page.resource_meta())
def tagbook() -> str:
    return tagbook_page.html()


@mcp.tool(title="Tagbook", meta={"ui": {"resourceUri": tagbook_page.URI}})
def open_tagbook(ctx: Context, idea: Annotated[str, BeforeValidator(lambda idea: idea or "")] = "",
                 tags: Annotated[list[str], BeforeValidator(_tag_list)] = []) -> CallToolResult:
    """Open the Tagbook, a page where the person sees a picture of each Danbooru tag, browses
    and chooses: expressions, poses, gestures, clothes, hair, bodies.

    Use it when the person wants to see or compare options, or does not know which one they
    want ("show me some mischievous smiles"). Not for every picture: when the request already
    says what to draw, pick the tags yourself.

    Give the idea alone: the tags for it are found here, so do not call suggest_tags first.
    What the person chooses comes as their next message, with the tags in it. Go on with
    those, without opening the Tagbook again.

    Args:
        idea: What the person is looking for, in a few concrete English words that
            say what it is ("mischievous smile", "sitting on the floor", "elegant dress").
            Leave it out to open the first page.
        tags: Only when you already have tags to show, instead of the ones found for the idea.
    """
    idea = " ".join(idea.split())
    known, chosen, notes = tagbook_page.tags(), [], []
    outside, unknown = [], []
    for name in tags[:60]:
        result = vocab.default().check(name)
        tag = result.get("use") or vocab.normalize(name)
        (chosen if tag in known else unknown if result["status"] == "not_found" else outside).append(tag)
    if outside:
        notes.append(f"Not in the Tagbook, which only has tags that involve people: {', '.join(outside)}.")
    if unknown:
        notes.append(f"Not Danbooru tags: {', '.join(unknown)}.")
    if idea and not chosen:
        try:
            found = tag_search.lookup(idea, k=4 * _TAGBOOK_TAGS)
        except Exception as exc:  # without its search the Tagbook still opens, at the first page
            print(f"[mcp-danbooru] open_tagbook: tag search failed: {exc}", file=sys.stderr)
            found = []
            notes.append("The search for the idea failed.")
        chosen = [entry["tag"] for entry in found if entry["tag"] in known][:_TAGBOOK_TAGS]
    chosen = list(dict.fromkeys(chosen))

    at = f"at: {', '.join(chosen)}" if chosen else "at its first page"
    link = tagbook_page.address(chosen, idea)
    if _shows_pages(ctx):
        said = [f"The Tagbook is open for the person {at}.",
                "They choose there, and their choice comes as their next message. Tell them so in "
                "one sentence and wait: do not list the tags or choose for them.",
                f"Only if they say that nothing opened, give them this link: {link}"]
    else:
        said = [f"This chat program does not show the Tagbook. Give the person this link, which "
                f"opens it {at}", link,
                "They can copy the tags they choose there and paste them here."]
    return CallToolResult(content=[TextContent(type="text", text="\n".join(said + notes))],
                          structuredContent={"tags": chosen, "idea": idea})


#: How many series open_characters looks in when several have the words it was given.
_SERIES_MAX = 8


@mcp.resource(tagbook_page.CHARACTERS_URI, name="characters", title="Characters", mime_type=tagbook_page.MIME,
              description="Danbooru characters, each with a reference sheet",
              meta=tagbook_page.resource_meta(tagbook_page.CHARACTERS))
def characters_page() -> str:
    return tagbook_page.html(tagbook_page.CHARACTERS)


def _series_named(words: str) -> list[str]:
    """The series with these words, by the names the page has: the one called just so, or the largest ones."""
    asked = _normalize(_renamed(words, "series")).split()
    found = [key for key in _SERIES_INDEX if asked and set(asked) <= set(key.split())]
    found = [key for key in found if key.split() == asked] or sorted(found, key=lambda key: -len(_SERIES_INDEX[key]))
    return [next(name for name in map(_display_name, _BY_NAME[_SERIES_INDEX[key][0]]["copyright"]) if _normalize(name) == key)
            for key in found[:_SERIES_MAX]]


@mcp.tool(title="Characters", meta={"ui": {"resourceUri": tagbook_page.CHARACTERS_URI}})
def open_characters(ctx: Context, name: Annotated[str, BeforeValidator(lambda name: name or "")] = "",
                    traits: Annotated[list[str], BeforeValidator(_tag_list)] = [],
                    series: Annotated[str, BeforeValidator(lambda series: series or "")] = "") -> CallToolResult:
    """Open the page of the characters, where the person sees Danbooru's characters, filters them
    and opens the reference sheet of each: pictures, looks, clothes, versions and a prompt.

    Use it when the person wants to see a character or to choose one by looking ("show me Ganyu",
    "which blue haired girls are there in Genshin?"). Not when you only need the tags of a
    character: get_character_tags gives them.

    What the person chooses comes as their next message, with the prompt of the character in it.
    Go on with that, without opening the page again.

    Args:
        name: A character, to open its sheet, or part of a name, to list those that have it.
        traits: Danbooru tags that all of them must have, such as "blue hair", "cat ears" or "1girl".
        series: The franchise they are from, such as "touhou" or "genshin impact".
    """
    name, series = " ".join(name.split()), " ".join(series.split())
    query, notes, sets = {}, [], []
    one = _resolve(name) if name else None
    if name and not one:
        found = _intersect(_INDEX, _normalize(name.replace("_", " ")).split()) or set()
        if len(found) == 1:
            one = _BY_NAME[found.pop()]
        elif found:
            query["q"] = name
            sets.append(found)
        else:
            notes.append(f"No character is called '{name}'.")
    if one:
        query = {"name": one["name"]}
    else:
        if series:
            if names := _series_named(series):
                query["series"] = "|".join(names)
                sets.append({who for each in names for who in _SERIES_INDEX[_normalize(each)]})
            else:
                notes.append(f"No series is called '{series}'.")
        tags = []
        for trait in dict.fromkeys(vocab.normalize(_renamed(trait, "general")) for trait in traits[:20]):
            if having := _TRAIT_INDEX.get(_normalize(trait)):
                sets.append(set(having))
                if trait in ("1girl", "1boy"):
                    query["gender"] = trait[1:]
                else:
                    tags.append(trait)
            else:
                near = sorted((key for key in _TRAIT_INDEX if set(trait.split()) <= set(key.split())), key=lambda key: -len(_TRAIT_INDEX[key]))
                notes.append(f"No character has the trait '{trait}'" + (f"; there is {', '.join(near[:5])}." if near else "."))
        if tags:
            query["tags"] = "|".join(tags)
        if sets and not set.intersection(*sets):
            notes.append("No character has all of that together, so the page opens with none: tell the person.")

    if one:
        at = f"at {_character_tag(one)}"
    else:
        said_of = [f"{what} {value.replace('|', ', ')}" for what, value in (
            ("the name", query.get("q")), ("the series", query.get("series")), ("the gender", query.get("gender")),
            ("the traits", query.get("tags"))) if value]
        at = f"at the characters with {'; '.join(said_of)}" if said_of else "at its first page"
    text = urlencode(query)
    link = tagbook_page.characters_address(text)
    if _shows_pages(ctx):
        said = [f"The page of the characters is open for the person {at}.",
                "They choose there, and their choice comes as their next message. Tell them so in "
                "one sentence and wait: do not list the characters or choose for them.",
                f"Only if they say that nothing opened, give them this link: {link}"]
    else:
        said = [f"This chat program does not show the page of the characters. Give the person this link, which "
                f"opens it {at}", link,
                "They can copy the prompt of the character they choose there and paste it here."]
    return CallToolResult(content=[TextContent(type="text", text="\n".join(said + notes))],
                          structuredContent={"query": text})


@mcp.tool()
def browse_tags(group: str | None = None, section: str | None = None, tag: str | None = None,
                offset: int = 0) -> str:
    """Look through Danbooru's tag groups, the way its wiki files the tags: groups such as
    posture, hands, face tags, lighting or food tags, each split into sections, some of them
    in turn, with tags listed below another one (glaring and scowl below angry).

    Use it to see which tags exist around a theme, or the neighbours of a tag. For the tag
    of one idea, suggest_tags is quicker.

    Args:
        group: A group's name. Alone, it lists the group's sections with their commonest tags.
        section: A section of that group, or a tag that has others below it: lists its tags and
            its own sections, each tag followed by those below it, starting with the ones that
            hold the most common tags. When the group has two of a name, write the one above
            it too: "legs > other".
        tag: A tag: says what it means, everywhere it is filed and the tags below it. It does
            not go with a group.
        offset: Where to go on with a long section, as its last line says.

    With no arguments it lists every group. A few of them name brands, real people or game
    titles instead of describing a picture. Groups and tags that show nudity or sex are
    marked "explicit"."""
    vocabulary = vocab.default()

    if tag and (group or section):
        return "Error: give a tag, or a group and section, not both"

    def posts(tag: str) -> int:
        return vocabulary.tags[tag][1]

    def common(tags: Iterable[str]) -> list[str]:
        return sorted(set(tags), key=lambda t: (-posts(t), t))

    def mark(name: str, explicit: bool | None = None) -> str:
        return f"{name} (explicit)" if (name in vocabulary.explicit if explicit is None else explicit) else name

    if tag:
        found = vocabulary.check(tag)
        name = found["use"] if found["status"] == "alias" else vocab.normalize(tag)
        places = vocabulary.groups_of(name)
        meaning = _meaning(tag_search.describe(name))
        lines = [f"{mark(name)}: {meaning}"] if meaning else []
        if places:
            lines += [f"{mark(name)} is in:", *(" > ".join([place[0], *map(mark, place[1:])]) for place in places)]
            below = {t for entry in vocabulary.groups for _, kind, title, under in vocab.walk(entry["under"])
                     if (kind, title) == ("tag", name) for t in vocab.tags_under(under)}
            if below:
                found_below = common(below)
                more = f" and {len(below) - _BROWSE_MAX} more" if len(below) > _BROWSE_MAX else ""
                lines.append(f"below it: {', '.join(map(mark, found_below[:_BROWSE_MAX]))}{more}")
        else:
            lines.append(f"'{name}' is in no tag group" + (
                "." if found["status"] in ("ok", "alias") else " and is not a known tag; try check_tags."))
        return "\n".join(lines)

    if not group:
        if section:
            return "Error: name the group the section is in"
        lines, area = [], None
        for entry in vocabulary.groups:
            if entry["area"] != area:
                area = entry["area"]
                lines.append(f"{area}:")
            size = len(set(vocab.tags_under(entry["under"])))
            lines.append(f"  {mark(entry['name'], entry.get('explicit', False))}, {size} tags")
        return "\n".join(lines)

    entry = vocabulary.group(group)
    if entry is None:
        return f"Error: unknown group '{group}'. Use one of: {', '.join(g['name'] for g in vocabulary.groups)}"
    sections = [(path, name, under) for path, kind, name, under in vocab.walk(entry["under"]) if kind == "name"]
    if not section:
        titles = {()}  # the paths made only of sections: one below a tag shows with that tag
        lines = []
        for path, name, under in sections:
            if path in titles:
                titles.add((*path, name))
                tags = common(vocab.tags_under(under))
                lines.append(f"{'  ' * len(path)}{name} ({len(tags)}): {', '.join(map(mark, tags[:_BROWSE_SAMPLE]))}")
        return "\n".join(lines)

    wanted = [vocab.normalize(part.replace("(explicit)", "")) for part in section.split(" > ")]

    def called(kind_wanted: str) -> list[tuple[list[str], list]]:
        found = [([*path, name], under) for path, kind, name, under in vocab.walk(entry["under"])
                 if kind == kind_wanted and under and [*path, name][-len(wanted):] == wanted]
        # A whole path is that section, even when a longer one ends the same.
        return [match for match in found if match[0] == wanted] or found

    matches = called("name") or called("tag")
    if not matches and vocabulary.group(wanted[0]) is entry:  # a path as `tag` prints it
        del wanted[0]
        matches = called("name") or called("tag")
    if len(matches) != 1:
        problem = f"has {len(matches)} sections '{section}'" if matches else f"has no section '{section}'"
        choices = [path for path, _ in matches] or [[*path, name] for path, name, _ in sections]
        return f"Error: '{entry['name']}' {problem}. Use one of: {'; '.join(map(' > '.join, choices))}"

    def most(node: str | dict) -> int:
        return max(map(posts, vocab.tags_under([node])))

    # Every line with the ones it is below, which a page that starts in the middle repeats.
    rows: list[tuple[list[str], str]] = []

    def write(nodes: list, above: list[str]) -> None:
        # The tags come before the sections, which would seem to hold what follows them.
        for node in sorted(nodes, key=lambda n: (isinstance(n, dict) and "name" in n, -most(n))):
            _, kind, name, under = next(vocab.walk([node]))
            line = "  " * len(above) + (f"{mark(name)}, {posts(name)} posts" if kind == "tag" else f"{name}:")
            rows.append((above, line))
            write(under, [*above, line])

    write(matches[0][1], [])
    start = max(0, offset)
    end = start + _BROWSE_MAX
    page = rows[start:end]
    lines = [*(page[0][0] if page else []), *(line for _, line in page)]
    if len(rows) > end:
        lines.append(f"and {len(rows) - end} more lines: offset={end}")
    return "\n".join(lines) or f"'{section}' has {len(rows)} lines"


@mcp.tool()
async def get_related_tags(
    tags: str,
    limit: int = 20,
    categories: list[int] | None = None,
    exclude_categories: list[int] | None = None,
    exclude_tags: list[str] | None = None,
    exclude_character_traits: bool | None = None,
) -> str:
    """Return Danbooru tags that co-occur with one or more input tags.

    tags:
        A single tag ("cunnilingus") or comma/space-separated list
        ("2girls, cunnilingus"). Multiple tags produce the *intersection*
        of their related sets — tags relevant to the full combination.
        Falls back to a union ranked by coverage when no intersection exists.
    limit:
        Maximum number of tags to return (default 20).
    categories:
        Danbooru category IDs to include. Defaults to [0] (general tags —
        actions, positions, objects, expressions). Available constants:
        0=general, 1=artist, 3=copyright, 4=character, 5=meta.
        Pass null/None to include all categories.
    exclude_categories:
        Category IDs to always exclude regardless of `categories`.
    exclude_tags:
        Specific tags to remove from the result (case/underscore-insensitive).

    Returns a comma-separated list of related tags, or a message when none
    are found.

    Examples:
        get_related_tags("cunnilingus")
        get_related_tags("2girls, cunnilingus", limit=15)
        get_related_tags("cunnilingus", exclude_tags=["2girls", "group sex"])
        get_related_tags("portrait", categories=[0], limit=10)
    """
    if _cooc_index is not None:
        result = _cooc_index.query(
            tags=tags,
            limit=limit,
            categories=categories,
            exclude_categories=exclude_categories,
            exclude_tags=exclude_tags,
            exclude_character_traits=exclude_character_traits if exclude_character_traits is not None else True,
        )
    else:
        result = await _get_related_tags(
            tags=tags,
            limit=limit,
            categories=categories,
            exclude_categories=exclude_categories,
            exclude_tags=exclude_tags,
        )
    if not result:
        return f"No related tags found for: {tags}"
    return ", ".join(result)


# ---------------------------------------------------------------------------
# Prompts
# ---------------------------------------------------------------------------

@mcp.prompt()
def generate_image_prompt(character_name: str, extra_tags: str = "") -> str:
    """Build a ready-to-use image-generation prompt for a character.
    character_name: the character's name (can be underscored or spaced).
    extra_tags: optional extra tags to append (e.g. scene, style, pose).
    Returns a structured step-by-step guide that leads to a finished prompt."""
    return (
        f"Build an image-generation prompt for the character '{character_name}'.\n"
        "\n"
        "Steps:\n"
        f"1. Call get_character_tags('{character_name}').\n"
        "   - If the character is not found, call search_characters() with variations of the name.\n"
        "   - Note the character_tag and prompt_tags from the result.\n"
        "2. Decide what to include:\n"
        "   - Full character (appearance + outfit): use prompt_tags directly.\n"
        "   - Appearance only (no outfit): call get_character_appearance() and use appearance_tags.\n"
        "   - Outfit only: call get_character_outfit() and use outfit_tags.\n"
        "3. Assemble the final prompt in this order:\n"
        "   masterpiece, best quality, absurdres, <prompt_tags>, <extra_tags>\n"
        + (f"   Extra tags to include: {extra_tags}\n" if extra_tags else "")
        + "4. Output only the final assembled prompt string, nothing else."
    )


@mcp.prompt()
def find_character_for_scene(
    scene_description: str,
    preferred_series: str = "",
    max_results: int = 5,
) -> str:
    """Find the best-matching character(s) for a described scene or role.
    scene_description: describe the visual traits or role you need (e.g. 'a tall girl with silver hair and a sword').
    preferred_series: optionally restrict to a franchise (e.g. 'fate').
    max_results: how many candidates to return.
    Returns a structured guide for the model to execute the search."""
    steps = (
        f"Find a character that fits this description: '{scene_description}'.\n"
        "\n"
        "Steps:\n"
        "1. Extract visual traits from the description (hair color, eye color, gender, accessories, etc.).\n"
        "   Convert them to danbooru-style tags, e.g. 'silver hair', '1girl', 'sword'.\n"
        "2. Call find_characters_by_trait(traits) with the extracted tags.\n"
        "   - If a trait returns suggestions ('did you mean'), retry with a suggested tag.\n"
        "   - Remove the least specific trait if there are too few results.\n"
    )
    if preferred_series:
        steps += (
            f"3. If results are plentiful, filter by calling list_series_characters('{preferred_series}')\n"
            "   and cross-reference with the trait results.\n"
        )
        steps += "4."
    else:
        steps += "3."
    steps += (
        f" Present the top {max_results} candidates with their character_tag and prompt_tags.\n"
        "   Then ask the user which character to use before generating the final prompt."
    )
    return steps


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run():
    # Pre-load the tag-search embedding model in this (main) thread before the
    # async MCP loop starts. Lazy onnxruntime init inside an async tool handler
    # crashes the stdio server (native crash, no traceback). Warming is best-effort:
    # if deps/artifact are missing, suggest_tags returns an error but the rest works.
    try:
        tag_search.warm()
    except Exception as exc:
        print(f"[mcp-danbooru] tag-search warmup skipped: {exc}", file=sys.stderr)
    try:
        from . import http_transport
    except ImportError:  # run as a script, as anima-orchestrator does
        import http_transport  # type: ignore[no-redef]
    cfg = http_transport.load_settings()
    if cfg.transport == "stdio":
        mcp.run()
        return
    if cfg.transport != "http":
        sys.exit(f"DANBOORU_TRANSPORT must be 'stdio' or 'http', not '{cfg.transport}'")
    import uvicorn

    try:
        app = http_transport.build_app(mcp, host=cfg.host, token=cfg.token)
    except http_transport.HttpConfigError as exc:
        sys.exit(f"mcp-danbooru: {exc}")
    print(f"[mcp-danbooru] serving MCP at http://{cfg.host}:{cfg.port}/mcp "
          f"(token {'required' if cfg.token else 'not required'})", file=sys.stderr)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="info")

if __name__ == "__main__":
    run()
