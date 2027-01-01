"""The sentences of the Tagbook, and drawing them: sentences.py and pictures.py."""
from __future__ import annotations

import io
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tagbook_tools import pairs, pictures, pods, sentences, show
from tagbook_tools.cli import main

ROOT = Path(__file__).resolve().parents[1]
SKILL = "skills/update-tagbook/SKILL.md"


def line(text: str) -> dict[str, str]:
    return dict(zip(sentences.KEYS, text.rsplit(" | ", 5), strict=True))


def test_the_kept_sentences_are_right_and_in_order():
    items = sentences.read()
    assert sentences.problems(items) == []
    assert [item["tag"] for item in items] == sorted(item["tag"] for item in items)


@pytest.mark.parametrize("person", sentences.settings()["people"])
def test_every_sentence_makes_a_prompt_for_every_person(person):
    for item in sentences.read():
        if item["sentence"] != sentences.NONE:
            made = sentences.prompt(item, person)
            assert item["tag"] in made and not re.search(r"[{}]|\s,|,,", made.replace(item["tag"], "x")), item["tag"]


@pytest.mark.parametrize("text, what", [
    ("hat | F | - | one | green | wears a hat on her head.", "'her' is not true of everyone"),
    ("hat | Z | - | one | green | wears a hat.", "frame"),
    ("hat | F | - | one | red | wears a hat.", "background"),
    ("hat | F | head | one | green | wears a hat.", "gives way"),
    ("hug | U | style | two | green | {person} hugs {other}.", "`style` only gives way"),
    ("nipples | F | style | one | green | is nude.", "`style` only gives way"),
    ("hat | F | - | one | green | wears a hat on {her} head.", "no such slot"),
    ("hat | F | - | one | green | wears a hat on {} head.", "no such slot"),
    ("hat | F | - | one | green | wears a hat on {their head.", "slots"),
    ("hug | U | - | two | green | {person} hugs a friend.", "{person} and {other}"),
    ("tie | U | - | one | green | wears a tie on {collared}.", "two tops"),
    ("socks | B | feet | one | green | wears socks with {short}.", "two pairs"),
    ("ruffles | B | top | one | green | wears a dress with ruffles.", "over the trousers"),
    ("ponytail | F | - | one | green | has the hair tied behind.", "not everyone has hair"),
    ("diving | B | - | one | none | is diving into blue water.", "'diving' in everyday clothes: wear {swim}"),
    ("snow | B | - | two | none | {person} and {other} play in the snow.", "wear {warm} and {o_warm}"),
    ("snow | B | top | two | none | {person} plays in the snow with {other} in {warm}.", "wear {warm} and {o_warm}"),
    ("hat | F | - | one | green | wears a hat", "period"),
    ("hat | F | - | one | green | ?", "keeps its sentence after"),
    ("hat | F | - | one | green | ?wears a hat.", "keeps its sentence after"),
    ("hat | O | - | one | green | a red hat.", "go together"),
    ("sleeping | U | - | one | none | lies with closed eyes.", "wear {sleep}"),
    ("old | F | - | one:grandpa | green | is old.", "who cannot be 'one:grandpa'"),
    ("hug | U | - | two:f | green | {person} hugs {other}.", "who cannot be 'two:f'"),
    ("old | F | - | one:old-woman,old-man | green | is an old man.", "'man' is not true of everyone"),
    ("hug, looking at another | U | - | two | green | hugs another adult.", "{person} and {other}"),
])
def test_a_wrong_line_says_why(text, what):
    assert what in sentences.problem(line(text))


@pytest.mark.parametrize("text", [
    "diving | B | top, legs, feet | one | none | is diving into blue water in {swim}.",
    "tennis ball | U | - | one | green | holds a yellow tennis ball.",   # listed under `everyday`
    "| | | F | eyes | one | green | has both eyes drawn as two lines.",
    "sword | O | - | object | green | a long sword.",
    "sex | - | - | one | none | -",
    "hat | F | - | one | green | ? wears a hat.",
    "old woman | F | - | one:old-woman | green | is an old woman.",
    "old | F | - | one:old-woman, old-man | green | is very old.",
    "hug, looking at another | U | - | two | green | {person} hugs {other}, looking at {other}.",
    "penis on face | F | - | pov | green | has penis on face, the viewer's erect penis resting across the cheek.",
])
def test_a_right_line_passes(text):
    assert sentences.problem(line(text)) is None


def test_a_sexual_prompt_asks_for_explicit_and_not_safe():
    smile = sentences.prompt(line("smile | F | - | one | green | smiles."), "young-woman")
    sex = sentences.prompt(line(
        "sex | C | top, legs | two | none | sex, both nude, {person} and {other} joined at the hips."),
        "young-woman")
    assert ", safe," in smile and "explicit" not in smile
    assert ", explicit," in sex and ", safe," not in sex
    assert "black t-shirt" not in sex and "dark blue jeans" not in sex
    face = sentences.prompt(line(
        "penis on face | F | - | pov | green | has penis on face, the viewer's erect penis resting across the cheek."),
        "young-woman")
    assert ", explicit," in face and ", safe," not in face
    assert ", pov," in face and "1boy" not in face
    assert "young man" not in face


@pytest.mark.parametrize("person", sentences.settings()["people"])
def test_a_line_where_the_style_gives_way_is_a_cartoon_of_the_same_person(person):
    usual = line("x x | F | eyes | one | green | has two black X marks in place of {their} eyes.")
    look, who = sentences.settings()["cartoon"], sentences.person(person)
    made, kept = sentences.prompt({**usual, "gives": "eyes, style"}, person), sentences.prompt(usual, person)
    assert made.startswith(look["quality"]) and f"x x, {look['tags']}, " in made
    assert who["cartoon"]["who"][1:] in made and who["who"] not in made and who["top"] in made
    assert look["tags"] not in kept and who["who"][1:] in kept


def test_a_pair_is_a_cartoon_when_one_of_its_tags_is():
    both = pairs.joined(line("x x | F | eyes, style | one | green | has two black X marks in place of {their} eyes."),
                        line("arms up | C | - | one | green | raises both arms."))
    assert sentences.settings()["cartoon"]["tags"] in sentences.prompt(both, "young-woman")


def test_lines_and_pictures_follow_a_renamed_tag_and_nothing_is_drawn_again(monkeypatch, tmp_path):
    from mcp_danbooru import vocab

    step = vocab.Renamed
    index = vocab.Vocabulary(
        name="x", tags={"qipao": ("general", 9), "hairclip": ("general", 9), "hat": ("general", 9)},
        created=dict.fromkeys(("qipao", "hairclip", "hat"), "2013-02-28"),
        aliases={"china dress": "qipao", "hairpin": "hairclip"},
        history={"china dress": [step("qipao", "2026-07-22", created="2013-02-28", posts=5)],
                 "qipao": [step("china dress", "2013-02-16", "2026-07-22")],
                 "hairpin": [step("hairclip", "2026-05-30", created="2013-02-28", posts=5)]})
    monkeypatch.setattr(vocab, "default", lambda: index)
    monkeypatch.setattr(sentences, "SENTENCES", tmp_path / "sentences.txt")
    monkeypatch.setattr(pictures, "MANIFEST", tmp_path / "pictures.json")
    monkeypatch.setattr(sentences, "tags", lambda: {tag: {"posts": 9, "with": ["qipao"] if tag != "qipao" else []} for tag in index.tags})
    lines = [line(f"{tag} | F | - | one | green | wears a {tag}.") for tag in
             ("china dress", "china dress, hat", "hairclip", "hairpin", "hat")]
    (tmp_path / "sentences.txt").write_text("# head\n")
    sentences.write(lines)
    pictures.write_manifest({"young-woman": {
        item["tag"]: {"file": f"{item['tag']}-1", **pictures.made_of(item, "young-woman")}
        for item in (*lines, pairs.joined(lines[0], lines[2]))}})   # one has no line of its own

    assert pictures.follow_names() == [("china dress", "qipao"), ("china dress, hat", "hat, qipao"), ("hairpin", "hairclip")]
    assert {item["tag"]: item["sentence"] for item in sentences.read()} == {
        "qipao": "wears a china dress.", "hat, qipao": "wears a china dress, hat.", "hairclip": "wears a hairclip.", "hat": "wears a hat."}
    drawn = pictures.manifest()
    assert {tag: entry["file"] for tag, entry in drawn["young-woman"].items()} == {
        "qipao": "china dress-1", "hat, qipao": "china dress, hat-1",
        "hairclip, qipao": "china dress, hairclip-1", "hairclip": "hairclip-1", "hat": "hat-1"}
    assert not list(pictures.jobs(["young-woman"], drawn))
    assert pictures.follow_names() == []


def forget() -> None:
    """What a new run of the command would read again."""
    for kept in (sentences.tags, show.lines, show.waiting, show.gone):
        kept.cache_clear()


@pytest.fixture
def kept(tmp_path, monkeypatch):
    """A Tagbook of a few tags, in place of the real one."""
    for name, text in {
        "sentences.txt": "# tag | frame | gives way | who | background | sentence\n"
                         "beard | F | beard | one | green | has a long beard.\n"
                         "hat | F | - | one | green | wears a red hat.\n"
                         "sword | O | - | object | green | a long sword.\n",
        "tags.json": json.dumps({"beard": {"posts": 50, "group": "Hair", "who": "m"},
                                 "hat": {"posts": 90, "group": "Headwear"}, "sword": {"posts": 70, "group": "Weapons"},
                                 "scarf": {"posts": 60, "group": "Neckwear"}, "rare": {"posts": 5, "group": "Hair"},
                                 "lewd": {"posts": 99, "group": "Sex", "sexual": True}})}.items():
        (tmp_path / name).write_text(text, encoding="utf-8", newline="\n")   # as the real ones, also on Windows
    monkeypatch.setattr(sentences, "SENTENCES", tmp_path / "sentences.txt")
    monkeypatch.setattr(sentences, "TAGS", tmp_path / "tags.json")
    monkeypatch.setattr(pictures, "MANIFEST", tmp_path / "pictures.json")
    forget()
    yield tmp_path
    forget()


def test_missing_includes_the_sexual_and_leaves_out_the_rare(kept):
    assert sentences.missing(10) == ["lewd", "scarf"]


def add(kept, text: str) -> int:
    (kept / "new.txt").write_text(text, encoding="utf-8")
    return main(["sentences", "add", str(kept / "new.txt")])


def test_add_puts_lines_in_order_or_adds_none(kept, capsys):
    scarf = "scarf | U | - | one | green | wears a red scarf.\n"
    before = sentences.SENTENCES.read_bytes()
    for wrong in ("cape | U | - | one | green | wears a cape.\n", scarf,
                  "hat | F | - | one | green | wears a hat on his head.\n"):
        assert add(kept, scarf + wrong) == 1
        assert sentences.SENTENCES.read_bytes() == before
    assert add(kept, scarf + "beard | F | beard | one | green | has a short beard.\n"
               + "lewd | U | - | one | green | is lewd.\n") == 0
    assert "2 lines added, 1 replaced" in capsys.readouterr().out
    assert [item["tag"] for item in sentences.read()] == ["beard", "hat", "lewd", "scarf", "sword"]
    assert b"\r" not in sentences.SENTENCES.read_bytes()


@pytest.mark.parametrize("data, what", [("chapéu".encode("latin-1"), "not UTF-8"), (b"", "no lines")])
def test_a_file_that_cannot_be_read_says_so(kept, capsys, data, what):
    (kept / "new.txt").write_bytes(data)
    assert main(["sentences", "add", str(kept / "new.txt")]) == 1
    assert what in capsys.readouterr().err


def test_a_mark_at_the_start_of_the_file_does_not_count(kept):
    assert add(kept, "\ufeffhat | F | - | one | green | wears a big hat.\n") == 0


def with_pair(kept) -> None:
    known = json.loads((kept / "tags.json").read_text(encoding="utf-8"))
    known["hat"]["with"] = ["scarf", "sword"]
    (kept / "tags.json").write_text(json.dumps(known), encoding="utf-8")
    forget()


def said(capsys, *asked: str) -> str:
    forget()
    capsys.readouterr()
    assert main(["show", *asked]) == 0
    return capsys.readouterr().out


def test_show_says_how_a_tag_stands(kept, capsys):
    add(kept, "rare | - | - | one | none | -\n")
    pictures.write_manifest({"anyone": {"sword": pictures.made_of(line("sword | O | - | object | green | a long sword."), "young-woman")}})
    for tag, what in {"hat": "to draw, no picture yet", "sword": "drawn, of anyone", "scarf": "none yet: write one",
                      "rare": "none, decided with `-`", "lewd": "none yet: write one", "beard": "nobody who is drawn now"}.items():
        assert what in said(capsys, tag), tag
    assert said(capsys, "HAT").startswith("hat\n")
    with pytest.raises(SystemExit):
        main(["show"])
    assert main(["show", "hat,"]) == 1


def test_show_says_when_a_picture_is_behind(kept, monkeypatch, capsys):
    hat = pictures.made_of(line("hat | F | - | one | green | wears a red hat."), "young-woman")
    pictures.write_manifest({"young-woman": {"hat": {**hat, "made_of": "other"}, "beard": hat}})
    assert "drawn, but the person or the model changed: `tagbook draw --look`" in said(capsys, "hat")
    assert "no line asks for it now" in said(capsys, "beard")


def test_show_says_how_a_pair_stands(kept, capsys):
    with_pair(kept)
    assert "scarf has no sentence" in said(capsys, "scarf, hat")
    assert "sword is not of one person" in said(capsys, "hat, sword")
    assert "not asked for" in said(capsys, "beard, hat")
    add(kept, "scarf | U | - | one | green | wears a red scarf.\n")
    out = said(capsys, "scarf,hat")
    assert "wears a red hat, and wears a red scarf. (from both tags)" in out and "to draw" in out
    add(kept, "hat, scarf | - | - | one | none | -\n")
    assert "none, decided with `-`" in said(capsys, "hat, scarf")
    add(kept, "hat, sword | U | - | one | green | wears a red hat and lifts a sword.\n")
    assert "(its own)" in said(capsys, "hat, sword")   # which is what lets it be drawn
    assert main(["show", "hat, hat"]) == 1 and main(["show", "hat, scarf, sword"]) == 1


def test_the_lists_of_show(kept, capsys):
    with_pair(kept)
    add(kept, "rare | - | - | one | none | -\nscarf | - | - | one | none | -\n")
    assert said(capsys, "--where", "no-picture").splitlines()[1:] == ["rare | - | - | one | none | -", "scarf | - | - | one | none | -"]
    assert said(capsys, "--where", "no-picture", "--group", "hair").splitlines()[1:] == ["rare | - | - | one | none | -"]
    assert said(capsys, "--where", "no-picture", "--like", "sca").splitlines()[1:] == ["scarf | - | - | one | none | -"]
    assert "hat | F" in said(capsys, "--where", "to-draw")
    assert said(capsys, "--where", "cannot-draw").splitlines()[1:] == [
        "hat, scarf: scarf has no picture, with `-`", "hat, sword: sword is not of one person"]
    assert main(["show", "--where", "no-picture", "--group", "Nothing"]) == 1
    for wrong in ([], ["hat", "--where", "to-draw"], ["hat", "--group", "Hair"]):
        with pytest.raises(SystemExit):
            main(["show", *wrong])


@pytest.mark.parametrize("coding", ["utf-8", "utf-16"])   # the second is what `>` writes in Windows PowerShell
def test_add_takes_the_lists_of_show(kept, capsys, coding):
    add(kept, "scarf | - | - | one | none | -\n")
    listed = said(capsys, "--where", "no-picture").replace("- | - | one | none | -", "U | - | one | green | wears a red scarf.")
    (kept / "list.txt").write_text(listed, encoding=coding)
    assert main(["sentences", "add", str(kept / "list.txt")]) == 0 and "wears a red scarf." in sentences.SENTENCES.read_text()


def test_the_filters_of_show_and_remove(kept, monkeypatch, capsys):
    with_pair(kept)
    add(kept, "rare | - | - | one | none | -\nscarf | - | - | one | none | -\nhat, scarf | - | - | one | none | -\n")
    monkeypatch.setattr(show, "by_rules", lambda: ({"scarf": "an action", "rare": "about people", "hat": None}, {}))

    def names(where: str, *asked: str) -> list[str]:
        return [re.split(r" \| |:", row)[0] for row in said(capsys, "--where", where, *asked).splitlines()[1:]]

    assert names("no-picture", "--rule", "An action") == ["hat, scarf", "scarf"]   # a pair, by either tag
    assert names("no-picture", "--like", "sc*") == ["hat, scarf", "scarf"] and names("no-picture", "--like", "*, sc*") == ["hat, scarf"]
    assert names("no-picture", "--like", "ca") == ["hat, scarf", "scarf"] and names("no-picture", "--like", "ca*") == []
    assert names("no-picture", "--min-posts", "60") == ["hat, scarf", "scarf"] and names("no-picture", "--min-posts", "61") == []
    assert names("no-picture", "--rule", "about people", "--min-posts", "6") == []   # all of them
    assert names("in-page", "--min-posts", "90") == ["hat", "lewd"]
    assert main(["show", "--where", "in-page", "--rule", "no such"]) == 1 and "a kind of person" in capsys.readouterr().err
    assert remove("--rule", "an action") == 0 and [item["tag"] for item in sentences.read()] == ["beard", "hat", "rare", "sword"]
    assert remove("--min-posts", "0") == 1 and remove("--like", " ") == 1 and remove("--min-posts", "6") == 1 and remove("--min-posts", "5") == 0


def remove(*asked: str) -> int:
    forget()
    return main(["sentences", "remove", *asked])


def test_remove_takes_names_or_what_show_takes(kept, capsys):
    with_pair(kept)
    before = sentences.SENTENCES.read_bytes()
    marks = "rare | - | - | one | none | -\nscarf | - | - | one | none | -\nhat, scarf | - | - | one | none | -\n"
    for asked in (["rare", "Scarf", "scarf,hat"], ["--like", "ar"]):
        add(kept, marks)
        marked = sentences.SENTENCES.read_bytes()
        assert remove(*asked, "--dry-run") == 0 and sentences.SENTENCES.read_bytes() == marked
        capsys.readouterr()
        assert remove(*asked) == 0
        assert "off 2 tags" in (out := capsys.readouterr().out) and "off 1 pairs" in out and "hat, scarf\n" in out
        assert sentences.SENTENCES.read_bytes() == before
    add(kept, marks)
    assert remove("--group", "neckwear") == 0 and [item["tag"] for item in sentences.read()] == ["beard", "hat", "rare", "sword"]
    assert remove("--like", "nothing") == 1
    for wrong in ([], ["rare", "--group", "Hair"]):
        with pytest.raises(SystemExit):
            remove(*wrong)


def fail(*asked: str) -> int:
    forget()
    return main(["sentences", "fail", *asked])


def retry(*asked: str) -> int:
    forget()
    return main(["sentences", "retry", *asked])


def test_fail_keeps_the_sentence_and_retry_asks_for_the_picture_again(kept, capsys):
    add(kept, "scarf | U | - | one | green | wears a red scarf.\n")
    before = sentences.SENTENCES.read_text()
    assert fail("hat", "--dry-run") == 0 and sentences.SENTENCES.read_text() == before
    capsys.readouterr()
    assert fail("hat") == 0
    assert "hat | F | - | one | green | ? wears a red hat." in sentences.SENTENCES.read_text()
    assert "none, could not draw, with `?`" in said(capsys, "hat")
    assert said(capsys, "--where", "failed").splitlines()[1:] == ["hat | F | - | one | green | ? wears a red hat."]
    assert "hat | F" not in said(capsys, "--where", "to-draw")
    assert main(["sentences", "prompt", "hat"]) == 0 and "? wears" not in capsys.readouterr().out
    assert fail("hat") == 1 and "already marked" in capsys.readouterr().out
    assert retry("scarf") == 1 and "is not marked" in capsys.readouterr().out
    assert retry("hat") == 0 and sentences.SENTENCES.read_text() == before
    assert "to draw" in said(capsys, "hat")


def test_fail_takes_the_picture_off_the_list(run, kept, capsys):
    assert run("--only", "hat") == 0
    assert fail("hat") == 0
    capsys.readouterr()
    assert run("--dry-run") == 0
    out = capsys.readouterr().out
    assert "no longer asked for" in out and "hat" in out
    assert run() == 0 and "hat" not in pictures.manifest().get("young-woman", {})
    assert retry("hat") == 0
    assert run("--only", "hat") == 0 and "hat" in pictures.manifest()["young-woman"]


def test_a_failed_tag_keeps_its_pair_from_being_drawn(kept, capsys):
    with_pair(kept)
    add(kept, "scarf | U | - | one | green | wears a red scarf.\n")
    assert fail("scarf") == 0
    assert "scarf could not be drawn, with `?`" in said(capsys, "hat, scarf")
    assert "hat, scarf: scarf could not be drawn, with `?`" in said(capsys, "--where", "cannot-draw")


def test_remove_takes_all_or_none_and_leaves_sentences_alone(kept, capsys):
    add(kept, "scarf | - | - | one | none | -\n")
    add(kept, "lewd | - | - | one | none | -\n")
    assert remove("--group", "Neckwear", "--like", "") == 1
    assert remove("scarf", "hat", "rare") == 1
    assert remove("lewd") == 0
    out = capsys.readouterr().out
    assert "lewd:" not in out
    assert "hat: has a sentence" in out and "rare: has no line" in out
    assert "lewd" not in {item["tag"] for item in sentences.read()}


def test_each_of_two_people_wears_their_own():
    made = sentences.prompt(line("playing | B | top, legs, feet | two | none | "
                                 "{person} in {swim} plays with {other} in {o_swim}."), "young-woman")
    people = sentences.settings()["people"]
    assert people["young-woman"]["swim"] in made and people["young-man"]["swim"] in made
    assert people["young-man"]["top"] not in made and people["young-woman"]["top"] not in made


def test_file_names_are_legal_and_different():
    tags = sentences.tags()
    names = {pictures.file_name(tag) for tag in tags}
    assert len(names) == len(tags)
    assert all(re.fullmatch(r"[a-z0-9-]{1,80}", name) for name in names)


# --------------------------------------------------------------------------- drawing

def ground_of(graph: dict) -> str:
    said = graph["prompt"]["inputs"]["text"]
    return next((ground for ground in sentences.GROUNDS if f"{ground} background" in said), "none")


class Fake(BaseHTTPRequestHandler):
    """A ComfyUI that draws a red square on the ground the prompt asks for."""
    asked: list[dict] = []
    #: The grounds on which it paints a hole of nearly their color in what it draws.
    holes: tuple[str, ...] = ()
    #: What it says to the next ones it is asked to draw: "lost", "error" or a number of HTTP.
    says: list = []

    def log_message(self, *args):
        pass

    def answer(self, data: bytes, code: int = 200):
        self.send_response(code)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        from PIL import Image, ImageDraw
        if self.path.startswith("/object_info/"):
            node = self.path.rsplit("/", 1)[1]
            field, names = {"UNETLoader": ("unet_name", ["x.safetensors", "NovaAnimeAMV8029B.safetensors"]),
                            "LoraLoaderModelOnly": ("lora_name", ["ANIMA\\Utility\\anima-turbo-lora-v0.2-40-blocks.safetensors"]),
                            "CLIPLoader": ("clip_name", ["qwen_3_06b_base.safetensors"]),
                            "VAELoader": ("vae_name", ["qwen_image_vae.safetensors"])}[node]
            # Both of the ways ComfyUI has of listing them.
            takes = [names] if node != "VAELoader" else ["COMBO", {"options": names}]
            return self.answer(json.dumps({node: {"input": {"required": {field: takes}}}}).encode())
        if self.path == "/system_stats":
            return self.answer(b'{"system": {}, "devices": [{"name": "a card"}]}')
        if self.path == "/queue":
            return self.answer(b'{"queue_running": [], "queue_pending": []}')
        if self.path.startswith("/history/"):
            number = self.path.rsplit("/", 1)[1]
            if Fake.asked[int(number)] == "error":
                return self.answer(json.dumps({number: {"status": {"status_str": "error"}}}).encode())
            image = {"filename": number, "subfolder": "", "type": "temp"}
            return self.answer(json.dumps({number: {"status": {"status_str": "success", "completed": True},
                                                    "outputs": {"out": {"images": [image]}}}}).encode())
        number = int(re.search(r"filename=(\d+)", self.path)[1])
        ground = ground_of(Fake.asked[number])
        color, close = {"green": ((20, 200, 60), (60, 120, 70)), "blue": ((20, 60, 220), (60, 70, 140)),
                        "white": ((255, 255, 255), None)}[ground]
        made = Image.new("RGB", (896, 1152), color)
        draw = ImageDraw.Draw(made)
        draw.rectangle((250, 300, 650, 900), fill=(200, 30, 30))
        if ground in Fake.holes:
            draw.rectangle((350, 400, 550, 700), fill=close)
            draw.rectangle((445, 300, 455, 400), fill=color)   # open to the ground by a slit
        held = io.BytesIO()
        made.save(held, "png")
        self.answer(held.getvalue())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        says = Fake.says.pop(0) if Fake.says else None
        if says == "lost":
            self.close_connection = True
            return self.connection.close()
        if isinstance(says, int):
            return self.answer(b"no such node", says)
        Fake.asked.append(says or body["prompt"])
        self.answer(json.dumps({"prompt_id": str(len(Fake.asked) - 1)}).encode())


@pytest.fixture
def run(kept, monkeypatch):
    Fake.asked, Fake.holes, Fake.says = [], (), []
    monkeypatch.setattr(pictures.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(pictures, "AT_ONCE", 1)   # in order
    server = HTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield lambda *args: main(["draw", *args, "--url", f"http://127.0.0.1:{server.server_port}",
                                "--folder", str(kept / "pictures")])
    server.shutdown()
    server.server_close()


def test_draw_makes_what_is_missing_and_then_only_what_changed(run, kept, monkeypatch, capsys):
    from PIL import Image
    assert run() == 0   # not the beard: the young woman has none
    found = pictures.manifest()
    assert {who: list(tags) for who, tags in found.items()} == {"anyone": ["sword"], "young-woman": ["hat"]}
    hat = found["young-woman"]["hat"]
    # Closed after it: Windows does not let a file that is open be drawn again.
    with Image.open(kept / "pictures" / "young-woman" / "h" / f"{hat['file']}.avif") as cut:
        assert cut.mode == "RGBA" and hat["side"] == ""
        assert abs(cut.width / cut.height - 401 / 601) < .02   # only the square is left
    assert (kept / "pictures" / "young-woman" / "original" / f"{hat['file']}.jpg").is_file()
    assert len(list((kept / "pictures" / "sheets").iterdir())) == 1

    drawn = len(Fake.asked)
    assert run() == 0 and len(Fake.asked) == drawn

    add(kept, "hat | F | - | one | green | wears a blue hat.\n")
    capsys.readouterr()
    assert run("--dry-run") == 0 and "the sentence changed: 1 (hat)" in capsys.readouterr().out
    assert run() == 0 and len(Fake.asked) == drawn + 1

    changed = json.loads(json.dumps(sentences.settings()))
    changed["people"]["young-woman"]["top"] = "a white shirt"
    changed["model"]["files"]["vae"]["name"] = "another"   # the name of a file does not make it another picture
    monkeypatch.setattr(sentences, "settings", lambda: changed)
    assert run("--dry-run") == 0 and "only with --look, the person or the model changed: 1" in capsys.readouterr().out
    changed["model"]["files"]["vae"]["name"] = "qwen_image_vae.safetensors"
    assert run() == 0 and len(Fake.asked) == drawn + 1
    assert run("--look") == 0 and len(Fake.asked) == drawn + 2


def test_a_picture_the_cut_damages_is_drawn_on_the_other_color(run, capsys):
    Fake.holes = ("green",)
    assert run("--only", "hat") == 0
    assert [ground_of(graph) for graph in Fake.asked] == ["green", "blue"]
    assert pictures.manifest()["young-woman"]["hat"]["side"] == ""


def test_a_picture_no_color_can_cut_is_drawn_whole(run, kept):
    from PIL import Image
    Fake.holes = ("green", "blue")
    assert run("--only", "hat") == 0
    assert [ground_of(graph) for graph in Fake.asked] == ["green", "blue", "white"]
    hat = pictures.manifest()["young-woman"]["hat"]
    whole = Image.open(kept / "pictures" / "young-woman" / "h" / f"{hat['file']}.avif")
    assert hat["side"] == "full" and whole.size == (560, 720)


def test_a_person_on_the_floor_is_never_cut_off_blue(run, kept):   # the shadow has the color of clothes
    add(kept, "hat | B | - | one | green | wears a hat.\n")
    Fake.holes = ("green",)
    assert run("--only", "hat") == 0
    assert [ground_of(graph) for graph in Fake.asked] == ["green", "white"]
    assert pictures.manifest()["young-woman"]["hat"]["side"] == "full"
    assert "use white" in sentences.problem(dict(zip(sentences.KEYS, ("hat", "B", "-", "one", "blue", "wears a hat."))))


def test_a_loose_piece_stays_and_a_sparkle_does_not():
    from PIL import Image, ImageDraw

    from tagbook_tools import cutout
    made = Image.new("RGB", (896, 1152), (70, 180, 70))
    draw = ImageDraw.Draw(made)
    draw.rectangle((300, 300, 700, 900), fill=(200, 30, 30))
    draw.rectangle((0, 100, 150, 200), fill=(250, 250, 250))     # a balloon, at the edge
    draw.rectangle((800, 100, 830, 130), fill=(250, 250, 90))
    found = cutout.cut(made, "green", feet=False)
    assert found.good and found.side == ""                       # the edge cuts the balloon, not the subject
    assert abs(found.picture.width - 701) < 4 and abs(found.picture.height - 801) < 4


def test_clothes_near_the_color_of_the_ground_are_missed_when_they_go_away_with_it():
    from PIL import Image, ImageDraw

    from tagbook_tools import cutout
    made = Image.new("RGB", (896, 1152), (70, 180, 70))
    draw = ImageDraw.Draw(made)
    draw.rectangle((250, 200, 650, 700), fill=(200, 30, 30))
    draw.rectangle((250, 700, 650, 1151), fill=(80, 130, 80))   # a green skirt, down to the edge
    assert not cutout.cut(made, "green", feet=False).good
    draw.rectangle((250, 700, 650, 1151), fill=(30, 30, 120))
    assert cutout.cut(made, "green", feet=False).good


def test_what_fails_once_is_tried_again(run):
    Fake.says = ["lost", 500]
    assert run("--only", "hat") == 0
    Fake.says = ["error"]
    assert run("--only", "sword") == 0
    assert set(pictures.manifest()) == {"young-woman", "anyone"}


def test_a_refused_workflow_stops_at_once(run, capsys):
    Fake.says = [400, "lost"]
    assert run() == 1
    assert "refused the workflow: no such node" in capsys.readouterr().err and Fake.says == ["lost"]


def test_three_failures_in_a_row_stop_the_run_and_what_was_drawn_has_its_sheet(run, kept, capsys):
    tags = json.loads(sentences.TAGS.read_text(encoding="utf-8"))
    for i in range(6):
        tags[f"tie {i}"] = {"posts": 40 - i, "group": "Neckwear"}
    sentences.TAGS.write_text(json.dumps(tags), encoding="utf-8")
    sentences.tags.cache_clear()
    add(kept, "".join(f"tie {i} | U | - | one | green | wears a red tie.\n" for i in range(6)))
    Fake.says = [None, None] + ["lost"] * 3
    assert run() == 1
    said = capsys.readouterr()
    assert "three failed in a row" in said.err and "6 left: run it again" in said.out and Fake.says == []
    assert sum(map(len, pictures.manifest().values())) == 2
    assert len(list((kept / "pictures" / "sheets").iterdir())) == 1


def test_a_live_machine_draws_what_a_dead_one_could_not(run, kept, capsys, monkeypatch):
    monkeypatch.setattr(pictures, "AT_ONCE", 2)
    add(kept, "scarf | U | - | one | green | wears a red scarf.\nrare | F | - | one | green | wears a red mask.\n")
    dead = pictures.Comfy("http://127.0.0.1:9")
    kinds = ("diffusion_model", "lora", "text_encoder", "vae")
    machines, ready = pictures.machines, pictures.ready
    monkeypatch.setattr(pictures, "ready", lambda comfy: dict.fromkeys(kinds, "x") if comfy is dead else ready(comfy))
    monkeypatch.setattr(pictures, "machines", lambda args: [dead, *machines(args)])
    assert run() == 0
    said = capsys.readouterr()
    assert "4 drawn, 0 failed" in said.out and "127.0.0.1:9" in said.err


def test_what_comfyui_cannot_draw_is_left_behind(run, capsys):
    Fake.says = ["error", None, "error", "error"]   # the hat, the sword, and the hat again
    assert run() == 1
    assert "1 drawn, 1 failed: hat" in capsys.readouterr().out and Fake.says == []


def test_drawing_with_no_pods_says_so(kept, monkeypatch, capsys):
    monkeypatch.setattr(pods, "KEPT", kept / "pod.json")
    assert main(["draw", "--pod"]) == 1
    assert "no pods were rented" in capsys.readouterr().err


def test_it_stops_by_itself(run, capsys):
    assert run("--minutes", "0") == 1
    assert "2 left: run it again to go on" in capsys.readouterr().out and not Fake.asked


def test_a_model_that_is_not_there_is_named(run, monkeypatch, capsys):
    changed = json.loads(json.dumps(sentences.settings()))
    changed["model"]["files"]["vae"]["name"] = "another.safetensors"
    monkeypatch.setattr(sentences, "settings", lambda: changed)
    monkeypatch.setattr(pictures, "settings", lambda: changed)
    assert run() == 1 and not Fake.asked
    assert "does not have another.safetensors: `tagbook model" in capsys.readouterr().err


def test_a_stopped_run_goes_on_from_there(run, kept, monkeypatch, capsys):
    make = pictures.make

    def stopped(comfy, files, job, folder):
        if job.tag == "sword":
            raise KeyboardInterrupt
        return make(comfy, files, job, folder)

    monkeypatch.setattr(pictures, "make", stopped)
    assert run() == 1
    assert "stopped" in capsys.readouterr().out and len(list((kept / "pictures" / "sheets").iterdir())) == 1
    monkeypatch.setattr(pictures, "make", make)
    assert run() == 0 and "1 drawn, 0 failed" in capsys.readouterr().out


def test_two_tags_are_drawn_together_from_the_lines_of_both(run, kept, capsys):
    known = json.loads((kept / "tags.json").read_text(encoding="utf-8"))
    known["hat"]["with"] = ["scarf"]
    (kept / "tags.json").write_text(json.dumps(known), encoding="utf-8")
    sentences.tags.cache_clear()
    add(kept, "scarf | U | - | one | green | wears a red scarf.\n")
    assert main(["sentences", "prompt", "hat, scarf"]) == 0
    assert "wears a red hat, and wears a red scarf." in capsys.readouterr().out
    assert run("--only", "hat, scarf") == 0 and set(pictures.manifest()["young-woman"]) == {"hat, scarf"}
    # A line of its own takes the place of that one, or leaves the pair without a picture.
    assert add(kept, "hat, scarf | U | - | one | green | wears a red hat and a red scarf.\n") == 0
    capsys.readouterr()
    assert run("--dry-run") == 0 and "the sentence changed: 1 (hat, scarf)" in capsys.readouterr().out
    add(kept, "hat, scarf | - | - | one | none | -\n")
    assert run() == 0 and set(pictures.manifest()["young-woman"]) == {"hat", "scarf"}
    assert add(kept, "hat, scarf | U | - | two | green | {person} wears a red hat beside {other}.\n") == 0
    capsys.readouterr()
    assert main(["sentences", "prompt", "hat, scarf"]) == 0
    assert "1girl, 1boy, adult" in capsys.readouterr().out
    add(kept, "hat, scarf | - | - | one | none | -\n")
    assert add(kept, "beard, hat | U | - | one | green | wears a red hat.\n") == 1   # the page does not suggest it


@pytest.mark.parametrize("a, b, wanted", [
    ("smile | F | - | one | green | smiles.", "arms up | C | - | one | blue | has {their} arms up.",
     "arms up, smile | C | - | one | blue | smiles, and has {their} arms up."),
    ("smile | F | - | one | green | smiles.", "sitting | B | legs | one | blue | sits on a chair.",
     "sitting, smile | B | legs | one | white | smiles, and sits on a chair."),   # the floor shows
    ("bald | F | hair | one | green | is bald.", "ponytail | F | hair | one | green | has a ponytail.", None),
    ("sword | O | - | object | green | a sword.", "smile | F | - | one | green | smiles.", None),
    ("rain | F | - | one | none | stands in the rain.", "smile | F | - | one | green | smiles.", None),
    ("smile | - | - | one | none | -", "wink | F | - | one | green | winks.", None)])
def test_the_line_of_a_pair(a, b, wanted):
    made = pairs.joined(line(a), line(b))
    assert made == (line(wanted) if wanted else None)


def test_a_picture_no_line_asks_for_leaves_the_list(run, kept, capsys):
    assert run() == 0
    add(kept, "hat | - | - | one | none | -\n")
    capsys.readouterr()
    assert run("--dry-run") == 0 and "takes them off the list: 1 (hat)" in capsys.readouterr().out
    assert run() == 0
    assert pictures.manifest() == {"young-woman": {}, "anyone": pictures.manifest()["anyone"]}


def test_a_tag_of_one_age_is_drawn_only_on_who_has_it(kept):
    add(kept, "scarf | F | - | one:old-woman,young-man | green | wears a red scarf.\nbeard | F | beard | one:old-man | green | has a long beard.\n")
    drawn = {person: {item["tag"] for who, _, item in pictures.asked([person]) if who == person}
             for person in ("young-woman", "old-woman", "young-man", "old-man")}
    assert drawn == {"young-woman": {"hat"}, "old-woman": {"hat", "scarf"}, "young-man": {"hat", "scarf"},
                     "old-man": {"hat", "beard"}}


def test_the_prompt_shown_is_of_someone_who_has_the_tag(kept, capsys):
    add(kept, "scarf | F | - | one:old-woman | green | wears a red scarf.\n")
    for tag, who in {"scarf": "old woman", "beard": "1boy", "hat": "1girl, solo, adult"}.items():
        capsys.readouterr()
        assert main(["sentences", "prompt", tag]) == 0 and who in capsys.readouterr().out


def test_again_draws_what_did_not_change(run):
    assert run() == 0
    drawn = len(Fake.asked)
    assert run("--only", "hat", "--again") == 0 and len(Fake.asked) == drawn + 1


def test_no_disk_no_drawing(run, monkeypatch, capsys):
    monkeypatch.setattr(pictures, "free", lambda folder: 1.0)
    assert run() == 1
    assert "only 1.0 GB free" in capsys.readouterr().err and not Fake.asked


def test_draw_refuses_more_than_was_agreed(run, capsys):
    assert run("--up-to", "1") == 1
    assert "2 pictures to draw, more than 1" in capsys.readouterr().err and not Fake.asked


def test_the_kept_pictures_are_of_kept_sentences():
    lines = {item["tag"] for item in sentences.read() if sentences.asks(item)}
    lines |= {item["tag"] for item, _ in pairs.lines()}
    for tags in pictures.manifest().values():
        assert tags.keys() <= lines


def test_both_places_of_the_skill_say_the_same():
    """Agents look for skills in one or the other: the second only points to the first."""
    heads = [(ROOT / place / SKILL).read_text(encoding="utf-8").split("---")[1] for place in (".agents", ".claude")]
    assert heads[0] == heads[1]


# --------------------------------------------------------------------------- looking a tag up

def a_post(number: int, tags: str = "1girl hat", artist: str | None = None) -> dict:
    url = f"https://cdn.test/{number}.jpg"
    return {"id": number, "tag_string": tags, "tag_string_artist": f"artist_{number}" if artist is None else artist,
            "media_asset": {"variants": [{"type": "180x180", "url": "small"}, {"type": "360x360", "url": url}]}}


@pytest.fixture
def danbooru(monkeypatch, tmp_path):
    """Stands in for the site: `found` are its posts, `asked` what was asked of it."""
    from types import SimpleNamespace

    import httpx
    from PIL import Image
    site, held = SimpleNamespace(found=[], asked=[], too_many=False), io.BytesIO()
    Image.new("RGB", (300, 200), "red").save(held, "jpeg")

    def answer(request):
        if request.url.host == "cdn.test":
            return httpx.Response(200, content=held.getvalue())
        site.asked.append(request.url.params["tags"])
        if site.too_many and "order:" in site.asked[-1]:
            return httpx.Response(500)
        return httpx.Response(200, json=site.found)

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: client(**kw, transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(sentences, "DELAY", 0)
    monkeypatch.setattr(sentences, "LOOKED", tmp_path)
    return site


def test_look_leaves_a_sheet_of_posts_of_one_person_first(danbooru, capsys, tmp_path):
    from PIL import Image
    hidden = {**a_post(5), "media_asset": {}}
    danbooru.found = [a_post(1, "2girls hat"), a_post(2, "solo hat"), a_post(3, "solo hat", artist="artist_2"),
                      a_post(4, "solo loli"), a_post(6, "2girls lolita_fashion hololive"), hidden]
    assert main(["sentences", "look", "shaka_sign"]) == 0
    said = capsys.readouterr().out
    assert sentences.meaning("shaka sign") in said and "often with: " in said
    assert re.findall(r"posts/(\d+)", said) == ["2", "4", "1", "6"]
    assert Image.open(tmp_path / "shaka-sign-2.jpg").size == (1080, 768)


def test_look_without_a_rating_filter(danbooru):
    """It asks for all ratings, and takes the newest when there are too many to put in order."""
    danbooru.found, danbooru.too_many = [a_post(1)], True
    assert main(["sentences", "look", "smile"]) == 0
    assert danbooru.asked == ["smile order:score", "smile"]


def test_look_says_when_the_answer_is_broken(danbooru, monkeypatch, capsys):
    def broken(*_):
        raise ValueError("not JSON")
    monkeypatch.setattr(sentences, "posts_of", broken)
    assert main(["sentences", "look", "smile"]) == 1 and "could not get it from Danbooru" in capsys.readouterr().err


def test_look_without_posts_still_tells_the_meaning(danbooru, capsys):
    assert main(["sentences", "look", "haramaki"]) == 0
    assert "band of fabric" in (said := capsys.readouterr().out) and "sheet: none" in said


def test_look_says_when_the_tag_does_not_exist(danbooru, capsys):
    assert main(["sentences", "look", "no such tag here"]) == 1
    assert "not a tag of the Tagbook" in capsys.readouterr().err


def test_look_allows_sexual_tags(danbooru, capsys):
    assert main(["sentences", "look", "sex"]) == 0
    assert danbooru.asked == ["sex order:score"]
    assert "meaning:" in capsys.readouterr().out
