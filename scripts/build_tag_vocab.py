"""Build the tag-vocabulary embeddings artifact for the suggest_tags MCP tool.

Embeds the Danbooru tag-wiki description of each general tag (count >= MIN_COUNT)
and writes data/tag_vocab/{embeddings.npy, meta.json, descriptions.json}. The server loads only that
artifact at runtime (no dataset / pyarrow / hf_hub needed there). descriptions.json also holds the
tags of the Danbooru tag groups below MIN_COUNT, which browse_tags describes.

Inputs:
  - data/danbooru_tags.csv         general-tag list + post counts (shipped)
  - patvessel/danbooru-rag-G-v3    natural-language description per tag (downloaded;
                                   CC BY-SA 4.0, credited in data/tag_vocab/NOTICE.md)
  - the Danbooru wiki              for the tags that dataset leaves out (one request per
                                   second, 100 tags each)

Run (needs the `build` extra: pyarrow, huggingface-hub):
    uv run --extra build python scripts/build_tag_vocab.py
    uv run --extra build python scripts/build_tag_vocab.py --descriptions   # only those
"""
from __future__ import annotations

import csv
import json
import re
import sys
import time
from pathlib import Path

import httpx
import numpy as np

from mcp_danbooru import vocab
from mcp_danbooru.tag_search import DESC_PATH, EMB_PATH, META_PATH, MIN_COUNT, MODEL_NAME, _ART_DIR

ROOT = Path(__file__).resolve().parents[1]
TAGS_CSV = ROOT / "data" / "danbooru_tags.csv"
WIKI_API = "https://danbooru.donmai.us/wiki_pages.json"
RETRIES = 5
USER_AGENT = "mcp-danbooru-tag-vocab/1.0 (+https://github.com/tcpassos/mcp-danbooru)"


def load_counts() -> dict[str, int]:
    """General tags (category 0) with count >= MIN_COUNT -> count."""
    counts: dict[str, int] = {}
    with TAGS_CSV.open(encoding="utf-8") as f:
        r = csv.reader(f)
        next(r, None)
        for row in r:
            if len(row) < 3:
                continue
            try:
                if int(row[1]) == 0 and int(row[2]) >= MIN_COUNT:
                    counts[row[0]] = int(row[2])
            except ValueError:
                continue
    return counts


def load_descriptions() -> dict[str, str]:
    """tag -> natural-language description from danbooru-rag-G-v3."""
    import pyarrow.parquet as pq
    from huggingface_hub import hf_hub_download

    path = hf_hub_download(
        "patvessel/danbooru-rag-G-v3",
        "data/train-00000-of-00001.parquet",
        repo_type="dataset",
    )
    table = pq.read_table(path, columns=["tag", "embed_text"])
    tags = table.column("tag").to_pylist()
    texts = table.column("embed_text").to_pylist()
    return {str(t).strip().lower(): str(x) for t, x in zip(tags, texts) if t and x}


#: The dataset opens each text with the tag's name and its names in other languages.
_LEAD = re.compile(r"^Danbooru tag '.*?'(?: \(also known as .*?\))?(?:\.\s*|$)", re.S)
#: A bracket that only gives a name in Japanese or Chinese.
_FOREIGN = re.compile(r"\s*\([^()]*[\u3040-\u30ff\u4e00-\u9fff][^()]*\)")
#: Wiki markup: [b]..[/b] and the like, and "words":[link] or "words":/link; some
#: links reach us as a bare "words":[, their address already gone.
_MARKUP = re.compile(r"\[/?(?:b|i|u|s|tn|spoilers?|quote|expand|code|nodtext|table|tr|td|th)(?:=[^\]]*)?\]", re.I)
_LINKED = re.compile(r'"([^"]+)":(?:\[[^\]]*\]|(?:/|https?:)\S+|\[)')
#: The same as HTML, {{a search}}, and [words](link).
_HTML = re.compile(r"</?(?:b|i|u|s|tn|em|strong|spoilers?|quote|br)\s*/?>", re.I)
_SEARCH = re.compile(r"\{\{([^}]*)\}\}")
_LINKED_MD = re.compile(r"\[([^\]]+)\]\(https?:[^)\s]*\)")
#: Pictures the page shows: a bracket that only holds them, or a list of them with the words
#: that lead to it.
_POST = r"!?\b(?:post|asset) #\d+"
_POSTS = re.compile(rf"\s*\([^()]*{_POST}[^()]*\)"
                    rf"|(?:,?\s*\b(?:like|such as|as in|as seen in|e\.g\.|for example,?))?\s*{_POST}"
                    rf"(?:(?:,\s*(?:and|or)?|\s+(?:and|or))?\s*{_POST})*", re.I)
#: From here on a page has examples and links, not what the tag means.
_REST = re.compile(r"^\s*h[1-6](?:#[\w-]+)?\.", re.I | re.M)
#: The end of a text whose examples or links are gone.
_DANGLING = re.compile(r"(?:\s*\b(?:see also|examples?):?|(?<=[.!?])\s+(?:see|for example)\W*|\s*[(,:;]|\s+\.)+$", re.I)
DESC_MAX = 320

#: `[[page|text]]`, `[[page (qualifier)|]]` and `[[page]]`. In a face such as `[[:|]]` the bar
#: is part of the tag.
_PAGE = re.compile(r"\[\[((?:[^\]\w]|_)*\|(?:[^\]\w]|_)*|[^\]|]+)(\|[^\]]*)?\]\]")

def _link_text(link: re.Match) -> str:
    page, shown = link.group(1), (link.group(2) or "")[1:]
    if shown:
        return shown
    if link.group(2):
        page = re.sub(r"[ _]\([^()]*\)$", "", page)
    # In a face such as `>_<` the underscore is a mouth.
    return re.sub(r"(?<=\w)_|_(?=\w)", " ", page) if re.search(r"[a-z]{2}", page, re.I) else page


def wiki_text(body: str) -> str:
    """What a wiki page says its tag means: the text before its first section, without links.
    A list stays only where the text leads to it ("consists of:")."""
    said = ""
    listing = False
    for line in _PAGE.sub(_link_text, _REST.split(body, maxsplit=1)[0]).splitlines():
        item = re.match(r"\s*\*+\s*(.*)", line)
        if not item:
            said = f"{said} {line.strip()}".strip()
        elif re.sub(_POST, "", item.group(1)).strip(" :.") and (listing or said.endswith(":")):
            said += f"{',' if listing else ''} {item.group(1).strip()}"
        listing = bool(item) and (listing or ":" in said) if line.strip() else listing
    return " ".join(said.split())


def _get(client: httpx.Client, query: dict[str, str | int]) -> list[dict]:
    for attempt in range(RETRIES):
        try:
            response = client.get(WIKI_API, params=query)
            if response.status_code != 429:
                return response.raise_for_status().json()
        except httpx.TransportError:
            if attempt == RETRIES - 1:
                raise
        time.sleep(5 * (attempt + 1))
    raise SystemExit("Danbooru kept asking to slow down (HTTP 429); try again later")


def fetch_wiki(tags: list[str]) -> dict[str, str]:
    """tag -> what its wiki page says, for the tags that have one."""
    found: dict[str, str] = {}
    # A comma parts the names of a request, so a tag with one goes on its own.
    plain = [t for t in tags if "," not in t]
    requests = [("title_comma", plain[i:i + 100]) for i in range(0, len(plain), 100)]
    requests += [("title", [t]) for t in tags if "," in t]
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60) as client:
        for field, names in requests:
            pages = _get(client, {f"search[{field}]": ",".join(names), "limit": 100, "only": "title,body"})
            found.update({page["title"]: text for page in pages if (text := wiki_text(page["body"]))})
            time.sleep(1.0)  # polite to a public API
    return found


def group_tags() -> list[str]:
    """The tags of the Danbooru tag groups."""
    return sorted({t.replace(" ", "_") for g in vocab.default().groups for found in g["sections"].values() for t in found})


def fill_from_wiki(tags: list[str], descriptions: dict[str, str]) -> None:
    """Add the wiki's text for the tags without a usable description. A tag the wiki renamed
    after the index's cutoff is looked up under its new name, an alias here."""
    missing = [t for t in tags if not says_something(shorten(descriptions.get(t, "")))]
    found = fetch_wiki(missing)
    newer: dict[str, str] = {alias.replace(" ", "_"): tag.replace(" ", "_") for alias, tag in vocab.default().aliases.items()}
    left = set(missing) - set(found)
    renamed = {alias: tag for alias, tag in newer.items() if tag in left}
    for alias, text in fetch_wiki(sorted(renamed)).items():
        found.setdefault(renamed[alias], text)
    # A pointer to another tag is better than nothing, but not than what is there.
    found = {t: text for t, text in found.items() if says_something(shorten(text))
             or shorten(text) and not shorten(descriptions.get(t, ""))}
    # Opened with the tag's name, as in the dataset: the embeddings read it, shorten drops it.
    descriptions.update({t: f"Danbooru tag '{t.replace('_', ' ')}'. {text}" for t, text in found.items()})
    print(f"{len(missing)} tags without a description; the wiki has one for {len(found)}")


def says_something(text: str) -> bool:
    """Whether a shortened text says what the tag means, and not only which tag to use."""
    return bool(text) and not re.match(
        r"see\b(?![- ]through| from)|(?:ambiguous|deprecated)\b|do not use\b|use [^.]* instead|this tag has been", text, re.I)


#: A page that says nothing, not even which other tag to use.
_BARE = re.compile(r"(?:see|either|(?:ambiguous|deprecated)(?: tag)?)\W*", re.I)


def shorten(text: str) -> str:
    """The start of a wiki text, on one line and cut at a word."""
    text = _REST.split(_LEAD.sub("", text), maxsplit=1)[0]
    text = _LINKED_MD.sub(r"\1", _LINKED.sub(r"\1", _HTML.sub("", _MARKUP.sub("", text))))
    text = _POSTS.sub("", _FOREIGN.sub("", _SEARCH.sub(r"\1", text)))
    text = _DANGLING.sub("", re.sub(r"\s*\(\s*\)| (?=[,.;](?:\s|$))", "", " ".join(text.split())))
    if _BARE.fullmatch(text):
        return ""
    return text if len(text) <= DESC_MAX else text[:DESC_MAX].rsplit(" ", 1)[0] + "..."


def write_descriptions(tags: list[str], descriptions: dict[str, str]) -> None:
    short = {t: d for t in tags if (d := shorten(descriptions.get(t, "")))}
    DESC_PATH.write_text(json.dumps(short, ensure_ascii=False,
                                    indent=0) + "\n", encoding="utf-8")
    print(f"Wrote {DESC_PATH.relative_to(ROOT)}  ({len(short)} descriptions)")


def main() -> None:
    if "--descriptions" in sys.argv[1:]:
        indexed = [m["tag"] for m in json.loads(META_PATH.read_text(encoding="utf-8"))]
        described = list(dict.fromkeys([*indexed, *group_tags()]))
        descriptions = load_descriptions()
        fill_from_wiki(described, descriptions)
        write_descriptions(described, descriptions)
        return
    counts = load_counts()
    print(f"{len(counts)} general tags (count >= {MIN_COUNT})")
    descriptions = load_descriptions()
    described = list(dict.fromkeys([*sorted(counts), *group_tags()]))
    fill_from_wiki(described, descriptions)
    covered = sum(1 for t in counts if t in descriptions)
    print(f"{len(descriptions)} descriptions; cover {covered}/{len(counts)} "
          f"({100 * covered / len(counts):.0f}%)")

    # Document = the tag's wiki description; fall back to the spaced tag name.
    tags = sorted(counts)
    docs = [descriptions.get(t) or t.replace("_", " ") for t in tags]

    print(f"Embedding {len(docs)} documents with {MODEL_NAME} ...")
    from fastembed import TextEmbedding

    model = TextEmbedding(model_name=MODEL_NAME)
    vecs = np.asarray(list(model.embed(docs)), dtype=np.float32)
    vecs /= np.clip(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-8, None)  # L2-normalize

    _ART_DIR.mkdir(parents=True, exist_ok=True)
    np.save(EMB_PATH, vecs)
    META_PATH.write_text(
        json.dumps([{"tag": t, "count": counts[t]} for t in tags], ensure_ascii=False),
        encoding="utf-8",
    )
    write_descriptions(described, descriptions)
    print(f"Wrote {EMB_PATH.relative_to(ROOT)}  shape={vecs.shape}")
    print(f"Wrote {META_PATH.relative_to(ROOT)}  ({len(tags)} tags)")


if __name__ == "__main__":
    main()
