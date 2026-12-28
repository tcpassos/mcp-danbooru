"""open_characters: what the tool answers and the page it opens; and sending that page to Hugging Face."""
from __future__ import annotations

import hashlib
import json
import re
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import huggingface_hub as hub
import pytest
from mcp import types
from mcp.shared.memory import create_connected_server_and_client_session as connected

from mcp_danbooru import server, tagbook_page
from tagbook_tools import characters
from tagbook_tools.cli import main


@pytest.fixture
def shows_pages(monkeypatch):
    monkeypatch.setattr(types, "ClientCapabilities", partial(
        types.ClientCapabilities, extensions={tagbook_page.EXTENSION: {"mimeTypes": [tagbook_page.MIME]}}))


async def ask(**arguments) -> tuple[str, dict]:
    async with connected(server.mcp) as client:
        result = await client.call_tool("open_characters", arguments)
    assert not result.isError, result.content
    return result.content[0].text, {key: value[0] for key, value in parse_qs(result.structuredContent["query"]).items()}


async def test_a_name_opens_its_sheet_and_a_part_of_one_lists(shows_pages):
    for name in ("Ganyu", "ganyu_(genshin_impact)", " ganyu (genshin  impact) "):
        said, query = await ask(name=name, traits=["red hair"])
        assert query == {"name": "ganyu_(genshin_impact)"} and "is open for the person at ganyu (genshin impact)" in said
    assert (await ask(name="scarlet"))[1] == {"q": "scarlet"}


async def test_traits_and_a_series_are_filters_the_page_knows(shows_pages):
    said, query = await ask(traits="1girl, Blue_Hair, zzqx", series="Genshin Impact")
    assert query == {"series": "genshin impact", "gender": "girl", "tags": "blue hair"}
    assert "No character has the trait 'zzqx'." in said and "all of that together" not in said
    table = characters.table()
    assert query["series"] in table["series"] and query["tags"] in table["tags"]


async def test_every_series_is_found_by_its_name_as_the_page_has_it():
    for name in characters.table()["series"]:
        if words := server._normalize(name).split():
            assert any(server._normalize(found).split() == words for found in server._series_named(name)), name


async def test_what_does_not_exist_is_told(shows_pages):
    said, query = await ask(name="zzqx", series="zzqx", traits=["hair blue"])
    assert query == {} and "first page" in said
    assert "No character is called 'zzqx'." in said and "No series is called 'zzqx'." in said and "blue hair" in said
    assert "opens with none" in (await ask(series="touhou", traits=["mecha", "1boy", "cat ears", "blue hair"]))[0]
    assert (await ask(name=None, traits=None, series=None))[1] == {}


async def test_a_client_that_shows_no_page_gets_the_link():
    said, query = await ask(name="Ganyu")
    link = next(line for line in said.splitlines() if line.startswith("https://"))
    assert parse_qs(urlsplit(link).query) == {"name": ["ganyu_(genshin_impact)"]} and "wait" not in said


async def test_the_tool_names_the_page_and_the_page_has_its_files_inside():
    async with connected(server.mcp) as client:
        tool = next(tool for tool in (await client.list_tools()).tools if tool.name == "open_characters")
        page = (await client.read_resource(tool.meta["ui"]["resourceUri"])).contents[0]
    assert page.mimeType == tagbook_page.MIME and page.text == tagbook_page.html(tagbook_page.CHARACTERS) != tagbook_page.html()
    assert page.meta["ui"]["csp"]["connectDomains"] == ["https://huggingface.co"]
    assert not re.search(r'<(?:link|script|img)[^>]*(?:src|href)="(?!https://)', page.text)
    assert page.text.index("window.chat = (") < page.text.index("const chat = window.chat")


def test_the_page_names_where_it_is_published():
    page = (characters.PAGE / "index.html").read_text(encoding="utf-8")
    assert f'content="https://huggingface.co/datasets/{characters.DATASET}/resolve/main/"' in page
    assert tagbook_page.characters_address("") == f"https://huggingface.co/spaces/{characters.SPACE}"


@pytest.fixture
def there(tmp_path, monkeypatch):
    """A Hugging Face of our own, with nothing yet, and a page with one picture to send."""
    there = SimpleNamespace(dataset={}, space={}, made=[])
    files = lambda kind: getattr(there, kind)

    def tree(repo, below, recursive, repo_type):
        for name, data in files(repo_type).items():
            yield hub.RepoFile(path=name, size=len(data), oid=hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest())

    def upload(repo_id, repo_type, folder_path, delete_patterns, ignore_patterns=None, **rest):
        files(repo_type).clear()
        for file in Path(folder_path).rglob("*"):
            name = file.relative_to(folder_path).as_posix()
            if file.is_file() and not (ignore_patterns and name.startswith(ignore_patterns.removesuffix("*"))):
                files(repo_type)[name] = file.read_bytes()
        return SimpleNamespace(commit_url="the commit")

    def download(repo, name, repo_type):
        (tmp_path / "there.json").write_bytes(there.dataset[name])
        return str(tmp_path / "there.json")

    monkeypatch.setattr(hub, "HfApi", lambda: SimpleNamespace(
        list_repo_tree=tree, upload_folder=upload, hf_hub_download=download, whoami=lambda: None,
        file_exists=lambda repo, name, repo_type: name in there.dataset,
        create_repo=lambda repo, repo_type, **how: there.made.append(repo_type)))
    page = tmp_path / "characters"
    for name, value in {"PAGE": page, "FOLDER": page / "data", "LIST": page / "data" / "characters.json",
                        "PICTURES": page / "data" / "pictures.json"}.items():
        monkeypatch.setattr(characters, name, value)
    monkeypatch.setattr(characters, "table", lambda: {"rows": [], "series": []})
    characters.write_whole(page / "index.html", b"page")
    assert main(["characters", "data"]) == 0
    draw("miku")
    return there


def draw(*names: str) -> None:
    for name in names:
        for folder in ("small", "large", "face"):
            characters.write_whole(characters.FOLDER / folder / f"{name}.avif", b"picture")
    characters.note({name: {"file": name, "face": 1} for name in names})


def test_the_data_goes_to_the_dataset_and_the_page_without_it_to_the_space(there, capsys):
    assert main(["characters", "publish", "--dry-run"]) == 0 and not there.dataset and not there.made
    assert main(["characters", "publish", "--yes"]) == 0
    assert set(there.space) == {"index.html"} and there.made == ["dataset", "space"]
    assert set(there.dataset) == {"README.md", "characters.json", "pictures.json", "small/miku.avif", "large/miku.avif", "face/miku.avif"}
    capsys.readouterr()
    assert main(["characters", "publish", "--yes"]) == 0 and "nothing to send" in capsys.readouterr().out


def test_nothing_goes_without_a_yes_or_with_a_file_that_is_not_here(there, monkeypatch, capsys):
    for terminal, answer in ((False, "y"), (True, "")):
        monkeypatch.setattr(characters.sys, "stdin", SimpleNamespace(isatty=lambda: terminal))
        monkeypatch.setattr("builtins.input", lambda question: answer)
        assert main(["characters", "publish"]) == 0 and not there.dataset
    (characters.FOLDER / "face" / "miku.avif").unlink()
    assert main(["characters", "publish", "--yes"]) == 1 and "1 have a picture that is not in" in capsys.readouterr().err
    characters.LIST.write_text("{}")
    assert main(["characters", "publish", "--yes"]) == 1 and "tagbook characters data" in capsys.readouterr().err
    assert not there.dataset and not there.space


def test_pictures_of_another_computer_are_not_taken_away_unasked(there, capsys):
    draw("miku", "reimu")
    assert main(["characters", "publish", "--yes"]) == 0
    draw("miku")
    for name in ("small", "large", "face"):
        (characters.FOLDER / name / "reimu.avif").unlink()
    assert main(["characters", "publish", "--yes"]) == 1 and "taken away: 1 (reimu)" in capsys.readouterr().out
    assert "face/reimu.avif" in there.dataset
    assert main(["characters", "publish", "--yes", "--take-away"]) == 0 and "face/reimu.avif" not in there.dataset
