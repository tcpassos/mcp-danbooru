"""The Tagbook and the characters as MCP Apps: the pages of page/ and characters/, each in one file, for
a chat program to show.

They are the ones of the public Spaces. Here the files of a page go into a single HTML document, with
page/chat.js, which talks to the chat program. The data and the pictures still come from the
dataset on Hugging Face that the page names.
"""
from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlsplit

URI = "ui://tagbook/page"
CHARACTERS_URI = "ui://characters/page"
MIME = "text/html;profile=mcp-app"
#: The extension a chat program that shows pages says it has, when it connects.
EXTENSION = "io.modelcontextprotocol/ui"

# Inside the package when installed from a wheel; the repository's folders otherwise.
_HERE = Path(__file__).resolve().parent
_ROOT = _HERE if (_HERE / "page").is_dir() else _HERE.parents[1]
PAGE = _ROOT / "page"
CHARACTERS = _ROOT / "characters"
#: The page has the characters with this many posts; the others are only in the tools.
CHARACTER_POSTS = 100
TAGS = _ROOT / "tagbook" / "tags.json"

#: What would end the element a file is put in.
_CLOSES = re.compile(r"</(?:script|style)|<!--", re.I)


@cache
def tags() -> frozenset[str]:
    """The tags the Tagbook has: the ones that involve people."""
    return frozenset(json.loads(TAGS.read_text(encoding="utf-8")))


def _read(name: str, folder: Path) -> str:
    return (folder / name).read_text(encoding="utf-8")


def _inside(name: str, folder: Path) -> str:
    text = _read(name, folder)
    if _CLOSES.search(text):
        raise ValueError(f"{folder.name}/{name} has text that would end the element it goes in")
    return text


def _named(pattern: str, folder: Path) -> str:
    found = re.search(pattern, _read("index.html", folder))
    if not found:
        raise ValueError(f"{folder.name}/index.html has no {pattern}")
    return found.group(1)


@cache
def html(folder: Path = PAGE) -> str:
    """The page with everything it is made of inside."""
    tables = {path.stem: json.loads(path.read_text(encoding="utf-8"))
              for path in sorted((folder / "locales").glob("*.json"))}
    texts = json.dumps(tables, ensure_ascii=False).replace("<", "\\u003c")
    page = _read("index.html", folder)
    for link, element in (
        ('<link rel="stylesheet" href="style.css">', f"<style>\n{_inside('style.css', folder)}</style>"),
        ('<script type="module" src="app.js"></script>',
         f'<script type="application/json" id="texts">{texts}</script>\n'
         f"<script>\n{_inside('chat.js', PAGE)}</script>\n"
         f'<script type="module">\n{_inside("app.js", folder)}</script>'),
    ):
        if page.count(link) != 1:
            raise ValueError(f"{folder.name}/index.html does not have {link} once")
        page = page.replace(link, element)
    return page


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def resource_meta(folder: Path = PAGE) -> dict[str, Any]:
    """What the page may load, and that it copies text: a chat program allows nothing else."""
    data = _origin(_named(r'<meta name="dataset" content="([^"]+)"', folder))
    fonts = _origin(_named(r'<link rel="stylesheet" href="(https://[^"]+)"', folder))
    files = _origin(_named(r'<link rel="preconnect" href="(https://fonts\.[^"]+)"', folder))
    return {"ui": {"csp": {"connectDomains": [data], "resourceDomains": [data, fonts, files]},
                   "permissions": {"clipboardWrite": {}}}}


def address(chosen: list[str], idea: str) -> str:
    """The public Tagbook, open at these tags."""
    query = {key: value for key, value in (("tags", ",".join(chosen)), ("for", idea if chosen else "")) if value}
    return _public(PAGE, urlencode(query))


def characters_address(query: str) -> str:
    """The public page of the characters, open at what `query` says."""
    return _public(CHARACTERS, query)


def _public(folder: Path, query: str) -> str:
    return _named(r'<link rel="canonical" href="([^"]+)"', folder) + (f"?{query}" if query else "")
