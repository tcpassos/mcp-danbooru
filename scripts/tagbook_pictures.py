"""Draws the Tagbook's pictures with ComfyUI, from the sentences and the people.

    uv run --extra pictures python scripts/tagbook_pictures.py preflight
    uv run --extra pictures python scripts/tagbook_pictures.py plan
    uv run --extra pictures python scripts/tagbook_pictures.py draw

`preflight` says whether this machine can draw. `plan` counts what is to be drawn and why: a tag with
no picture, a sentence that changed, or a person or model that changed. `draw` draws the first two;
the third is every picture again, and needs --look. It asks nothing of the machine but ComfyUI,
goes on from where it stopped, and leaves contact sheets of what it drew.

The pictures go to pictures/ (not in git). tagbook/pictures.json, which `draw` writes, says what
each one was made of, and is how `plan` and scripts/build_tagbook.py know what exists.
scripts/tagbook_publish.py sends them to the dataset on Hugging Face.
"""
from __future__ import annotations

import argparse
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
from collections import Counter, deque
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import comfyui_models
import tagbook_pod
import tagbook_sentences as sentences
from tagbook_sentences import KEPT, ROOT, Wrong, settings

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
    of: dict[str, list[dict[str, str]]] = {}
    for item in sentences.read():
        of.setdefault(index.current(item["tag"]), []).append(item)
    changed = {tag: items for tag, items in of.items() if [item["tag"] for item in items] != [tag]}

    def first(item: dict[str, str]) -> tuple:
        tag, now = item["tag"], index.current(item["tag"])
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
                model = people[0] if person == ANYONE else person
                was, now = made_of(item, model), made_of(lines[-1], model)
                tags[tag] = {key: now[key] if value == was.get(key) else value for key, value in entry.items()}
    if moved:
        sentences.write(lines)
        write_manifest(drawn)
    return sorted(moved)


def asked(people: list[str]) -> Iterator[tuple[str, str, dict[str, str]]]:
    """Every picture the sentences ask for: whose it is, the person of the prompt and the line. The
    most used tags come first."""
    known = sentences.tags()
    items = [item for item in sentences.read()
             if item["sentence"] != sentences.NONE and item["tag"] in known and not known[item["tag"]].get("sexual")]
    items.sort(key=lambda item: (-known[item["tag"]]["posts"], item["tag"]))
    for person in people:
        sex = sentences.person(person)["sex"]
        for item in items:
            kind, _, only = item["who"].partition(":")
            if kind in ("object", "group"):
                if person == people[0]:
                    yield ANYONE, person, item
            elif (only or known[item["tag"]].get("who", sex)) == sex:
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
            wanted = comfyui_models.used_name(settings()["model"]["files"][what])
            match = sorted(name for name in names if name.replace("\\", "/").rsplit("/", 1)[-1] == wanted)
            if match:
                found[what] = match[0]
            else:
                lacking.append(wanted)
        if lacking:
            raise Wrong(f"{self.url} does not have {', '.join(lacking)}: comfyui_models.py puts them there")
        return found

    def draw(self, prompt: str, seed: int, files: dict[str, str]) -> bytes:
        model = settings()["model"]

        def node(kind: str, **inputs) -> dict:
            return {"class_type": kind, "inputs": inputs}

        graph = {
            "model": node("UNETLoader", unet_name=files["diffusion_model"], weight_dtype="default"),
            "turbo": node("LoraLoaderModelOnly", lora_name=files["lora"], strength_model=1.0, model=["model", 0]),
            "clip": node("CLIPLoader", clip_name=files["text_encoder"], type="qwen_image", device="default"),
            "vae": node("VAELoader", vae_name=files["vae"]),
            "prompt": node("CLIPTextEncode", text=prompt, clip=["clip", 0]),
            "nothing": node("CLIPTextEncode", text="", clip=["clip", 0]),
            "empty": node("EmptyLatentImage", width=model["size"][0], height=model["size"][1], batch_size=1),
            "sampler": node("KSampler", seed=seed, steps=model["steps"], cfg=model["cfg"],
                            sampler_name=model["sampler"], scheduler=model["scheduler"], denoise=1.0,
                            model=["turbo", 0], positive=["prompt", 0], negative=["nothing", 0],
                            latent_image=["empty", 0]),
            "decoded": node("VAEDecode", samples=["sampler", 0], vae=["vae", 0]),
            "out": node("PreviewImage", images=["decoded", 0])}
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
                image = done["outputs"]["out"]["images"][0]
                where = {key: image[key] for key in ("filename", "subfolder", "type")}
                return self.ask("/view?" + urllib.parse.urlencode(where | {"preview": "jpeg;95"}))
            if not done and all(each[1] != asked for part in queue.values() for each in part):
                raise Refused("it left the queue without a picture")


# --------------------------------------------------------------------------- drawing

def make(comfy: Comfy, files: dict[str, str], job: Job, folder: Path) -> dict[str, str]:
    """Draws a picture, cuts it, keeps it and gives its entry of the manifest."""
    import cutout
    from PIL import Image

    item, seed = job.line, settings()["people"][job.model_of]["seed"]

    def drawn(ground: str) -> tuple[bytes, Image.Image]:
        data = comfy.draw(sentences.prompt(item, job.model_of, ground), seed, files)
        return data, Image.open(io.BytesIO(data)).convert("RGB")

    ground = item["background"]
    data, picture = drawn(ground)
    side = "full"   # not cut
    if ground != "none":
        def cut(picture: Image.Image, ground: str) -> cutout.Cut | None:
            try:
                return cutout.cut(picture, ground, feet=item["frame"] in "BL", pieces=item["frame"] == "O")
            except (ValueError, IndexError):   # no ground to be found
                return None

        best = cut(picture, ground)
        if best is None or not best.good:   # something had the color of the ground: the other one
            data_b, picture_b = drawn("blue" if ground == "green" else "green")
            other = cut(picture_b, "blue" if ground == "green" else "green")
            if other and (best is None or other.lost < best.lost):
                best, data, picture = other, data_b, picture_b
        if best and best.good:   # else the picture stays whole
            picture, side = best.picture, "" if item["frame"] in "BO" and best.side == "lr" else best.side

    write_whole(folder / job.who / "original" / f"{job.name}.jpg", data)
    made = {}
    for name, size in SIZES.items():
        small = picture.copy()
        small.thumbnail(size, Image.LANCZOS)
        held = io.BytesIO()
        small.save(held, "avif", quality=50, speed=7)
        made[name] = held.getvalue()
        write_whole(folder / path(job.who, name, job.name), made[name])
    if item["frame"] == "L":   # the feet are below: the page puts the name on top
        side = f"{side} t".strip()
    return {"file": job.name, "picture": digest(made[""]), "side": side, **made_of(item, job.model_of)}


def sheets(done: list[Job], folder: Path) -> list[Path]:
    """What a run drew, 40 to a sheet, with the tags below."""
    from PIL import Image, ImageDraw, ImageFont

    made, wide, high, across = [], 200, 280, 8
    font = ImageFont.load_default(13)
    run = time.strftime("%Y%m%d-%H%M%S")
    for start in range(0, len(done), 40):
        part = done[start:start + 40]
        sheet = Image.new("RGB", (wide * across, high * -(-len(part) // across)), "#e9e6df")
        write = ImageDraw.Draw(sheet)
        for i, job in enumerate(part):
            x, y = i % across * wide, i // across * high
            picture = Image.open(folder / path(job.who, "small", job.name)).convert("RGBA")
            picture.thumbnail((wide - 10, high - 30))
            sheet.paste(picture, (x + (wide - picture.width) // 2, y + high - 24 - picture.height), picture)
            write.text((x + 6, y + high - 20), job.tag[:28], "#222", font)
        file = folder / "sheets" / f"{run}-{start // 40 + 1:02}.jpg"
        held = io.BytesIO()
        sheet.save(held, "jpeg", quality=85)
        write_whole(file, held.getvalue())
        made.append(file)
    return made


# --------------------------------------------------------------------------- commands

def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", choices=["preflight", "plan", "draw"])
    parser.add_argument("--url", action="append", help="ComfyUI's address, http://127.0.0.1:8188 when none is given; "
                                                      "can be repeated, to share the work")
    parser.add_argument("--pod", action="store_true", help="use the pods of tagbook_pod.py")
    parser.add_argument("--minutes", type=float, default=1e9, help="stop by itself after this long; run it again to go on")
    parser.add_argument("--folder", type=Path, default=ROOT / "pictures", help="where the pictures are kept")
    parser.add_argument("--only", action="append", metavar="TAG", help="only this tag; can be repeated")
    parser.add_argument("--again", action="store_true", help="with --only: draw it again though nothing changed")
    parser.add_argument("--look", action="store_true", help="also draw again for a changed person or model")
    parser.add_argument("--up-to", type=int, default=300, metavar="N",
                        help="stop before drawing when there are more than this (%(default)s): it is hours of the "
                             "graphics card, so its owner decides")
    args = parser.parse_args(argv)
    if args.again and not args.only:
        parser.error("--again needs --only")
    if args.pod and args.url:
        parser.error("--pod or --url, not both")
    try:
        return {"preflight": preflight, "plan": plan, "draw": draw}[args.what](args)
    except (Wrong, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    except (OSError, http.client.HTTPException) as exc:
        print(f"error: ComfyUI did not answer: {exc}", file=sys.stderr)
    return 1


def machines(args) -> list[Comfy]:
    if args.pod:
        urls, token = tagbook_pod.addresses()
        return [Comfy(url, token) for url in urls]
    return [Comfy(url) for url in args.url or ["http://127.0.0.1:8188"]]


def preflight(args) -> int:
    import PIL
    import scipy

    print("libraries: pillow", PIL.__version__, "and scipy", scipy.__version__)
    for comfy in machines(args):
        system = json.loads(comfy.ask("/system_stats"))
        print(f"{comfy.url}: ComfyUI", system["system"].get("comfyui_version", "?"), "on",
              ", ".join(device["name"] for device in system["devices"]))
        for what, name in comfy.files().items():
            print(f"  {what}: {name}")
    print(f"disk: {free(args.folder):.0f} GB free, and 1000 pictures take {MEGABYTES:.1f} GB")
    return 0


def free(folder: Path) -> float:
    while not folder.exists():
        folder = folder.parent
    return shutil.disk_usage(folder).free / 1e9


def waiting(args) -> tuple[list[Job], list[Job]]:
    """(what `draw` takes, what waits for --look)."""
    wrong = sentences.problems(sentences.read())
    if wrong:
        raise Wrong(f"{len(wrong)} wrong lines in {sentences.SENTENCES.name}: run tagbook_sentences.py check")
    found = list(jobs(settings()["drawn"], manifest(), args.again))
    if args.only:
        unknown = set(args.only) - {item["tag"] for item in sentences.read()}
        if unknown:
            raise Wrong(f"no line for {', '.join(sorted(unknown))}")
        found = [job for job in found if job.tag in args.only]
    return ([job for job in found if args.look or job.why != "look"],
            [job for job in found if not args.look and job.why == "look"])


def plan(args) -> int:
    now, later = waiting(args)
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


def draw(args) -> int:
    now, _ = waiting(args)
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

    found = [(comfy, comfy.files()) for comfy in machines(args)]
    done, whole, failed = [], [], []
    try:
        for number, (job, entry, seconds) in enumerate(shared(now, found, args), 1):
            if entry is None:
                failed.append(job.tag)
                continue
            drawn.setdefault(job.who, {})[job.tag] = entry
            write_manifest(drawn)
            done.append(job)
            if entry["side"].startswith("full") and job.line["background"] != "none":
                whole.append(job.tag)
            print(f"{number}/{len(now)} {job.tag}: {seconds:.0f} s")
    except KeyboardInterrupt:
        print("stopped")
    finally:
        for sheet in sheets(done, args.folder):
            print("sheet:", sheet)
        print(f"{len(done)} drawn, {len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
        if whole:
            print(f"the background could not be cut off {len(whole)}: {', '.join(whole)}")
        if left := len(now) - len(done):
            print(f"{left} left: run it again to go on")
    return int(len(done) < len(now))


def shared(now: list[Job], machines: list[tuple[Comfy, dict[str, str]]], args) -> Iterator[tuple]:
    """Each job with its entry and the seconds it took, as they come, from all the machines. What
    failed goes back to the end of the line: up to TRIES times when ComfyUI could not draw it, and for
    whoever takes it when the connection was lost. A machine that fails three times in a row is left
    out, and it is over when none is left."""
    todo, came, ended = deque((job, 1) for job in now), queue.SimpleQueue(), []
    over, stopped = time.monotonic() + args.minutes * 60, threading.Event()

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
                    entry = make(comfy, files, job, args.folder)
                except Refused as exc:
                    print(f"{job.tag}: {exc}", file=sys.stderr)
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

    working = AT_ONCE * len(machines)
    for each in machines * AT_ONCE:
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


if __name__ == "__main__":
    sys.exit(main())
