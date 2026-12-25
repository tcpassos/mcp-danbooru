"""The rules of taxonomy.py that a rebuild depends on."""
from __future__ import annotations

import pytest

from tagbook_tools import taxonomy as build_taxonomy
from tagbook_tools.errors import Wrong

FACES = "h4. Emotions\n* [[Smug]]\n* [[Rape face]]\nh4. Meme faces\n* [[Troll face]]\n"


def test_the_face_page_gives_expressions():
    taxonomy = build_taxonomy.build({"face_tags": FACES})
    assert taxonomy["smug"]["kind"] == "expression" and "explicit" not in taxonomy["smug"]
    assert taxonomy["rape face"]["explicit"] is True
    assert "troll face" not in taxonomy


def test_only_a_tag_the_wiki_dropped_is_kept():
    before = {"arm hug": {"kind": "pose"}, "troll face": {"kind": "expression"},
              "gone": {"kind": "pose"}, "old rule": {"kind": "pose", "group": "curated"}}
    taxonomy = {"smug": {"kind": "expression"}}
    kept = build_taxonomy.keep_renamed(
        taxonomy, before, {"arm hug", "troll face", "old rule"}, {"face_tags": FACES})
    assert kept == ["arm hug"] and taxonomy["arm hug"] == {"kind": "pose"}


def test_a_section_that_changed_its_name_stops_the_run_before_it_writes(monkeypatch, tmp_path):
    monkeypatch.setattr(build_taxonomy, "PAGES", [("face_tags", "expression", False, ["emotions", "smile"])])
    monkeypatch.setattr(build_taxonomy, "VOCAB", tmp_path)
    monkeypatch.setattr(build_taxonomy, "fetch_page", lambda title: FACES)
    with pytest.raises(Wrong, match="face_tags: 'smile'"):
        build_taxonomy.run()
    assert not list(tmp_path.iterdir())


def test_the_report_names_the_tags_that_lose_their_kind(monkeypatch, tmp_path):
    monkeypatch.setattr(build_taxonomy, "PAGES", [("face_tags", "expression", False, ["emotions"])])
    monkeypatch.setattr(build_taxonomy, "VOCAB", tmp_path)
    monkeypatch.setattr(build_taxonomy, "fetch_page", lambda title: FACES)
    (tmp_path / "tags.json").write_text('{"tags": [["smug", 0, 5], ["troll_face", 0, 5]]}')
    (tmp_path / "taxonomy.json").write_text('{"troll face": {"kind": "expression", "group": "face_tags"}}')
    before = (tmp_path / "taxonomy.json").read_text()
    assert "Lost their kind (1): troll face" in build_taxonomy.run(dry_run=True)
    assert (tmp_path / "taxonomy.json").read_text() == before
    assert "Lost their kind (1): troll face" in build_taxonomy.run() and "smug" in (tmp_path / "taxonomy.json").read_text()
