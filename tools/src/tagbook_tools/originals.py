"""The pictures of the characters as they came from the model, kept in the dataset beside the ones of the page.

The face and the back are drawn from the original of the front, and the cutting is done again from any of them, so
whoever has them can go on. `characters publish` sends those of what is on the page, after the page, and
`characters fetch` brings to this computer what it lacks. What was left out or taken off stays on the computer that has it.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import batch, characters, dates
from .errors import Wrong
from .pictures import write_whole

#: Their folder in the dataset.
THERE = "originals"
#: Files on the way at a time.
AT_ONCE = 8


def place_of(name: str, view: str) -> str:
    """In the same folder as the pictures of the page."""
    return f"{THERE}/{characters.in_folder(name).split('/')[0]}/{characters.original_of(name, view).name}"


def views_of(entry: dict) -> list[str]:
    return ["front", *(view for view in characters.VIEWS if view in entry)]


def on_the_page(made: dict[str, dict]) -> dict[str, Path]:
    """Where each goes there, and where it is here."""
    return {place_of(name, view): characters.original_of(name, view) for name, entry in made.items() for view in views_of(entry)}


def changes(there: dict[str, str], made: dict[str, dict]) -> tuple[dict[str, Path], list[str]]:
    """(what to send, what to take away). One that is not on this computer stays there as it is."""
    wanted, record = on_the_page(made), f"{THERE}/{batch.record().name}"
    send = {}
    for name, file in {**wanted, record: batch.record()}.items():
        if file.is_file() and (name not in there or there[name] not in digests(file.read_bytes())):
            send[name] = file
    return send, [name for name in there if name.startswith(f"{THERE}/") and name not in wanted and name != record]


def digests(data: bytes) -> tuple[str, str]:
    """As Hugging Face names a large file, and as git names a small one."""
    return hashlib.sha256(data).hexdigest(), hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def send(api, repo: str, new: dict[str, Path], gone: list[str]) -> None:
    from huggingface_hub import CommitOperationDelete

    characters.in_parts(api, repo, new, "originals")
    if gone:
        api.create_commit(repo, repo_type="dataset", commit_message=f"Take away {len(gone)} originals",
                          operations=[CommitOperationDelete(name) for name in gone])


def fetch(args) -> int:
    """`tagbook characters fetch`: brings what the dataset has and this computer lacks. Nothing here is replaced."""
    import httpx
    from huggingface_hub import HfApi
    from huggingface_hub.errors import HfHubHTTPError

    api, repo = HfApi(), characters.DATASET
    down = characters.BUILD / "fetch"   # each file goes to its place only when it is whole
    try:
        at = api.repo_info(repo, repo_type="dataset").sha
        files = {file.path for file in api.list_repo_tree(repo, recursive=True, repo_type="dataset", revision=at) if hasattr(file, "size")}

        def bring(name: str) -> Path:
            return Path(api.hf_hub_download(repo, name, repo_type="dataset", revision=at, local_dir=down))

        def read(name: str) -> dict:
            return json.loads(bring(name).read_text(encoding="utf-8")) if name in files else {}

        there, record = read(characters.PICTURES.name), f"{THERE}/{batch.record().name}"
        made, came, theirs, days = characters.drawn(), batch.came(), read(record), dates.unpacked(read("made.json"))
        joined, other = {}, []
        for name, entry in there.items():
            here, why = made.get(name), came.get(name, {})
            if here is None:
                if not why.get("front"):
                    joined[name] = {key: value for key, value in entry.items() if not why.get(key)}
            elif bare(here) != bare(entry):   # drawn again on one of the two: the views would be of another front
                other.append(name)
            else:
                joined[name] = here | {view: entry[view] for view in characters.VIEWS
                                       if view in entry and view not in here and not why.get(view)}
        wanted = {}
        for name, entry in joined.items():
            wanted |= {file: characters.FOLDER / file for file in characters.files_of(entry)}
            wanted |= {place_of(name, view): characters.original_of(name, view) for view in views_of(entry)}
        wanted |= {name: characters.FOLDER / name for name in files if name.startswith("about/")}
        lacking = {name: file for name, file in wanted.items() if not file.is_file()}
        missing = [name for name in lacking if name not in files]
        lacking = {name: file for name, file in lacking.items() if name in files}
        print(f"{sum(name not in made for name in joined)} characters and {len(lacking)} files are there and not here")
        if other:
            print(f"{len(other)} are another picture here, and stay as they are: {', '.join(other[:8])}")
        if missing:
            print(f"{len(missing)} originals are not there either")
        if args.dry_run:
            return 0

        def one(item: tuple[str, Path]) -> None:
            name, file = item
            whole = bring(name)
            file.parent.mkdir(parents=True, exist_ok=True)
            whole.replace(file)

        with ThreadPoolExecutor(AT_ONCE) as several:
            for number, _ in enumerate(several.map(one, lacking.items()), 1):
                if number % 500 == 0 or number == len(lacking):
                    print(f"{number}/{len(lacking)} files", flush=True)
    except (HfHubHTTPError, httpx.HTTPError, OSError) as exc:
        raise Wrong(f"Hugging Face: {exc}. Run it again to go on") from exc
    # Only now: a list with files that did not come would open an empty sheet.
    characters.note(made | joined)
    dates.fill({name: one for name, one in days.items() if name not in made})
    if theirs:
        write_whole(batch.record(), json.dumps({name: theirs.get(name, {}) | came.get(name, {}) for name in theirs | came},
                                               ensure_ascii=False, indent=0).encode())
    shutil.rmtree(down, ignore_errors=True)
    return characters.data(args) if characters.stale() is not False else 0


def bare(entry: dict) -> dict:
    return {key: value for key, value in entry.items() if key not in characters.VIEWS}
