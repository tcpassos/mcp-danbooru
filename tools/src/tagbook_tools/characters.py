"""`tagbook characters`: what the page of the characters reads, characters/data, made from data/characters.jsonl.

`data` writes one file with every character and the filters. `draw` draws characters with ComfyUI
from head to feet, and cuts them off their ground with its background remover; `views` draws the face and the back of
those, for their sheets; `batch` does all of it for many,
on several machines at once and with nobody looking (batch.py); `cut` does only the cutting again. The page works with any number of pictures. `publish`
sends characters/data to a dataset on Hugging Face and the page to a Space, which reads all from the dataset.
"""
from __future__ import annotations

import http.client
import io
import json
import logging
import re
import sys
import threading
import time
import urllib.error
import webbrowser
from collections import Counter
from collections.abc import Callable
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .errors import Wrong
from .paths import BUILD, DATA, ROOT
from .pictures import Comfy, Refused, digest, file_name, ready, write_whole
from .sentences import GROUNDS, settings

PAGE = ROOT / "characters"
FOLDER = PAGE / "data"
#: The tags of the Tagbook, each with its group of the wiki.
TAGS = ROOT / "tagbook" / "tags.json"
LIST, PICTURES = FOLDER / "characters.json", FOLDER / "pictures.json"
#: Where `publish` puts them, on Hugging Face. The page names both too.
DATASET, SPACE = "tcpassos/danbooru-characters", "tcpassos/danbooru-characters"
CARD = """---
pretty_name: Danbooru Characters
tags:
- anime
- danbooru
---

# Danbooru Characters

What the page [Danbooru Characters](https://huggingface.co/spaces/{space}) reads:

- `characters.json`: every character with its posts, series, looks and clothes, from [booru-characters](https://huggingface.co/datasets/Sn0w123/booru-characters) by Sn0w123, by the names Danbooru has today.
- `pictures.json` and the folders `small`, `large`, `face` and `back`: pictures of the most used characters, drawn by AI ({model}). They show what the tags say and are not official art; the backs are a guess of the model, drawn with [Anima Role Ref KV](https://huggingface.co/AnticPan/Anima-Role-Ref-KV).
- `about`: who the characters are, in the first sentences of their pages of the [Danbooru wiki](https://danbooru.donmai.us/wiki_pages). The texts belong to its contributors.
- `made.json`: the day each front was drawn and the model that drew it, with the day until when it knows the characters. `recent.json`: those that came to Danbooru later, drawn from their tags alone.
- `originals`: the same pictures as they came from the model, with their ground, to draw the other views from and to cut again.

The characters belong to their owners. The scripts that make all this are in [mcp-danbooru](https://github.com/tcpassos/mcp-danbooru): change it there, not here.
"""
#: As they were drawn, to be cut again.
ORIGINALS = BUILD / "characters"
#: A standing person is taller than the pictures of the tags.
SIZE = (832, 1216)
#: The model of ComfyUI that takes the ground away.
REMOVER, REMOVES = "birefnet.safetensors", "LoadBackgroundRemovalModel"
_removers: set[str] = set()
#: The smallest part of the ground, in pixels, that is opened inside a character.
GAP = 60
#: The adapter that keeps the character of a picture in another one. Its license is not for commercial use.
REFERENCE = "anima-role-ref-kv-v2.0.safetensors"
SIZES = {"large": (820, 1200), "small": (620, 760)}
#: What each view asks for in place of the front, and how large its file is.
FRONT = "full body, standing, looking at viewer"
VIEWS = {"face": ("portrait, close-up, looking at viewer", "a close-up of the head and hair seen from the front", (1000, 1000)),
         "back": ("full body, standing, from behind, facing away, back",
                  "seen from directly behind, whole from head to shoes. The face is not visible", (820, 1200))}
#: New files in each commit to Hugging Face.
PART = 1000
#: The face is the head of the front made larger and drawn over: with more than this it is another face, with
#: less it keeps the flaws.
OVER, FACE = .45, 1152
CLOTHES = 9
#: Held to write down a picture: `batch` makes several together.
NOTING = threading.Lock()
#: Not offered as a filter: parts of the body and underwear. The sheet of a character has all its tags.
UNSAID = re.compile(r"breast|panties|underwear|\bbra\b|nude|naked|nipple|pubic|see-through|revealing|cleavage|thong|"
                    r"pasties|topless|bottomless|crotch|\bass\b|cameltoe|areola")
#: The filters that are one group of the wiki. Of the looks, what is in no other filter is a feature.
FILTERS = {"hair": "Hair color", "eyes": "Eyes tags", "style": "Hair styles"}
LENGTH = re.compile(r"(?:(very|absurdly) )?(short|medium|long) hair")
#: The steps of popularity: each leaves about this share of the characters.
SHARES = (.5, .2, .05, .01)


def records() -> list[dict]:
    """The characters by the names of today, the most used first. Of two that are one tag now, the one
    with more posts."""
    from mcp_danbooru.server import _with_current_names

    # The server makes every request be told, which `tagbook status` would show.
    logging.getLogger("httpx").setLevel(logging.WARNING)

    with open(DATA / "characters.jsonl", encoding="utf-8") as lines:
        found = [_with_current_names(json.loads(line)) for line in lines]
    return sorted(found, key=lambda one: (-one["post_count"], one["name"]))


def gender(one: dict) -> str | None:
    """`1girl`, `1boy` or None. The data says 1girl of all it knows nothing about, as Pikachu or a robot: it
    only counts with some hair."""
    hair = any(tag.replace("_", " ").endswith(" hair") for tag in one["characteristics"])
    return one["gender"] if hair or one["gender"] == "1boy" else None


def first_of(one: dict, by_id: dict[int, dict]) -> dict:
    """The character this one is a version of, however many steps away."""
    seen = {one["id"]}
    while parents := [by_id[i] for i in one["relationships"]["parents"] if i in by_id and i not in seen]:
        one = max(parents, key=lambda parent: parent["post_count"])
        seen.add(one["id"])
    return one


def filters(rows: list[list], tags: list[str], group_of: dict[str, str]) -> dict[str, list[int]]:
    """The tags each filter of the page offers, the ones of most characters first."""
    looks, clothes = (Counter(tag for row in rows for tag in row[part]) for part in (4, 5))
    said = [tag for tag, _ in looks.most_common() if not UNSAID.search(tags[tag])]
    made = {"length": sorted((tag for tag in said if LENGTH.fullmatch(tags[tag])), key=lambda tag: _length(tags[tag]))}
    for name, group in FILTERS.items():
        made[name] = [tag for tag in said if group_of.get(tags[tag]) == group and tag not in made["length"]]
        if not made[name]:
            raise Wrong(f"no look of a character is in the group {group!r}: has the wiki renamed it?")
    taken = {tag for some in made.values() for tag in some}
    made["feature"] = [tag for tag in said if tag not in taken]
    made["clothes"] = [tag for tag, _ in clothes.most_common() if not UNSAID.search(tags[tag]) and tag not in looks]
    return made


def _length(tag: str) -> int:
    more, base = LENGTH.fullmatch(tag).groups()
    return {"short": -2, "medium": 0, "long": 2}[base] * (10 + {None: 0, "very": 1, "absurdly": 2}[more])


def steps(posts: list[int]) -> list[int]:
    """Round numbers of posts that leave about SHARES of the characters."""
    posts, made = sorted(posts, reverse=True), []
    for share in SHARES:
        least = posts[int(len(posts) * share)]
        ten = 10 ** (len(str(least)) - 1)
        made.append(max(n * ten for n in (1, 2, 5) if n * ten <= least))
    return sorted(set(made))


def table() -> dict:
    """`rows`: name, posts, gender (0 a girl, 1 a boy, 2 not known), series, looks, clothes and the row of the main character, or -1.
    Series and tags are numbers of their lists. `filters` and `posts` are what the page offers to choose from."""
    found, kept = records(), {}
    by_id = {one["id"]: one for one in found}
    for one in found:
        kept.setdefault(one["name"], one)
    row = {name: i for i, name in enumerate(kept)}
    series, tags = {}, {}

    def numbers(names: list[str], known: dict[str, int]) -> list[int]:
        return [known.setdefault(name.replace("_", " "), len(known)) for name in names]

    rows = []
    for name, one in kept.items():
        main = first_of(one, by_id)["name"]
        rows.append([name.replace("_", " "), one["post_count"], {"1girl": 0, "1boy": 1, None: 2}[gender(one)], numbers(one["copyright"], series),
                     numbers(one["characteristics"], tags), numbers(one["clothing"], tags), -1 if main == name else row[main]])
    groups = {tag: entry["group"] for tag, entry in json.loads(TAGS.read_text(encoding="utf-8")).items()}
    return {"series": list(series), "tags": list(tags), "filters": filters(rows, list(tags), groups),
            "posts": steps([row[1] for row in rows]), "rows": rows}


def prompt(one: dict, view: str = "front") -> str:
    looks, clothes = ([tag.replace("_", " ") for tag in one[part]]
                      for part in ("characteristics", "clothing"))
    name, series = one["name"].replace("_", " "), [each.replace("_", " ") for each in one["copyright"][:1]]
    said = ", ".join([settings()["model"]["quality"], *filter(None, [gender(one)]), "solo", name, *series, *looks, *clothes[:CLOTHES],
                      VIEWS[view][0] if view in VIEWS else FRONT, "simple background", "white background"])
    if view in VIEWS:
        return (f"{said}\n\nA character reference picture of {name}, {VIEWS[view][1]}. The whole background is one flat, "
                f"{GROUNDS['white']}, with no shadow.")
    return (f"{said}\n\nA character reference picture of {name}, standing straight and seen whole from head to shoes, with a margin "
            f"above the head and below the shoes. The whole background is one flat, {GROUNDS['white']}, with no shadow.")


def mask(comfy: Comfy, picture: bytes):
    """Where the character is, as ComfyUI's own background remover sees it: a grey picture, white on the character."""
    return masks(comfy, picture)[0]


def masks(comfy: Comfy, picture: bytes, boxes: list[tuple[int, int, int]] | None = None) -> list:
    """`_masks`, once more when the connection fails: a long cutting asks for hundreds of them, and one can get lost."""
    for wait in (2, 10, None):
        try:
            return _masks(comfy, picture, boxes)
        except urllib.error.HTTPError:
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if wait is None:
                raise
            time.sleep(wait)


def _masks(comfy: Comfy, picture: bytes, boxes: list[tuple[int, int, int]] | None):
    """The mask of the whole picture, or one of each of these squares (left, top, side) made larger. The squares go in
    one request, and ComfyUI cuts them: one request for each took most of the time of a cutting."""
    from PIL import Image

    remover(comfy)
    graph = {
        "picture": {"class_type": "LoadImage", "inputs": {"image": comfy.upload(picture)}},
        "model": {"class_type": REMOVES, "inputs": {"bg_removal_name": REMOVER}},
        "mask": {"class_type": "RemoveBackground", "inputs": {"bg_removal_model": ["model", 0], "image": ["picture", 0]}},
        "grey": {"class_type": "MaskToImage", "inputs": {"mask": ["mask", 0]}},
        "out": {"class_type": "PreviewImage", "inputs": {"images": ["grey", 0]}}}
    for i, (x, y, side) in enumerate(boxes or []):
        graph[f"part{i}"] = {"class_type": "ImageCrop", "inputs": {"image": ["picture", 0], "width": side, "height": side, "x": x, "y": y}}
        graph[f"parts{i}"] = {"class_type": "ImageBatch", "inputs": {"image1": [f"parts{i - 1}", 0], "image2": [f"part{i}", 0]}} if i else \
            graph.pop("part0")
    if boxes:
        graph["larger"] = {"class_type": "ImageScale", "inputs": {"image": [f"parts{len(boxes) - 1}", 0], "upscale_method": "lanczos",
                                                                  "width": 1024, "height": 1024, "crop": "disabled"}}
        graph["mask"]["inputs"]["image"] = ["larger", 0]
    return [Image.open(io.BytesIO(made)).convert("L") for made in comfy.run_all(graph)]


def remover(comfy: Comfy) -> None:
    """Asks the machine, once, whether it has the background remover."""
    if comfy.url in _removers:
        return
    try:
        models = json.loads(comfy.ask(f"/object_info/{REMOVES}"))[REMOVES]["input"]["required"]["bg_removal_name"][1]["options"]
    except (KeyError, urllib.error.HTTPError):
        models = []
    if REMOVER not in models:
        raise Wrong(f"{comfy.url} does not have {REMOVER} in models/background_removal")
    _removers.add(comfy.url)


def opened(picture, mask, look: Callable):
    """The mask, also open where the ground shows between locks of hair or an arm and the body. The remover misses
    these in a whole picture. White clothes are close to the color of the ground too, so a part opens only when it
    has that very color, ends at a line and not in a shade, and `look`, the remover again, sees ground there with
    that part larger in front of it: it gets squares (left, top, side) and gives the mask of each. It looks from several
    places: when they do not agree, only the exact color opens."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage as nd

    picture, mask = picture.convert("RGB"), mask.resize(picture.size)
    a, alpha = np.asarray(picture).astype(np.float32), np.asarray(mask).astype(np.float32) / 255
    if not (alpha < .04).any():
        return mask
    ground = np.median(a[alpha < .04], 0)
    away = np.abs(a - ground).max(2)
    label, _ = nd.label(nd.binary_opening((away <= 6) & (alpha > .5)))
    parts = []
    for i, at in enumerate(nd.find_objects(label), 1):
        at = tuple(slice(max(0, side.start - 6), side.stop + 6) for side in at)
        part = label[at] == i
        off = np.abs(a[at][part].mean(0) - ground).max()
        if part.sum() < GAP or off > 2:
            continue
        around = nd.binary_dilation(part, iterations=5) & ~nd.binary_dilation(part, iterations=3)
        if ((away[at] > 25) | (alpha[at] < .5))[around].mean() >= .85:
            parts.append((at, part, off))
    height, width = alpha.shape
    side = min(width, height) // 2
    looks, holes, boxes = np.zeros(alpha.shape), np.zeros(alpha.shape), []
    for y in sorted({*range(0, height - side, side // 2), height - side}):
        for x in sorted({*range(0, width - side, side // 2), width - side}):
            window = np.zeros(alpha.shape, bool)
            window[y:y + side, x:x + side] = True
            if any((window[at] & part).any() for at, part, _ in parts):
                boxes.append((x, y, side))
    for (x, y, side), seen in zip(boxes, look(boxes) if boxes else [], strict=True):
        holes[y:y + side, x:x + side] += np.asarray(seen.resize((side, side))) < 128
        looks[y:y + side, x:x + side] += 1
    for at, part, off in parts:
        some, agreed = (holes[at][part] > 0).mean(), holes[at][part].sum() / looks[at][part].sum()
        if some > .2 and (off <= 1 or agreed >= .3):
            hole = np.zeros(alpha.shape, bool)
            hole[at] = part
            # Its edge is a mix of the ground and what is around it.
            alpha = np.where(nd.binary_dilation(hole, iterations=3), np.minimum(alpha, np.clip((away - 6) / 60, 0, 1)), alpha)
    return Image.fromarray((alpha * 255).round().astype("uint8"))


def open_mask(comfy: Comfy, original: bytes, there=None):
    """The whole mask, `there` when it is known, also open between the hair."""
    from PIL import Image

    return opened(Image.open(io.BytesIO(original)), there or mask(comfy, original), lambda boxes: masks(comfy, original, boxes))


def cut(picture, mask, shadow: bool = True, whole_size: bool = False):
    """The character without its ground, and where its head is, from 0 at the left to 1. The shadow on the
    floor stays when asked for, as a dark veil, so that it falls on any color."""
    import numpy as np
    from PIL import Image
    from scipy import ndimage as nd

    a = np.asarray(picture.convert("RGB")).astype(np.float32)
    alpha = np.asarray(mask.resize(picture.size)).astype(np.float32) / 255
    alpha = np.clip((alpha - .04) / .92, 0, 1)
    label, _ = nd.label(alpha > .05)   # specks left on the ground
    size = np.bincount(label.ravel())
    size[0] = 0
    if not size.any():
        raise Refused("nobody was found in the picture")
    alpha = np.where((size > .002 * size.max())[label], alpha, 0)
    bare = alpha == 0
    ground = np.median(a[bare], 0) if bare.any() else np.full(3, 255, np.float32)
    # At an edge, the color without its part of the ground.
    color = np.where((alpha > .05)[..., None], np.clip((a - (1 - alpha[..., None]) * ground) / np.maximum(alpha, .05)[..., None], 0, 255), a)

    solid = alpha > .5
    rows = np.nonzero(solid.any(1))[0]
    # The shadow: what is darker than the ground, near the feet and off the character.
    darker = np.clip((ground.mean() - a.mean(2) - 6) / 255, 0, 1) * .8
    darker[:int(rows[0] + .86 * (rows[-1] - rows[0]))] = 0
    darker = nd.gaussian_filter(np.where(nd.binary_dilation(alpha > .05, iterations=2), 0, darker), 1.5) * shadow
    whole = alpha + darker * (1 - alpha)
    color = np.where((whole > 0)[..., None], (color * alpha[..., None] + 12 * (darker * (1 - alpha))[..., None]) / np.maximum(whole, 1e-6)[..., None], 0)

    seen = np.nonzero((whole > .05).any(0))[0]
    head = np.nonzero(solid[rows[0]:rows[0] + int(.13 * (rows[-1] - rows[0]))].any(0))[0]
    left, right = seen[0], seen[-1] + 1
    made = Image.fromarray(np.dstack([color, whole * 255]).round().astype("uint8"), "RGBA")
    if whole_size:
        return made, .5
    return made.crop((left, rows[0], right, min(rows[-1] + 12, len(a)))), round(float((head[0] + head[-1]) / 2 - left) / (right - left), 3)


def save(picture, where, most: tuple[int, int]) -> None:
    from PIL import Image

    small, held = picture.copy(), io.BytesIO()
    small.thumbnail(most, Image.LANCZOS)
    small.save(held, "avif", quality=60, speed=6)
    write_whole(where, held.getvalue())


def note(made: dict[str, dict]) -> None:
    write_whole(PICTURES, (json.dumps(made, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode())


def ratio(picture) -> float:
    return round(picture.width / picture.height, 3)


def in_folder(name: str) -> str:
    """Where a picture goes. A folder of Hugging Face holds 10,000 files, so they go in 256, by the digest at the end of
    the name. The page reads the place from the list."""
    return f"{file_name(name)[-6:-4]}/{file_name(name)}"


def keep(comfy: Comfy, name: str, original: bytes, made: dict[str, dict], views: dict | None = None, mask=None) -> None:
    """The front of a character. The views there were are of another picture now, and leave, but for these `views`."""
    from PIL import Image

    front, there, entry = Image.open(io.BytesIO(original)), mask or open_mask(comfy, original), in_folder(name)
    # Large, it stands over the panels with an outline, which a shadow would get too.
    (small, head), (large, _) = cut(front, there), cut(front, there, shadow=False)
    save(small, FOLDER / "small" / f"{entry}.avif", SIZES["small"])
    save(large, FOLDER / "large" / f"{entry}.avif", SIZES["large"])
    with NOTING:
        made[name] = {"file": entry, "head": head, "shape": ratio(small), "wide": ratio(large)} | (views or {})
        note(made)


def keep_view(comfy: Comfy, name: str, view: str, original: bytes, made: dict[str, dict], mask=None) -> None:
    from PIL import Image

    picture, _ = cut(Image.open(io.BytesIO(original)), mask or open_mask(comfy, original), shadow=False, whole_size=view == "face")
    save(picture, FOLDER / view / f"{made[name]['file']}.avif", VIEWS[view][2])
    with NOTING:
        made[name][view] = ratio(picture)
        note(made)


def drawn() -> dict[str, dict]:
    return json.loads(PICTURES.read_text(encoding="utf-8")) if PICTURES.is_file() else {}


def written() -> bytes:
    """The file of the characters, as it would be written now."""
    return json.dumps(table(), ensure_ascii=False, separators=(",", ":")).encode()


def stale() -> bool | None:
    """Whether the file is not what would be written now, or None when there is none on this computer."""
    return LIST.read_bytes() != written() if LIST.is_file() else None


def data(args) -> int:
    from . import dates

    write_whole(LIST, made := written())
    write_whole(LIST.parent / "README.md", CARD.format(space=SPACE, model=settings()["model"]["name"]).encode())
    dates.fill()
    found = json.loads(made)
    print(f"{len(found['rows'])} characters, {len(found['series'])} series, {len(made) / 1e6:.1f} MB")
    return 0


def most_used(known: list[dict], count: int) -> list[str]:
    """The characters with the most posts, without the versions of another."""
    by_id, names = {one["id"]: one for one in known}, {}
    for one in known:
        if first_of(one, by_id)["name"] == one["name"]:
            names.setdefault(one["name"].replace("_", " "))
        if len(names) == count:
            break
    return list(names)


def draw(args) -> int:
    """The named ones, though they have a picture, or those of the `--top` that have none."""
    from . import batch, dates

    found = records()
    known, made = {one["name"].replace("_", " "): one for one in reversed(found)}, drawn()
    if args.top:
        left = batch.came()   # what was left out or taken off is only drawn again by its name
        names = [name for name in most_used(found, args.top) if name not in made and not left.get(name, {}).get("front")]
    else:
        names = list(dict.fromkeys(name.replace("_", " ").lower() for name in args.names))
    if unknown := [name for name in names if name not in known]:
        raise Wrong(f"no character called {', '.join(unknown)}")
    if args.remove:
        if none := [name for name in names if name not in made]:
            raise Wrong(f"no picture of {', '.join(none)}")
        if not args.dry_run:
            batch.take_off(names, ["front"])   # first: a batch would draw it again
            gone = [file for name in names for file in files_of(made.pop(name))]
            note(made)
            for file in gone:
                (FOLDER / file).unlink(missing_ok=True)
            dates.fill()
        print(f"{'would leave' if args.dry_run else 'left'} the page: {', '.join(names)}")
        return 0
    print(f"{len(names)} to draw, about {len(names) * 9 / 60:.0f} minutes on an RTX 3070"
          f"{': ' + ', '.join(names[:8]) + (', ...' if len(names) > 8 else '') if names else ''}")
    if args.dry_run or not names:
        return 0
    comfy, failed, again, in_a_row = Comfy(args.url), [], [], 0
    files = ready(comfy)
    for number, name in enumerate(names, 1):
        try:
            picture = comfy.draw(prompt(known[name]), int(digest(name)[:8], 16) + args.seed, files, SIZE)
            views_before = [view for view in VIEWS if view in made.get(name, {})]
            keep(comfy, name, picture, made)
            write_whole(original_of(name), picture)   # after: one that cannot be cut leaves the one of before
            for view in views_before:   # of the other front
                (FOLDER / view / f"{made[name]['file']}.avif").unlink(missing_ok=True)
            again += [name] if views_before else []
            batch.put_back(name, "front")
            dates.drawn_now(name)
        except Refused as exc:
            print(f"{name}: {exc}", file=sys.stderr)
            failed.append(name)
            in_a_row += 1
            if in_a_row == 3:
                raise Wrong("three failed in a row, nothing more was drawn") from exc
            continue
        in_a_row = 0
        print(f"{number}/{len(names)} {name}")
    dates.fill()
    if again:
        print("their faces and backs were of the picture of before, and left. To draw them: `tagbook characters views "
              f"{' '.join(json.dumps(name, ensure_ascii=False) for name in again)}`")
    print(f"{len(names) - len(failed)} drawn, {len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
    return int(bool(failed))


def original_of(name: str, view: str = "front"):
    return ORIGINALS / f"{file_name(name)}{'' if view == 'front' else '-' + view}.jpg"


def head_of(comfy: Comfy, front: bytes) -> bytes:
    """A square around the head of the front, made larger."""
    import numpy as np
    from PIL import Image

    picture = Image.open(io.BytesIO(front)).convert("RGB")
    there = np.asarray(mask(comfy, front).resize(picture.size)) > 128
    rows = np.nonzero(there.any(1))[0]
    if not len(rows):
        raise Refused("nobody was found in the picture")
    top, high = int(rows[0]), int(rows[-1] - rows[0])
    across = np.nonzero(there[top:top + max(1, int(.13 * high))].any(0))[0]
    side = round(.42 * high)
    square = Image.new("RGB", (side, side), picture.getpixel((5, 5)))
    square.paste(picture, (round(side / 2 - (across[0] + across[-1]) / 2), round(.02 * high) - top))
    held = io.BytesIO()
    square.resize((FACE, FACE), Image.LANCZOS).save(held, "jpeg", quality=97)
    return held.getvalue()


def draw_view(comfy: Comfy, files: dict[str, str], one: dict, view: str, front: bytes, seed: int) -> bytes:
    """The face, drawn over the one of the front, or the back, with the front as the reference."""
    graph = comfy.graph(prompt(one, view), seed, files, SIZE)
    if view == "face":
        graph["empty"] = {"class_type": "VAEEncode", "inputs": {"pixels": ["picture", 0], "vae": ["vae", 0]}}
        graph["sampler"]["inputs"]["denoise"] = OVER
        front = head_of(comfy, front)
    else:
        graph["same"] = {"class_type": "AnimaRoleRefKVApply", "inputs": {
            "model": ["turbo", 0], "vae": ["vae", 0], "adapter": reference(comfy), "inject": "cond only", "ref_megapixels": .5625,
            "sigma": "auto", "image": ["picture", 0], "strength": 1.0}}
        graph["sampler"]["inputs"]["model"] = ["same", 0]
    graph["picture"] = {"class_type": "LoadImage", "inputs": {"image": comfy.upload(front)}}
    return comfy.run(graph)


def reference(comfy: Comfy) -> str:
    """How the machine calls REFERENCE."""
    node = "AnimaRoleRefKVApply"
    try:
        there = json.loads(comfy.ask(f"/object_info/{node}"))[node]["input"]["required"]["adapter"][0]
    except (KeyError, urllib.error.HTTPError):
        there = []
    for name in there:
        if name.replace("\\", "/").split("/")[-1] == REFERENCE:
            return name
    raise Wrong(f"{comfy.url} does not have the node {node} with {REFERENCE}, which the backs need")


def views(args) -> int:
    """The faces and the backs that are lacking, of all with a picture; or again, of the named ones."""
    from . import batch

    made = drawn()
    names = list(dict.fromkeys(name.replace("_", " ").lower() for name in args.names))
    if unknown := [name for name in names if name not in made]:
        raise Wrong(f"no picture of {', '.join(unknown)}: `tagbook characters draw` comes first")
    wanted = [args.only] if args.only else list(VIEWS)
    if args.remove:
        if not names:
            raise Wrong("--remove needs the names")
        for name in names:
            for view in wanted:
                made[name].pop(view, None)
                (FOLDER / view / f"{made[name]['file']}.avif").unlink(missing_ok=True)
        note(made)
        batch.take_off(names, wanted)
        print(f"{' and '.join(wanted)} removed of {', '.join(names)}")
        return 0
    left = batch.came()   # what was left out or taken off is only drawn again by its name
    todo = [(name, view) for name in names or made for view in wanted
            if names or view not in made[name] and not left.get(name, {}).get(view)]
    print(f"{len(todo)} to draw, about {len(todo) * 14 / 60:.0f} minutes on an RTX 3070")
    if args.dry_run or not todo:
        return 0
    known = {one["name"].replace("_", " "): one for one in reversed(records())}
    comfy, failed, in_a_row = Comfy(args.url), [], 0
    files = ready(comfy)
    for number, (name, view) in enumerate(todo, 1):
        try:
            if not original_of(name).is_file():
                raise Refused(f"its original is not in {ORIGINALS}")
            picture = draw_view(comfy, files, known[name], view, original_of(name).read_bytes(), int(digest(name)[:8], 16) + args.seed)
            write_whole(original_of(name, view), picture)
            keep_view(comfy, name, view, picture, made)
            batch.put_back(name, view)
        except Refused as exc:
            print(f"{name}, {view}: {exc}", file=sys.stderr)
            failed.append(f"{name} ({view})")
            in_a_row += 1
            if in_a_row == 3:
                raise Wrong("three failed in a row, nothing more was drawn") from exc
            continue
        in_a_row = 0
        print(f"{number}/{len(todo)} {name}, {view}", flush=True)
    print(f"{len(todo) - len(failed)} drawn, {len(failed)} failed{': ' + ', '.join(failed) if failed else ''}")
    return int(bool(failed))


def cut_again(args) -> int:
    """The pictures there are, from their originals."""
    made, comfy, lost = drawn(), Comfy(args.url), []
    names = [name.replace("_", " ") for name in args.names] or list(made)
    if unknown := [name for name in names if name not in made]:
        raise Wrong(f"no picture of {', '.join(unknown)}")
    for name in names:
        entry = made[name]
        has = [view for view in VIEWS if view in entry]
        if not all(original_of(name, view).is_file() for view in ("front", *has)):
            lost.append(name)
            continue
        # The views stay noted all along: stopped in the middle, this has not lost them.
        keep(comfy, name, original_of(name).read_bytes(), made, {view: entry[view] for view in has})
        for view in has:
            keep_view(comfy, name, view, original_of(name, view).read_bytes(), made)
    print(f"{len(names) - len(lost)} cut again")
    if lost:
        print(f"{len(lost)} left as they were, their originals are not in {ORIGINALS}: {', '.join(lost)}")
    return int(bool(lost))


def files_of(entry: dict) -> list[str]:
    return [f"{folder}/{entry['file']}.avif" for folder in (*SIZES, *(view for view in VIEWS if view in entry))]


def left_out(api, made: dict[str, dict]) -> list[str]:
    """The pictures the dataset has and this computer does not: sending from here would take them away."""
    from huggingface_hub.errors import RepositoryNotFoundError

    try:
        if not api.file_exists(DATASET, PICTURES.name, repo_type="dataset"):
            return []
        there = json.loads(Path(api.hf_hub_download(DATASET, PICTURES.name, repo_type="dataset")).read_text(encoding="utf-8"))
    except RepositoryNotFoundError:
        return []
    return [name if view == "file" else f"{name} ({view})" for name, entry in there.items() for view in ("file", *VIEWS)
            if view in entry and view not in made.get(name, {}) and (view == "file" or name in made)]


def in_parts(api, repo: str, new: dict[str, Path], what: str) -> None:
    """Adds these files, by their names there, `PART` at a time."""
    from huggingface_hub import CommitOperationAdd

    from . import publish

    names, sent = sorted(new), 0
    try:
        for start in range(0, len(names), PART):
            part = names[start:start + PART]
            api.create_commit(repo, repo_type="dataset", commit_message=f"Add {len(part)} {what} of the characters",
                              operations=[CommitOperationAdd(name, new[name]) for name in part])
            sent += len(part)
            print(f"{sent}/{len(names)} {what} sent", flush=True)
    except Exception as exc:   # the library and its transfer raise their own kinds, and plain ones
        raise Wrong(f"{sent} of {len(names)} {what} were sent: {exc.__cause__ or exc}. {publish.HINT} Run it again to go on") from exc


def send_new(api, place) -> None:
    """The pictures that are not there yet, `PART` at a time: thousands in one commit can fail near the end and leave
    nothing. The page does not ask for them until the list of pictures goes, last, with what changed. Stopped, it goes
    on from the parts that arrived."""
    there = place.there(api)
    new = {name: file for file in FOLDER.rglob("*.avif") if (name := file.relative_to(FOLDER).as_posix()) not in there}
    if len(new) > PART:
        api.create_repo(place.repo, repo_type="dataset", exist_ok=True)
        in_parts(api, place.repo, new, "pictures")


def send(args) -> int:
    """`tagbook characters publish`"""
    import httpx
    from huggingface_hub import HfApi
    from huggingface_hub.errors import HfHubHTTPError

    from . import dates, originals, publish

    if stale() is not False or not (LIST.parent / "README.md").is_file():
        raise Wrong("the list of the characters is not up to date: run `tagbook characters data`")
    made = drawn()
    if lacking := [name for name, entry in made.items() if not all((FOLDER / file).is_file() for file in files_of(entry))]:
        raise Wrong(f"{len(lacking)} have a picture that is not in {FOLDER}: {', '.join(lacking[:8])}")
    dates.fill()   # also with --dry-run: it is what goes
    api = HfApi()
    try:
        changed = []
        for place in (publish.Place("data", FOLDER, DATASET, "dataset", apart=originals.THERE), publish.Place("page", PAGE, SPACE, "space", leave=FOLDER.name)):
            if count := place.changed(api):
                changed.append(place)
                print(f"{place.name}: {count} files change in {place.kind} {place.repo}")
        # The originals go last: the page does not need them.
        new, gone_too = originals.changes(publish.Place("originals", ORIGINALS, DATASET, "dataset").there(api), made)
        if new or gone_too:
            print(f"originals: {len(new) + len(gone_too)} files change in dataset {DATASET}, {sum(file.stat().st_size for file in new.values()) / 1e6:.0f} MB to send")
        if (changed or new or gone_too) and not (FOLDER / "about").is_dir() and any(name.startswith("about/") for name in publish.Place(
                "data", FOLDER, DATASET, "dataset").there(api)):
            raise Wrong("the texts on who the characters are would be taken away: run `tagbook characters fetch`, or `characters about`")
        if not changed and not new and not gone_too:
            print("nothing to send")
            return 0
        print(f"{len(made)} characters have a picture, {sum('back' in entry for entry in made.values())} of them the back")
        if gone := left_out(api, made):
            print(f"they would be taken away: {len(gone)} ({', '.join(gone[:8])}{', ...' if len(gone) > 8 else ''})")
            if not args.take_away and not args.dry_run:
                raise Wrong("the dataset has pictures that are not here. Send from the computer that drew them, "
                            "or with --take-away when they are to leave")
        if args.dry_run:
            return 0
        if not args.yes:
            if not sys.stdin.isatty():
                print("nothing was sent: nobody is here to answer. With the owner's yes, run it again with --yes")
                return 0
            if input("Send this to Hugging Face, where anyone can see it? [y/N] ").strip().lower() not in ("y", "yes"):
                print("nothing was sent")
                return 0
        publish.signed_in(api)
        for place in changed:
            if place.kind == "dataset":
                send_new(api, place)
        publish.send(api, changed, "the characters", None)
        originals.send(api, DATASET, new, gone_too)
    except (HfHubHTTPError, httpx.HTTPError, OSError) as exc:
        raise Wrong(f"Hugging Face: {exc}") from exc
    print(f"https://huggingface.co/spaces/{SPACE}")
    return 0


class Files(SimpleHTTPRequestHandler):
    """The browser asks each time whether a file changed. Windows can have other types for these."""
    extensions_map = SimpleHTTPRequestHandler.extensions_map | {
        ".js": "text/javascript", ".json": "application/json", ".avif": "image/avif"}

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def log_message(self, *what) -> None:
        pass


class Server(ThreadingHTTPServer):
    allow_reuse_address = False   # on Windows it would share the port with another program

    def handle_error(self, request, client_address) -> None:
        if not isinstance(sys.exc_info()[1], ConnectionError):   # a browser that gave up on a file
            super().handle_error(request, client_address)


def serve(args) -> int:
    if not LIST.is_file():
        raise Wrong("the page has no characters yet: run `tagbook characters data`")
    try:
        server = Server(("127.0.0.1", args.port), lambda *each: Files(*each, directory=str(PAGE)))
    except OSError as exc:
        raise Wrong(f"port {args.port} is taken: give another one with --port") from exc
    with server:
        address = f"http://127.0.0.1:{server.server_port}/"
        print(f"{address}  (Ctrl+C ends it)")
        if not args.no_browser:
            webbrowser.open(address)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


def run(args) -> int:
    from . import about, batch, originals

    try:
        return {"data": data, "about": about.run, "fetch": originals.fetch, "batch": batch.run, "draw": draw, "views": views, "cut": cut_again, "serve": serve, "publish": send}[args.what](args)
    except FileNotFoundError:
        raise
    except Refused as exc:
        raise Wrong(str(exc)) from exc
    except (OSError, http.client.HTTPException) as exc:
        if args.what in ("draw", "views", "cut", "batch"):
            raise Wrong(f"ComfyUI did not answer: {exc}") from exc
        raise
