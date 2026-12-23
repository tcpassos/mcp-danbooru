"""The rules of scripts/build_taxonomy.py that a rebuild depends on."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "build_taxonomy", Path(__file__).resolve().parents[1] / "scripts" / "build_taxonomy.py")
build_taxonomy = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_taxonomy)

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
