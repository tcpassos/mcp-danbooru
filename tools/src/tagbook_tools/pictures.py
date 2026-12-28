"""Draws the Tagbook's pictures with ComfyUI, from the sentences and the people.

It draws what is missing: a tag with no picture, or a sentence that changed. When a person or the
model changed every picture is to be made again, and that needs --look. It asks nothing of the
machine but ComfyUI, goes on from where it stopped, and leaves contact sheets of what it drew.

The pictures go to pictures/ (not in git). tagbook/pictures.json says what each one was made of, and
is how the other steps know what exists. `tagbook publish` sends them to the dataset on Hugging Face.
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import os
import queue
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import Counter, deque
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from . import model, pairs, pods, sentences
from .errors import Wrong
from .paths import KEPT, ROOT
from .sentences import settings

FOLDER = ROOT / "pictures"
MANIFEST = KEPT / "pictures.json"
#: Whose pictures are the ones with nobody of ours in them: objects and crowds.
ANYONE = "anyone"
WHY = {"new": "no picture yet", "sentence": "the sentence changed", "look": "the person or the model changed",
       "again": "asked again"}
#: Sizes on the page, on a screen of two pixels a point.
SIZES = {"": (560, 720), "small": (260, 334)}
#: What a picture takes on the disk, with its original.
MEGABYTES = .5
SPARE_GIGABYTES = 2
TRIES = 3
#: Pictures asked of a ComfyUI at once: one is drawn, one waits and one is fetched and cut.
AT_ONCE = 3


# --------------------------------------------------------------------------- what to draw

@dataclass(frozen=True)
class Job:
    tag: str
    who: str          # a person of pictures.toml, or ANYONE
    model_of: str     # the person the prompt and the seed come from
    item: tuple       # the line of the tag
    why: str

    @property
    def line(self) -> dict[str, str]:
        return dict(self.item)

    @property
    def name(self) -> str:
        return file_name(self.tag)


def file_name(tag: str) -> str:
    """A name any system takes: `| |` and `:/` are tags."""
    plain = re.sub(r"[^a-z0-9]+", "-", tag.lower()).strip("-")[:60].strip("-") or "tag"
    return f"{plain}-{digest(tag)[:6]}"


def path(who: str, size: str, name: str) -> Path:
    """Where a picture is, in the folder of the pictures and in the dataset. A folder a letter: Hugging
    Face takes 10,000 files in each, and the Tagbook has more tags than that."""
    return Path(who, size, name[0], f"{name}.avif")


def digest(what) -> str:
    if not isinstance(what, (str, bytes)):
        what = json.dumps(what, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(what.encode() if isinstance(what, str) else what).hexdigest()[:12]


def line_of(item: dict[str, str]) -> str:
    return digest(" | ".join(item[key] for key in sentences.KEYS))


def made_of(item: dict[str, str], person: str) -> dict[str, str]:
    """What a picture depends on: the line alone, and the line with the person and the model. The
    files' names are not in it: they change from machine to machine."""
    model = {key: value for key, value in settings()["model"].items() if key != "files"}
    return {"line": line_of(item),
            "made_of": digest([sentences.prompt(item, person), settings()["people"][person]["seed"], model])}


def manifest() -> dict[str, dict[str, dict]]:
    return json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {}


def write_manifest(found: dict[str, dict[str, dict]]) -> None:
    """A line a picture, in order, so that a diff shows what was drawn."""
    people = []
    for who in sorted(found):
        rows = [f"{json.dumps(tag, ensure_ascii=False)}: {json.dumps(found[who][tag], sort_keys=True)}"
                for tag in sorted(found[who])]
        people.append(f"{json.dumps(who)}: {{\n" + ",\n".join(rows) + "\n}")
    write_whole(MANIFEST, ("{\n" + ",\n".join(people) + "\n}\n").encode())


def write_whole(path: Path, data: bytes) -> None:
    """All of the file or none of it: the run can stop at any moment."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_bytes(data)
    os.replace(part, path)


def follow_names() -> list[tuple[str, str]]:
    """Gives the lines and the pictures of tags that were renamed the name of today, and returns the
    (former, new) names. Of several that are one tag now, the one that stays has a picture, or else is
    called as today, or was used the most. A picture keeps its file, and is not drawn again."""
    from mcp_danbooru import vocab
    index, drawn = vocab.default(), manifest()

    def current(tag: str) -> str:   # of a pair, both
        return pairs.name(index.current(each) for each in tag.split(", "))

    def follow(entry: dict, was: dict[str, str], now: dict[str, str], person: str) -> dict:
        model = people[0] if person == ANYONE else person
        old, new = made_of(was, model), made_of(now, model)
        return {key: new[key] if value == old.get(key) else value for key, value in entry.items()}

    before, of = sentences.read(), {}
    for item in before:
        of.setdefault(current(item["tag"]), []).append(item)
    changed = {tag: items for tag, items in of.items() if [item["tag"] for item in items] != [tag]}

    def first(item: dict[str, str]) -> tuple:
        tag, now = item["tag"], current(item["tag"])
        posts = max((step.posts for step in index.history.get(tag, ())), default=0)
        return (not any(tag in tags for tags in drawn.values()), tag != now, -posts, tag)

    lines, moved, people = [], [], settings()["drawn"]
    for tag, items in of.items():
        item = min(items, key=first)
        lines.append({**item, "tag": tag})
        if tag not in changed:
            continue
        moved += [(other["tag"], tag) for other in items if other["tag"] != tag]
        for person, tags in drawn.items():
            entries = {other["tag"]: tags.pop(other["tag"]) for other in items if other["tag"] in tags}
            if entry := entries.get(item["tag"]):
                tags[tag] = follow(entry, item, lines[-1], person)
    if moved:
        # The pairs with no line of their own, whose line comes from the ones of their tags.
        was, now = {item["tag"]: item for item in before}, {item["tag"]: item for item in lines}
        for person, tags in drawn.items():
            for tag in [tag for tag in tags if ", " in tag and tag not in now and current(tag) != tag]:
                entry, new = tags.pop(tag), current(tag)
                old, line = (pairs.joined(*(some[each] for each in name.split(", "))) for some, name in ((was, tag), (now, new)))
                if old and line and new not in tags:
                    tags[new] = follow(entry, old, line, person)
        sentences.write(lines)
        write_manifest(drawn)
    return sorted(moved)


def asked(people: list[str]) -> Iterator[tuple[str, str, dict[str, str]]]:
    """Every picture the sentences ask for: whose it is, the person of the prompt and the line. The
    most used tags come first, and the pairs of tags after them."""
    known = sentences.tags()
    items = [item for item in sentences.read()
             if item["sentence"] != sentences.NONE and item["tag"] in known]
    items.sort(key=lambda item: (-known[item["tag"]]["posts"], item["tag"]))
    for person in people:
        for item in items:
            kind = item["who"].partition(":")[0]
            if kind in ("object", "group"):
                if person == people[0]:
                    yield ANYONE, person, item
            elif sentences.fits(item, person, known[item["tag"]].get("who")):
                yield person, person, item
        for item, both in pairs.lines():
            if sentences.fits(item, person) and all(sentences.fits(each, person, known[each["tag"]].get("who")) for each in both):
                yield person, person, item


def jobs(people: list[str], drawn: dict[str, dict[str, dict]], again: bool = False) -> Iterator[Job]:
    """The ones that are missing or out of date, or all of them."""
    for who, person, item in asked(people):
        now, before = made_of(item, person), drawn.get(who, {}).get(item["tag"])
        if before is None:
            why = "new"
        elif before["line"] != now["line"] and before["made_of"] != now["made_of"]:
            why = "sentence"
        elif before["made_of"] != now["made_of"]:
            why = "look"
        elif again:
            why = "again"
        else:
            continue
        yield Job(item["tag"], who, person, tuple(item.items()), why)


def unasked(people: list[str], drawn: dict[str, dict[str, dict]]) -> list[tuple[str, str]]:
    """The drawn ones that no line asks for any more, of these people and of anyone."""
    wanted = {(who, item["tag"]) for who, _, item in asked(people)}
    return [(who, tag) for who in (ANYONE, *people) for tag in drawn.get(who, {}) if (who, tag) not in wanted]


# --------------------------------------------------------------------------- ComfyUI

class Refused(Exception):
    """ComfyUI could not draw this one."""


class Comfy:
    def __init__(self, url: str, token: str = "") -> None:
        self.url, self.token = url.rstrip("/"), token

    def ask(self, path: str, data: dict | None = None) -> bytes:
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(self.url + path, body, {
            "Content-Type": "application/json", "User-Agent": "mcp-danbooru", "X-Token": self.token})
        with urllib.request.urlopen(request, timeout=60) as answer:
            return answer.read()

    def files(self) -> dict[str, str]:
        """How this machine calls each file of the model."""
        found, lacking = {}, []
        for what, (node, field) in {"diffusion_model": ("UNETLoader", "unet_name"),
                                    "lora": ("LoraLoaderModelOnly", "lora_name"),
                                    "text_encoder": ("CLIPLoader", "clip_name"), "vae": ("VAELoader", "vae_name")}.items():
            takes = json.loads(self.ask(f"/object_info/{node}"))[node]["input"]["required"][field]
            # A list of names, or since the newer nodes, "COMBO" and the list under `options`.
            names = takes[0] if isinstance(takes[0], list) else takes[1]["options"]
            wanted = model.used_name(settings()["model"]["files"][what])
            match = sorted(name for name in names if name.replace("\\", "/").rsplit("/", 1)[-1] == wanted)
            if match:
                found[what] = match[0]
            else:
                lacking.append(wanted)
        if lacking:
            raise Wrong(f"{self.url} does not have {', '.join(lacking)}: `tagbook model <ComfyUI folder>` puts them there")
        return found

    def draw(self, prompt: str, seed: int, files: dict[str, str], size: tuple[int, int] | None = None) -> bytes:
        return self.run(self.graph(prompt, seed, files, size))

    def graph(self, prompt: str, seed: int, files: dict[str, str], size: tuple[int, int] | None = None) -> dict[str, dict]:
        model = settings()["model"]
        wide, high = size or model["size"]

        def node(kind: str, **inputs) -> dict:
            return {"class_type": kind, "inputs": inputs}

        return {
            "model": node("UNETLoader", unet_name=files["diffusion_model"], weight_dtype="default"),
            "turbo": node("LoraLoaderModelOnly", lora_name=files["lora"], strength_model=1.0, model=["model", 0]),
            "clip": node("CLIPLoader", clip_name=files["text_encoder"], type="qwen_image", device="default"),
            "vae": node("VAELoader", vae_name=files["vae"]),
            "prompt": node("CLIPTextEncode", text=prompt, clip=["clip", 0]),
            "nothing": node("CLIPTextEncode", text="", clip=["clip", 0]),
            "empty": node("EmptyLatentImage", width=wide, height=high, batch_size=1),
            "sampler": node("KSampler", seed=seed, steps=model["steps"], cfg=model["cfg"],
                            sampler_name=model["sampler"], scheduler=model["scheduler"], denoise=1.0,
                            model=["turbo", 0], positive=["prompt", 0], negative=["nothing", 0],
                            latent_image=["empty", 0]),
            "decoded": node("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
            "out": node("PreviewImage", images=["decoded", 0])}

    def upload(self, picture: bytes) -> str:
        """Sends a picture to be worked on, and gives what its LoadImage takes. Each has a name of its own: several
        are worked on together, and one must not take the place of another."""
        line = uuid.uuid4().hex
        name = hashlib.sha256(picture).hexdigest()[:24]
        parts = [(f'name="image"; filename="tagbook-{name}.jpg"', picture), ('name="type"', b"temp"), ('name="overwrite"', b"true")]
        body = b"".join(f"--{line}\r\nContent-Disposition: form-data; {head}\r\n\r\n".encode() + data + b"\r\n" for head, data in parts)
        asked = urllib.request.Request(f"{self.url}/upload/image", body + f"--{line}--\r\n".encode(), {
            "Content-Type": f"multipart/form-data; boundary={line}", "User-Agent": "mcp-danbooru", "X-Token": self.token})
        with urllib.request.urlopen(asked, timeout=60) as answer:
            return f"{json.load(answer)['name']} [temp]"

    def run(self, graph: dict[str, dict]) -> bytes:
        """The picture of its node `out`."""
        return self.run_all(graph)[0]

    def run_all(self, graph: dict[str, dict]) -> list[bytes]:
        """All the pictures of its node `out`."""
        try:
            asked = json.loads(self.ask("/prompt", {"prompt": graph}))["prompt_id"]
        except urllib.error.HTTPError as exc:
            if exc.code != 400:
                raise
            # It will not take the next ones either.
            raise Wrong(f"ComfyUI refused the workflow: {exc.read().decode(errors='replace')[:1000]}") from exc
        while True:   # for as long as it is in the queue, which others use too
            time.sleep(.3)
            queue = json.loads(self.ask("/queue"))
            done = json.loads(self.ask(f"/history/{asked}")).get(asked)
            if done and done["status"].get("status_str") == "error":
                raise Refused(json.dumps(done["status"])[-500:])
            if done and done["status"].get("completed"):
                return [self.ask("/view?" + urllib.parse.urlencode(
                    {key: image[key] for key in ("filename", "subfolder", "type")} | {"preview": "jpeg;95"}))
                    for image in done["outputs"]["out"]["images"]]
            if not done and all(each[1] != asked for part in queue.values() for each in part):
                raise Refused("it left the queue without a picture")


# --------------------------------------------------------------------------- drawing

def make(comfy: Comfy, files: dict[str, str], job: Job, folder: Path) -> dict[str, str]:
    """Draws a picture, cuts it, keeps it and gives its entry of the manifest."""
    from PIL import Image

    from . import cutout

    item, seed = job.line, settings()["people"][job.model_of]["seed"]

    def drawn(ground: str) -> tuple[bytes, Image.Image]:
        data = comfy.draw(sentences.prompt(item, job.model_of, ground), seed, files)
        return data, Image.open(io.BytesIO(data)).convert("RGB")

    ground, floor = item["background"], item["frame"] in sentences.FLOOR
    if ground in sentences.CUT:
        # When something has the color of the ground, the other one; blue only without a floor.
        for color in (ground, "blue" if ground == "green" else "green"):
            if floor and color == "blue":
                continue
            data, picture = drawn(color)
            try:
                made = cutout.cut(picture, color, feet=floor)
            except (ValueError, IndexError):   # no ground to be found
                continue
            if made.good:
                side = "" if item["frame"] in "BO" and made.side == "lr" else made.side
                return keep(job, data, made.picture, side, folder)
        ground = "white"   # both colors are in it, or it lets them through
    data, picture = drawn(ground)
    return keep(job, data, picture, "full", folder)


def keep(job: Job, data: bytes, picture: Image.Image, side: str, folder: Path) -> dict[str, str]:
    """Writes a picture in its sizes, with the original beside, and gives its entry of the manifest."""
    from PIL import Image

    write_whole(folder / job.who / "original" / f"{job.name}.jpg", data)
    made = {}
    for name, size in SIZES.items():
        small = picture.copy()
        small.thumbnail(size, Image.LANCZOS)
        held = io.BytesIO()
        small.save(held, "avif", quality=50, speed=7)
        made[name] = held.getvalue()
        write_whole(folder / path(job.who, name, job.name), made[name])
    if job.line["frame"] == "L":   # the feet are below: the page puts the name on top
        side = f"{side} t".strip()
    return {"file": job.name, "picture": digest(made[""]), "side": side, **made_of(job.line, job.model_of)}


def sheets(done: list[Job], folder: Path) -> list[Path]:
    """What a run drew, 40 to a sheet, with the tags below."""
    from PIL import Image, ImageDraw, ImageFont

    made, wide, high, across = [], 200, 280, 8

    def font_of(tag: str) -> ImageFont.ImageFont:
        """The one with which the whole name fits, as far as it can be read."""
        return next((font for size in (13, 12, 11, 10) if (font := ImageFont.load_default(size)).getlength(tag) <= wide - 8),
                    ImageFont.load_default(9))

    run = time.strftime("%Y%m%d-%H%M%S")
    for start in range(0, len(done), 40):
        part = done[start:start + 40]
        # A color that is in few pictures: what shows through is a hole.
        sheet = Image.new("RGB", (wide * across, high * -(-len(part) // across)), "#c99bcc")
        write = ImageDraw.Draw(sheet)
        for i, job in enumerate(part):
            x, y = i % across * wide, i // across * high
            picture = Image.open(folder / path(job.who, "small", job.name)).convert("RGBA")
            picture.thumbnail((wide - 10, high - 30))
            sheet.paste(picture, (x + (wide - picture.width) // 2, y + high - 24 - picture.height), picture)
            write.text((x + 6, y + high - 20), job.tag, "#222", font_of(job.tag))
        file = folder / "sheets" / f"{run}-{start // 40 + 1:02}.jpg"
        held = io.BytesIO()
        sheet.save(held, "jpeg", quality=85)
        write_whole(file, held.getvalue())
        made.append(file)
    return made


# --------------------------------------------------------------------------- commands

def draw(args) -> int:
    """`tagbook draw`"""
    if args.dry_run:
        return plan(args)
    try:
        return _draw(args)
    except FileNotFoundError:
        raise
    except (OSError, http.client.HTTPException) as exc:
        raise Wrong(f"ComfyUI did not answer: {exc}") from exc


def machines(args) -> list[Comfy]:
    if args.pod:
        urls, token = pods.addresses()
        return [Comfy(url, token) for url in urls]
    return [Comfy(url) for url in args.url or ["http://127.0.0.1:8188"]]


def ready(comfy: Comfy) -> dict[str, str]:
    """How the machine calls each file of the model. It has to be there, with all of them."""
    system = json.loads(comfy.ask("/system_stats"))
    print(f"{comfy.url}: ComfyUI", system["system"].get("comfyui_version", "?"), "on",
          ", ".join(device["name"] for device in system["devices"]))
    return comfy.files()


def free(folder: Path) -> float:
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free / 1e9


def waiting(only: list[str] | None = None, again: bool = False, look: bool = False) -> tuple[list[Job], list[Job]]:
    """(what `draw` takes, what waits for --look)."""
    wrong = sentences.problems(sentences.read())
    if wrong:
        raise Wrong(f"{len(wrong)} wrong lines in {sentences.SENTENCES.name}: run `tagbook sentences check`")
    found = list(jobs(settings()["drawn"], manifest(), again))
    if only:
        unknown = set(only) - {item["tag"] for item in sentences.read()} - {item["tag"] for item, _ in pairs.lines()}
        if unknown:
            raise Wrong(f"no line for {', '.join(sorted(unknown))}")
        found = [job for job in found if job.tag in only]
    return ([job for job in found if look or job.why != "look"],
            [job for job in found if not look and job.why == "look"])


def plan(args) -> int:
    now, later = waiting(args.only, args.again, args.look)
    drawn = manifest()
    print(f"people: {', '.join(settings()['drawn'])}")
    files = [args.folder / path(who, "", entry["file"]) for who, tags in drawn.items() for entry in tags.values()]
    here = sum(file.is_file() for file in files)
    print(f"drawn: {len(files)} pictures, {here} of them in {args.folder}")
    if gone := unasked(settings()["drawn"], drawn):
        print(f"no longer asked for, `draw` takes them off the list: {len(gone)} ({', '.join(tag for _, tag in gone[:8])})")
    for why, count in Counter(job.why for job in now).items():
        some = [job.tag for job in now if job.why == why][:8]
        print(f"to draw, {WHY[why]}: {count} ({', '.join(some)}{', ...' if count > len(some) else ''})")
    if later:
        print(f"only with --look, {WHY['look']}: {len(later)}")
    print(f"{len(now)} to draw, about {len(now) * 9 / 60:.0f} minutes on an RTX 3070")
    return 0


def _draw(args) -> int:
    now, _ = waiting(args.only, args.again, args.look)
    if len(now) > args.up_to:
        raise Wrong(f"{len(now)} pictures to draw, more than {args.up_to}. Ask the owner of the machine, "
                    f"then run it with --up-to {len(now)}")
    drawn = manifest()
    gone = unasked(settings()["drawn"], drawn)
    for who, tag in gone:
        del drawn[who][tag]
    if gone:
        write_manifest(drawn)
        print(f"{len(gone)} no longer asked for, taken off the list")
    if not now:
        print("nothing to draw")
        return 0
    if free(args.folder) < SPARE_GIGABYTES + len(now) * MEGABYTES / 1000:
        raise Wrong(f"only {free(args.folder):.1f} GB free in {args.folder}")

    found = [(comfy, ready(comfy)) for comfy in machines(args)]
    done, whole, failed = [], [], []
    try:
        for number, (job, entry, seconds) in enumerate(shared(
                now, found, args.minutes, lambda comfy, files, job: make(comfy, files, job, args.folder)), 1):
            if entry is None:
                failed.append(job.tag)
                continue
            drawn.setdefault(job.who, {})[job.tag] = entry
            write_manifest(drawn)
            done.append(job)
            if entry["side"].startswith("full") and job.line["background"] in sentences.CUT:
                whole.append(job.tag)
            print(f"{number}/{len(now)} {job.tag}: {seconds:.0f} s")
    except KeyboardInterrupt:
        print("stopped")
    finally:
        for sheet in sheets(done, args.folder):
            print("sheet:", sheet)
        print(f"{len(done)} drawn, {len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
        if whole:
            print(f"drawn with a background, no color could be cut off: {len(whole)} ({', '.join(whole)})")
        if left := len(now) - len(done):
            print(f"{left} left: run it again to go on")
    return int(len(done) < len(now))


def shared(now: list, machines: list[tuple[Comfy, dict[str, str]]], minutes: float, make_one: Callable,
           at_once: int | None = None) -> Iterator[tuple]:
    """Each job with its entry, what `make_one` gives, and the seconds it took, as they come, from all the machines. What
    failed goes back to the end of the line: up to TRIES times when ComfyUI could not draw it, and for
    whoever takes it when the connection was lost. A machine that fails three times in a row is left
    out, and it is over when none is left."""
    todo, came, ended = deque((job, 1) for job in now), queue.SimpleQueue(), []
    over, stopped = time.monotonic() + minutes * 60, threading.Event()

    def work(comfy: Comfy, files: dict[str, str]) -> None:
        in_a_row = 0
        try:
            while in_a_row < 3 and len(ended) < len(now) and not stopped.is_set() and time.monotonic() < over:
                try:
                    job, turn = todo.popleft()
                except IndexError:   # another machine has the last ones, and can give them back
                    time.sleep(.2)
                    continue
                started, entry = time.monotonic(), None
                try:
                    entry = make_one(comfy, files, job)
                except Refused as exc:
                    print(f"{getattr(job, 'tag', job)}: {exc}", file=sys.stderr)
                    turn += 1
                except (OSError, http.client.HTTPException) as exc:   # OSError: urllib's errors included
                    print(f"{comfy.url}: {exc}", file=sys.stderr)
                if entry or turn > TRIES:
                    ended.append(job)
                    came.put((job, entry, time.monotonic() - started))
                else:
                    todo.append((job, turn))
                in_a_row = 0 if entry else in_a_row + 1
                if not entry:
                    time.sleep(5)
            if in_a_row == 3:
                print(f"{comfy.url}: three failed in a row, nothing more was asked of it", file=sys.stderr)
        except BaseException as exc:   # for the one who waits
            came.put(exc)
        came.put(None)

    at_once = at_once or AT_ONCE
    working = at_once * len(machines)
    for each in machines * at_once:
        threading.Thread(target=work, args=each, daemon=True).start()
    try:
        while working:
            try:
                one = came.get(timeout=1)   # Windows only hears Ctrl+C between two waits
            except queue.Empty:
                continue
            if one is None:
                working -= 1
            elif isinstance(one, BaseException):
                raise one
            else:
                yield one
    finally:
        stopped.set()
