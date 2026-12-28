"""Who the characters are, in some sentences of the Danbooru wiki, for the sheets of their page.

`characters about` reads the pages of the wiki, a hundred characters a request and one request a second, and keeps them in
`build/about.json`, so that a run that stops goes on. What the page shows goes to `characters/data/about`, in `PARTS` files:
the page opens the one of its character, by `part_of`.
"""
from __future__ import annotations

import json
import re

from . import characters
from .errors import Wrong
from .paths import BUILD
from .pictures import write_whole

PARTS = 128
#: How much of a page is shown: whole sentences, up to this many letters.
MOST = 320
#: Characters read before the file is written.
AT_ONCE = 1000

_HIDDEN = re.compile(r"\[spoilers?\].*?(?:\[/spoilers?\]|$)|<spoilers?>.*?(?:</spoilers?>|$)", re.I | re.S)
#: A sentence with one of these does not enter. It is a list of words, and sees no more than that.
_UNSAID = re.compile(
    r"\b(?:breasts?|breasted|busty?|boobs?|cleavage|[a-k]{1,3}-?cups?|cup size|three sizes|measurements|nipples?|areolae?|nud(?:e|ity)|naked|"
    r"sex|sexy|sexual|sexually|sexualized|porn\w*|hentai|erotic\w*|ero|nsfw|r-?18|fetish\w*|lewd\w*|genitals?|penis\w*|vagina\w*|pussy|cocks?|"
    r"futanari|rap(?:e|es|ed|ist)|incest\w*|masturbat\w*|orgasm\w*|panties|panty|pantyshots?|underwear|lingerie|loli(?:s|cons?)?|shota(?:s|cons?)?|buttocks|butt|"
    r"prostitut\w*|brothels?|tentacles?|b\d{2,3}\b.{0,12}\bw\d{2}|\d{2,3}-\d{2}-\d{2,3})\b", re.I)
#: The end of a sentence, but not of these.
_END = re.compile(r"(?<=[.!?])(?<!\ba\.k\.a\.)(?<!\be\.g\.)(?<!\bi\.e\.)(?<!\b[DMS]r\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bvs\.)(?<!\bNo\.)(?<!\bVol\.)"
                  r"(?<!\b[A-Z]\.)(?:(?<=[.!?])|(?<=[.!?][\"”)]))\s+(?=[\"“(]?[A-Z0-9])")
#: Says only what the sheet has: the series.
_BARE = re.compile(r"(?:an? |the )?(?:\w+ )?characters? (?:from|in|of) (?:(?! and |, )[^.]){1,60}\.?|(?:an? )?(?:(?! and |, )[^.]){1,40} characters?\.?", re.I)
#: What the wiki leaves of its notes and addresses.
_NOTES = re.compile(r"\s*\[(?:\d+|/?body)\]|\bhttps?://\S+", re.I)


def part_of(name: str) -> int:
    """The same sum as in characters/app.js."""
    return sum(map(ord, name)) % PARTS


def said(text: str) -> str:
    """The first sentences of what the wiki says, or nothing when it does not tell who it is."""
    from . import meanings

    text = " ".join(_NOTES.sub("", meanings.tidy(_HIDDEN.sub("", text))).split())
    if not meanings.says_something(text):
        return ""
    whole = [one for one in _END.split(text) if not _UNSAID.search(one)]
    if not whole:
        return ""
    if len(whole[0]) > MOST:
        return whole[0][:MOST].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."
    kept = whole[0]
    for one in whole[1:]:
        if len(kept) + len(one) >= MOST:
            break
        kept += " " + one
    return "" if _BARE.fullmatch(kept) or not re.search(r"\w+ \w+ \w+", kept) else kept


def run(args) -> int:
    import httpx

    from . import meanings

    cache = BUILD / "about.json"
    read = json.loads(cache.read_text(encoding="utf-8")) if cache.is_file() and not args.again else {}
    names = [one["name"] for one in characters.records()]
    left = [name for name in names if name not in read]
    try:
        for start in range(0, len(left), AT_ONCE):
            some = left[start:start + AT_ONCE]
            found = meanings.fetch_wiki([name.replace(" ", "_") for name in some])
            read |= {name: found.get(name.replace(" ", "_"), "") for name in some}
            write_whole(cache, json.dumps(read, ensure_ascii=False, indent=0).encode())
            print(f"{start + len(some)}/{len(left)} looked up in the wiki", flush=True)
    except (httpx.HTTPError, OSError) as exc:
        raise Wrong(f"the wiki of Danbooru: {exc}. Run it again to go on") from exc
    parts: list[dict[str, str]] = [{} for _ in range(PARTS)]
    for name in names:
        if text := said(read[name]):
            shown = name.replace("_", " ")   # as in the list of the page
            parts[part_of(shown)][shown] = text
    for number, part in enumerate(parts):   # all of them, also an empty one: the page does not ask for what is not there
        write_whole(characters.FOLDER / "about" / f"{number}.json",
                    json.dumps(part, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode())
    print(f"{sum(map(len, parts))} of {len(names)} characters have a text")
    return 0
