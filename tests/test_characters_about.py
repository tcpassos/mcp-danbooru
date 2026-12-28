"""Who the characters are: what is kept of a page of the wiki, and where the page finds it."""
from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

from tagbook_tools import about, characters, meanings


@pytest.mark.parametrize("wiki, kept", [
    ("The pilot of [[Gundam Aerial]], a.k.a. Aerial. She is 16. [1]", "The pilot of Gundam Aerial, a.k.a. Aerial. She is 16."),
    ("A witch of the lake. She has large breasts. She likes tea.", "A witch of the lake. She likes tea."),
    ("A maid. [spoiler]She is the killer.[/spoiler] She cooks well.", "A maid. She cooks well."),
    ("She wears a gothic lolita dress.", "She wears a gothic lolita dress."),
    ("Character from Aikatsu!.", ""), ("A Kanon character.", ""), ("", ""), ("See [[hatsune miku]].", ""),
    ("The father of Izumi Konata.", "The father of Izumi Konata."),
])
def test_what_is_kept_of_the_wiki(wiki, kept):
    assert about.said(meanings.wiki_text(wiki)) == kept


def test_a_long_text_ends_with_a_sentence():
    text = about.said("She is a knight of the old kingdom. " * 30)
    assert text.endswith("kingdom.") and 200 < len(text) <= about.MOST
    assert about.said("word " * 200).endswith("word...")


def test_the_texts_are_where_the_page_looks_and_the_wiki_is_asked_once(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(characters, "FOLDER", tmp_path / "data")
    monkeypatch.setattr(about, "BUILD", tmp_path)
    monkeypatch.setattr(characters, "records", lambda: [{"name": "hatsune_miku"}, {"name": "nobody"}])
    monkeypatch.setattr(meanings, "fetch_wiki", lambda names: asked.append(names) or {"hatsune_miku": "A singer with a leek."})
    for again in (False, False, True):
        assert about.run(SimpleNamespace(again=again)) == 0
    assert asked == [["hatsune_miku", "nobody"]] * 2
    files = {file.stem: json.loads(file.read_text(encoding="utf-8")) for file in (tmp_path / "data" / "about").iterdir()}
    assert len(files) == about.PARTS and files[str(about.part_of("hatsune miku"))] == {"hatsune miku": "A singer with a leek."}
    assert sum(map(len, files.values())) == 1
    page = (characters.PAGE / "app.js").read_text(encoding="utf-8")
    assert re.search(r"PARTS = (\d+)", page)[1] == str(about.PARTS)
