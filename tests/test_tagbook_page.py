"""open_tagbook: what the tool answers, and the page it opens in one file."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session as connected

from mcp_danbooru import server, tag_search, tagbook_page


@pytest.fixture
def shows_pages(monkeypatch):
    """The client says, as it connects, that it shows MCP App pages."""
    monkeypatch.setattr(types, "ClientCapabilities", partial(
        types.ClientCapabilities, extensions={tagbook_page.EXTENSION: {"mimeTypes": [tagbook_page.MIME]}}))


async def ask(**arguments) -> tuple[str, dict]:
    async with connected(server.mcp) as client:
        result = await client.call_tool("open_tagbook", arguments)
    assert not result.isError, result.content
    return result.content[0].text, result.structuredContent


async def test_an_idea_opens_at_the_tags_found_for_it(shows_pages):
    said, data = await ask(idea=" mischievous  look ")
    assert 5 <= len(data["tags"]) <= 12 and set(data["tags"]) <= tagbook_page.tags()
    assert data["idea"] == "mischievous look"
    assert "is open" in said and ", ".join(data["tags"]) in said


async def test_tags_given_are_the_ones_shown_by_their_canonical_name(shows_pages):
    said, data = await ask(tags=["wink", "Smirk", "one_eye_closed", "laptop"], idea="playful")
    assert data == {"tags": ["one eye closed", "smirk"], "idea": "playful"}
    assert said.splitlines()[-1].endswith("people: laptop.")


async def test_a_name_that_is_no_tag_is_not_said_to_be_one(shows_pages):
    said, _ = await ask(tags=["smirk", "zzqx face"])
    assert "Not Danbooru tags: zzqx face." in said and "only has tags" not in said


async def test_the_idea_is_searched_when_no_tag_given_is_there(shows_pages):
    assert "smile" in (await ask(tags=["laptop"], idea="mischievous smile"))[1]["tags"]


@pytest.mark.parametrize("tags", ["smirk, pout,", "[smirk, pout]"])
async def test_a_text_of_tags_is_a_list_of_tags(shows_pages, tags):
    assert (await ask(tags=tags))[1]["tags"] == ["smirk", "pout"]


async def test_null_is_left_out(shows_pages):
    assert (await ask(tags=None, idea=None))[1] == {"tags": [], "idea": ""}


async def test_nothing_opens_the_first_page(shows_pages):
    said, data = await ask()
    assert data == {"tags": [], "idea": ""} and "first page" in said


async def test_it_opens_when_the_search_fails(shows_pages, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("no model")
    monkeypatch.setattr(tag_search, "lookup", broken)
    said, data = await ask(idea="shy")
    assert data == {"tags": [], "idea": "shy"} and "search for the idea failed" in said


async def test_a_client_that_shows_no_page_gets_the_link_and_no_wait():
    said, _ = await ask(tags=["smirk", "pout"], idea="a & b")
    link = next(line for line in said.splitlines() if line.startswith("https://"))
    assert parse_qs(urlsplit(link).query) == {"tags": ["smirk,pout"], "for": ["a & b"]}
    assert "does not show" in said and "wait" not in said


async def test_the_tool_names_the_page_and_the_page_what_it_loads():
    async with connected(server.mcp) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == "open_tagbook")
        page = (await client.read_resource(tool.meta["ui"]["resourceUri"])).contents[0]
    assert tool.inputSchema["properties"]["tags"]["type"] == "array" and "ctx" not in tool.inputSchema["properties"]
    assert page.mimeType == tagbook_page.MIME and page.text == tagbook_page.html()
    assert page.meta["ui"]["csp"] == {
        "connectDomains": ["https://huggingface.co"],
        "resourceDomains": ["https://huggingface.co", "https://fonts.googleapis.com", "https://fonts.gstatic.com"]}


def test_the_page_has_its_files_inside():
    page = tagbook_page.html()
    assert not re.search(r'(?:src|href)="(?!https://)[^"]', page)
    texts = json.loads(re.search(r'<script type="application/json" id="texts">(.*?)</script>', page).group(1))
    assert texts == {path.stem: json.loads(path.read_text(encoding="utf-8"))
                     for path in (tagbook_page.PAGE / "locales").glob("*.json")}
    assert page.index("window.chat = ") < page.index("const host = await chat")
    for name in ("app.js", "chat.js", "style.css"):
        assert (tagbook_page.PAGE / name).read_text(encoding="utf-8") in page


def test_the_public_page_is_the_space_the_pictures_name():
    space = re.search(r'^space = "(.+)"', (tagbook_page.TAGS.parent / "pictures.toml").read_text(encoding="utf-8"), re.M)
    assert tagbook_page.address([], "") == f"https://huggingface.co/spaces/{space.group(1)}"
    assert "chat.js" not in (tagbook_page.PAGE / "index.html").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")
@pytest.mark.parametrize("case, wanted, wrote", [
    ("usual", {"tags": ["smirk"], "idea": ""}, True), ("refused", {"tags": ["smirk"], "idea": ""}, False),
    ("cancelled", {}, True), ("silent", {}, None)])
def test_the_page_talks_to_the_chat(case, wanted, wrote):
    host = Path(__file__).with_name("chat_host.mjs")
    out = json.loads(subprocess.run(["node", host, tagbook_page.PAGE / "chat.js", case], capture_output=True, text=True,
                                    encoding="utf-8", check=True, timeout=30).stdout)
    assert (out["wanted"], out["wrote"]) == (wanted, wrote)
    sent = {message.get("method"): message for message in out["sent"]}
    if case == "silent":
        assert out["opened"] is None and set(sent) >= {"ui/initialize"} and "ui/message" not in sent
        return
    assert out["opened"] == {"language": "pt-BR", "writes": True, "links": False, "copies": False}
    assert sent["ui/notifications/size-changed"]["params"] == {"height": 500}
    assert sent["ui/message"]["params"] == {"role": "user", "content": [{"type": "text", "text": "hi"}]}
    replies = {message["id"]: message for message in out["sent"] if "method" not in message}
    assert replies["p"]["result"] == {} and replies["x"]["error"]["code"] == -32601
