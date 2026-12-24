"""Reading a tag's meaning from its wiki page."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_tag_vocab as build  # noqa: E402


@pytest.mark.parametrize("body, text", [
    ("A pose where you [b]sit[/b] on the [[on_ground|ground]].\r\n\r\nh4. Examples\r\n* !post #1", "A pose where you sit on the ground."),
    ("[[Kamina (ttgl)|]]'s [[signature_pose]].", "Kamina's signature pose."),
    ("Combines [[>_<]] eyes with [[:|]] ([[o3o]]).", "Combines >_< eyes with :| (o3o)."),
    ("Eyes with a color shift (for example post #48), as below: !post #38", "Eyes with a color shift, as below"),
    ("h4. See also\n* [[hug]]", ""),
    ("* !post #7", ""),
    ("A uniform which consists of:\r\n* [[Blazer]]\r\n* !post #7\r\n* [[Necktie]]", "A uniform which consists of: Blazer, Necktie"),
    ("A hat.\r\n* [[cap]]\r\n* [[beret]]", "A hat."),
])
def test_wiki_text_keeps_only_the_meaning(body, text):
    assert build.shorten(build.wiki_text(body)) == text


@pytest.mark.parametrize("text, short", [
    ("Danbooru tag 'hug' (also known as ハグ). Two people hug.", "Two people hug."),
    ("Danbooru tag 'sweet pea'", ""),
    ("Danbooru tag 'sweet pea' (also known as スイートピー)", ""),
    ("Danbooru tag 'bonsai'. A small tree.\nH4. Examples post #1, post #2, post #3", "A small tree."),
    ("A section, such as post #1, post #2 or post #3; not a cut.", "A section; not a cut."),
    ("A <i>dianzi</i>, see {{hat gold}} and [the page](https://example.com).", "A dianzi, see hat gold and the page."),
    ("A fist () in a palm. See post #1.", "A fist in a palm."),
    ("Ambiguous tag.", ""),
    ("Use cardigan instead.", "Use cardigan instead."),
])
def test_shorten(text, short):
    assert build.shorten(text) == short


def test_fetch_wiki_asks_for_100_at_once_and_a_title_with_a_comma_alone(monkeypatch):
    asked = []

    def get(client, query):
        names = query.get("search[title_comma]", "").split(",") if "search[title_comma]" in query else [query["search[title]"]]
        asked.append(len(names))
        return [{"title": t, "body": "" if t == "t0" else f"Text of [[{t}]]."} for t in names]

    monkeypatch.setattr(build, "_get", get)
    monkeypatch.setattr(build.time, "sleep", lambda s: None)
    found = build.fetch_wiki([*(f"t{i}" for i in range(150)), "yes,_no"])
    assert asked == [100, 50, 1]
    assert "t0" not in found and "yes,_no" in found and len(found) == 150


def test_a_pointer_to_other_tags_is_no_meaning():
    assert not build.says_something("See also grabbing own ankles")
    assert not build.says_something("")
    assert not build.says_something("Ambiguous tag.")
    assert not build.says_something("Use cardigan instead.")
    assert build.says_something("Seen from behind.") and build.says_something("See-through clothes.")


def test_the_wiki_fills_only_what_is_missing_and_follows_a_rename(monkeypatch):
    asked = []

    def fetch(tags):
        asked.append(tags)
        return {t: f"Text of {t}." for t in tags if t in ("lotus_position", "qipao")}

    monkeypatch.setattr(build, "fetch_wiki", fetch)
    monkeypatch.setattr(build.vocab, "default", lambda: type("V", (), {"aliases": {"qipao": "china dress"}})())
    descriptions = {"hug": "Two people hug."}
    build.fill_from_wiki(["hug", "lotus_position", "china_dress", "guilt"], descriptions)
    assert asked == [["lotus_position", "china_dress", "guilt"], ["qipao"]]
    assert descriptions["lotus_position"].startswith("Danbooru tag 'lotus position'. ")
    assert {t: build.shorten(d) for t, d in descriptions.items()} == {"hug": "Two people hug.", "lotus_position": "Text of lotus_position.", "china_dress": "Text of qipao."}
