"""Many characters at once, with nobody looking: batch.py and judge.py."""
from __future__ import annotations

import io
import json
import re
import threading
from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image
from tagbook_tools import batch, characters, judge
from tagbook_tools.cli import main


def standing(shape=(120, 80)) -> np.ndarray:
    alpha = np.zeros(shape, np.uint8)
    alpha[10:110, 25:55] = 255
    return alpha


def test_a_character_that_is_not_whole_is_left_out():
    assert judge.badly_cut("front", Image.fromarray(standing())) == ""
    speck = standing()
    speck[0:2, 5:7] = 255
    assert judge.badly_cut("front", Image.fromarray(speck)) == ""
    out, two, small, vague = (standing() for _ in range(4))
    out[10:110, 25:] = 255
    two[40:80, 62:74] = 255
    small[60:] = 0
    vague[10:60, 25:55] = 100
    for alpha, said in ((out, "out of the picture"), (two, "another piece"), (small, "of the height"), (vague, "height|not sure"),
                        (standing() * 0, "covers 0%")):
        assert any(each in judge.badly_cut("back", Image.fromarray(alpha)) for each in said.split("|"))
    assert judge.badly_cut("face", Image.fromarray(out)) == ""


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """Two machines that draw what each picture is of. `faults` says what is wrong with a picture, and `lost` the
    machine that does not answer."""
    known = [{"id": i, "name": name, "post_count": 9 - i, "relationships": {"parents": []}}
             for i, name in enumerate(["miku", "reimu", "marisa", "sakuya", "youmu"])]
    studio = SimpleNamespace(asked=[], faults={}, lost=set(), lock=threading.Lock())

    def drawing(comfy, name, view, seed):
        if comfy.url in studio.lost:
            raise ConnectionError("lost")
        with studio.lock:
            studio.asked.append((name, view))
            turn = studio.asked.count((name, view)) - 1
        return f"{name} {view} {turn}".encode()

    def open_mask(comfy, picture):
        name, view, turn = picture.decode().split()
        return Image.fromarray(standing() * (studio.faults.get((name, view), 0) <= int(turn)))

    def keep(comfy, name, picture, made, views=None, mask=None):
        with characters.NOTING:
            made[name] = {"file": name}
            characters.note(made)

    def keep_view(comfy, name, view, picture, made, mask=None):
        with characters.NOTING:
            made[name][view] = 1
            characters.note(made)

    for name, value in {"PICTURES": tmp_path / "pictures.json", "ORIGINALS": tmp_path / "originals", "records": lambda: known,
                        "prompt": lambda one: one["name"], "reference": lambda comfy: "", "remover": lambda comfy: None, "keep": keep,
                        "keep_view": keep_view, "mask": open_mask, "open_mask": lambda comfy, picture, there: there,
                        "draw_view": lambda comfy, files, one, view, front, seed: drawing(comfy, one["name"], view, seed)}.items():
        monkeypatch.setattr(characters, name, value)
    monkeypatch.setattr(characters.Comfy, "draw", lambda comfy, prompt, seed, files, size: drawing(comfy, prompt, "front", seed))
    monkeypatch.setattr(batch, "ready", lambda comfy: {})
    monkeypatch.setattr(Image, "open", lambda held: SimpleNamespace(size=(80, 120)))
    monkeypatch.setattr("tagbook_tools.pictures.time.sleep", lambda seconds: None)
    return studio


def draw(*more: str) -> int:
    return main(["characters", "batch", "--top", "5", "--url", "http://one", "--url", "http://two", *more])


def test_all_are_drawn_once_with_their_views(studio, capsys):
    assert draw("--dry-run") == 0 and not studio.asked and "5 characters to draw" in capsys.readouterr().out
    assert draw() == 0
    made = characters.drawn()
    assert len(made) == 5 and all({"face", "back"} <= set(entry) for entry in made.values())
    assert len(studio.asked) == 15
    assert draw() == 0 and len(studio.asked) == 15


def test_what_is_wrong_is_drawn_again_and_then_left_out_for_good(studio, capsys):
    studio.faults = {("miku", "front"): 1, ("reimu", "front"): 9, ("marisa", "back"): 9}
    assert draw() == 0
    made, count = characters.drawn(), Counter(studio.asked)
    assert "miku" in made and count["miku", "front"] == 2
    assert "reimu" not in made and count["reimu", "front"] == 3 and not count["reimu", "face"]
    assert set(made["marisa"]) == {"file", "face"} and count["marisa", "back"] == 3
    assert "no back: the character covers 0%" in capsys.readouterr().out
    before = len(studio.asked)
    assert draw() == 0 and main(["characters", "views", "--dry-run"]) == 0 and len(studio.asked) == before
    assert "0 to draw" in capsys.readouterr().out
    assert len(list((characters.ORIGINALS / "left out").iterdir())) == 1 + 3 + 3


def test_two_pictures_sent_together_do_not_take_the_place_of_each_other(monkeypatch):
    sent = []

    def answer(request, timeout):
        sent.append(re.search(rb'filename="([^"]+)"', request.data)[1].decode())
        return io.BytesIO(json.dumps({"name": sent[-1]}).encode())

    monkeypatch.setattr("tagbook_tools.pictures.urllib.request.urlopen", answer)
    comfy = characters.Comfy("http://one")
    assert len({comfy.upload(b"a"), comfy.upload(b"b"), comfy.upload(b"a")}) == 2


def test_a_machine_that_is_lost_leaves_its_work_to_the_other(studio):
    studio.lost = {"http://one"}
    assert draw() == 0 and len(characters.drawn()) == 5
    assert len(studio.asked) == 15


def test_one_that_was_stopped_in_the_middle_goes_on_and_what_a_person_did_stays(studio, capsys):
    characters.note({"miku": {"file": "miku", "face": 1}, "reimu": {"file": "reimu", "face": 1}, "marisa": {"file": "marisa"}})
    characters.write_whole(characters.original_of("miku"), b"miku front 0")
    characters.write_whole(characters.original_of("reimu"), b"reimu front 0")
    batch.take_off(["reimu"], ["back"])
    assert draw() == 0
    assert [each for each in studio.asked if each[0] in ("miku", "reimu", "marisa")] == [("miku", "back")]
    assert "1 left as they are, the originals" in capsys.readouterr().out   # marisa's front came from another computer


def test_the_views_can_come_on_different_days(studio, capsys):
    studio.faults = {("reimu", "front"): 9, ("marisa", "face"): 9}
    assert draw("--views", "face", "back") == 0 and not studio.asked
    assert "5 have no front yet" in capsys.readouterr().out
    assert draw("--views", "front") == 0
    assert {view for _, view in studio.asked} == {"front"} and set(characters.drawn()) == {"miku", "marisa", "sakuya", "youmu"}
    before = len(studio.asked)
    assert draw("--views", "front") == 0 and len(studio.asked) == before
    assert draw("--views", "face", "front") == 0
    assert {view for _, view in studio.asked[before:]} == {"face"}
    before = len(studio.asked)
    assert draw("--dry-run") == 0 and "\n4 back\n" in capsys.readouterr().out
    assert draw() == 0
    assert sorted(studio.asked[before:]) == [(name, "back") for name in ("marisa", "miku", "sakuya", "youmu")]
    assert "face" not in characters.drawn()["marisa"]   # left out once, it is not tried each time
    before = len(studio.asked)
    assert draw() == 0 and len(studio.asked) == before


def test_only_people_when_asked(studio, capsys):
    look = {"miku": ("1girl", ["aqua_hair"]), "reimu": ("1girl", []), "marisa": ("1boy", []), "sakuya": ("1girl", ["blue_eyes"]), "youmu": (None, [])}
    for one in characters.records():
        one["gender"], one["characteristics"] = look[one["name"]]
    assert draw("--people", "--views", "front") == 0
    assert "3 passed over" in capsys.readouterr().out and set(characters.drawn()) == {"miku", "marisa"}
    assert draw("--people", "--views", "front") == 0 and len(studio.asked) == 2
    assert draw("--views", "front") == 0 and len(characters.drawn()) == 5   # they were not written down as left out


def test_a_wrong_way_to_ask_is_told(studio):
    for wrong in (["--top", "0"], ["--top", "2", "--pod", "--url", "http://one"], ["--top", "2", "--views", "side"], []):
        with pytest.raises(SystemExit):
            main(["characters", "batch", *wrong])
