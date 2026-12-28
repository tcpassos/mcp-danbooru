"""Sends the Tagbook to Hugging Face: its pictures, its data and its page.

The dataset, named in tagbook/pictures.toml, has the files of pictures/ and a copy of
tagbook/pictures.json. What to send comes from comparing that copy with the one here, which needs no
account. The pictures that are new or were drawn again are added and the ones that left the list are
taken away, all in one commit, so that whoever reads the dataset never finds the list and the files
apart. Sending needs an account that can write there: `hf auth login`, or the variable HF_TOKEN.

tagbook/published.txt says which list was sent last. When the dataset has another one, it was sent
from a branch that is not in this one, and sending from here would undo it.

Then what `tagbook build` made goes to the folder tagbook/ of the dataset, and page/ to the Space, which
reads everything from the dataset.
"""
from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from . import page, pictures
from .errors import Wrong
from .paths import KEPT, ROOT
from .sentences import settings

LIST = pictures.MANIFEST.name
LAST = KEPT / "published.txt"
PAGE = ROOT / "page"
HINT = ("Either this account cannot write there (`hf auth login`, or HF_TOKEN), or the network does not let the transfer "
        "through (HF_HUB_DISABLE_XET=1 uses huggingface.co alone).")


def published(api, repo: str) -> tuple[str, bytes]:
    """The commit the dataset is at, and its list."""
    at = api.repo_info(repo, repo_type="dataset").sha
    if not api.file_exists(repo, LIST, repo_type="dataset", revision=at):
        return at, b"{}"
    path = api.hf_hub_download(repo, LIST, repo_type="dataset", revision=at)
    return at, Path(path).read_bytes()


def files(who: str, entry: dict[str, str]) -> list[str]:
    return [pictures.path(who, size, entry["file"]).as_posix() for size in pictures.SIZES]


def changes(here: dict[str, dict[str, dict]], there: dict[str, dict[str, dict]]) -> tuple[list, list, list]:
    """(new, drawn again, gone), each a list of (who, tag, entry)."""
    now = {(who, tag): entry for who, tags in here.items() for tag, entry in tags.items()}
    before = {(who, tag): entry for who, tags in there.items() for tag, entry in tags.items()}
    return ([(*key, entry) for key, entry in now.items() if key not in before],
            [(*key, entry) for key, entry in now.items() if key in before and before[key] != entry],
            [(*key, entry) for key, entry in before.items() if key not in now])


def not_here(added: list, folder: Path) -> list[str]:
    """The tags whose picture in the folder is missing, or is not the one of the list."""
    def is_here(who: str, entry: dict[str, str]) -> bool:
        paths = [folder / name for name in files(who, entry)]
        return all(path.is_file() for path in paths) and pictures.digest(paths[0].read_bytes()) == entry["picture"]

    return [tag for who, tag, entry in added if not is_here(who, entry)]


def last() -> str:
    return LAST.read_text(encoding="utf-8").strip() if LAST.is_file() else ""


def mark(listed: bytes) -> None:
    pictures.write_whole(LAST, f"{pictures.digest(listed)}\n".encode())


def some(what: list) -> str:
    return ", ".join(tag for _, tag, _ in what[:8]) + (", ..." if len(what) > 8 else "")


# --------------------------------------------------------------------------- the pictures

@dataclass
class Pictures:
    """What is to change in the dataset."""
    at: str          # the commit it was compared with
    listed: bytes    # the list here
    new: list
    again: list
    gone: list
    held: set        # the files the dataset has, with their pictures

    def __bool__(self) -> bool:
        return bool(self.new or self.again or self.gone)

    def __str__(self) -> str:
        return ", ".join(f"{len(which)} {what}" for what, which in (
            ("new", self.new), ("drawn again", self.again), ("gone", self.gone)) if which)

    def drawn(self) -> list:
        """The ones to upload. The picture of a renamed tag is there already, under the same file."""
        return [(who, tag, entry) for who, tag, entry in self.new + self.again
                if not all((name, entry["picture"]) in self.held for name in files(who, entry))]


def compare(api, undo_others: bool = False) -> Pictures:
    listed = pictures.MANIFEST.read_bytes()   # once: `draw` may be writing it
    at, sent = published(api, settings()["dataset"])
    here, there = json.loads(listed), json.loads(sent)
    held = {(name, entry["picture"]) for who, tags in there.items() for entry in tags.values() for name in files(who, entry)}
    found = Pictures(at, listed, *changes(here, there), held)
    if found and there and not undo_others and pictures.digest(sent) != last():
        raise Wrong("the dataset has pictures sent from another branch, and these changes would undo them. "
                    "Merge that branch into this one first")
    return found


def check(found: Pictures, folder: Path, up_to: int) -> None:
    """Whether they can be sent from here."""
    if lacking := not_here(found.drawn(), folder):
        raise Wrong(f"{len(lacking)} of them are not in {folder} as the list says: {', '.join(lacking[:8])}. "
                    "Send from the machine that drew them, or draw them again here: "
                    "`tagbook draw --only <tag> --again`")
    if (count := len(found.new) + len(found.again) + len(found.gone)) > up_to:
        raise Wrong(f"{count} pictures change, more than {up_to}. Ask the owner, then run it with --up-to {count}")


def send_pictures(api, found: Pictures, folder: Path) -> None:
    from huggingface_hub import CommitOperationAdd, CommitOperationDelete

    repo = settings()["dataset"]
    kept = {name for who, tags in json.loads(found.listed).items() for entry in tags.values() for name in files(who, entry)}
    added = [name for who, _, entry in found.drawn() for name in files(who, entry)]
    left = [name for who, _, entry in found.gone for name in files(who, entry) if name not in kept]
    try:
        done = api.create_commit(
            repo, [*(CommitOperationAdd(name, folder / name) for name in added),
                   *(CommitOperationDelete(name) for name in left), CommitOperationAdd(LIST, found.listed)],
            commit_message=f"Update the pictures: {found}", repo_type="dataset",
            parent_commit=found.at)   # refused if someone else sent something meanwhile
    except Exception as exc:   # the library and its transfer raise their own kinds, and plain ones
        raise Wrong(f"{repo} did not take them: {exc.__cause__ or exc}. {HINT} "
                    "`tagbook publish --dry-run` says what is there") from exc
    mark(found.listed)
    print("pictures:", done.commit_url)


# --------------------------------------------------------------------------- the page

@dataclass(frozen=True)
class Place:
    """A folder of Hugging Face, and the one here that it is a copy of."""
    name: str
    folder: Path
    repo: str
    kind: str
    below: str = ""
    leave: str = ""   # a folder in it that does not go
    apart: str = ""   # a folder there that is not of this copy: it is neither compared nor taken away

    def there(self, api) -> dict[str, str]:
        """The files there and their digests, as Hugging Face lists them: nothing is downloaded."""
        from huggingface_hub import RepoFile
        from huggingface_hub.errors import EntryNotFoundError, RepositoryNotFoundError

        there = {}
        try:
            for file in api.list_repo_tree(self.repo, self.below or None, recursive=True, repo_type=self.kind):
                if isinstance(file, RepoFile) and file.path != ".gitattributes" and not (   # Hugging Face's own
                        self.apart and file.path.startswith(f"{self.apart}/")):
                    there[file.path.removeprefix(f"{self.below}/")] = file.lfs.sha256 if file.lfs else file.blob_id
        except (EntryNotFoundError, RepositoryNotFoundError):
            pass
        return there

    def changed(self, api) -> int:
        """How many files are not the same there."""
        return self.compared(api)[0]

    def compared(self, api) -> tuple[int, list[str]]:
        """The same, and those there that are not here."""
        there = self.there(api)
        here = {file.relative_to(self.folder).as_posix(): file.read_bytes()
                for file in self.folder.rglob("*")
                if file.is_file() and file.relative_to(self.folder).parts[0] != self.leave}
        same = sum(there.get(name) in (hashlib.sha256(data).hexdigest(),
                                       hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest())   # as git names it
                   for name, data in here.items())
        return len(here.keys() | there.keys()) - same, sorted(there.keys() - here.keys())


def places() -> list[Place]:
    """The data first: a page newer than its data would not open."""
    return [Place("data", page.BUILT, settings()["dataset"], "dataset", KEPT.name),
            Place("page", PAGE, settings()["space"], "space")]


def has_pictures(api) -> str:
    """The commit of the dataset, when it has the pictures the page asks for."""
    at, sent = published(api, settings()["dataset"])
    if pictures.digest(sent) != pictures.digest(pictures.MANIFEST.read_bytes()):
        raise Wrong("the list of pictures here is not the one of the dataset: `tagbook publish pictures` first")
    return at


def send_page(api, changed: list[Place]) -> None:
    send(api, changed, "the Tagbook", has_pictures(api))
    print(f"https://huggingface.co/spaces/{settings()['space']}")


def send(api, changed: list[Place], whole: str, at: str | None) -> None:
    """`at` is the commit the dataset has to be at still, when there is one."""
    done = "nothing was sent"
    try:
        for place in changed:
            if place.kind == "space":
                api.create_repo(place.repo, repo_type="space", space_sdk="static", exist_ok=True)
            elif not at:
                api.create_repo(place.repo, repo_type="dataset", exist_ok=True)
            print(f"{place.name}:", api.upload_folder(
                repo_id=place.repo, repo_type=place.kind, folder_path=place.folder, path_in_repo=place.below or None,
                delete_patterns=(place.compared(api)[1] or None) if place.apart else "*", commit_message=f"Update the {place.name} of {whole}",
                parent_commit=at if place.kind == "dataset" else None,
                **({"ignore_patterns": f"{place.leave}/*"} if place.leave else {})).commit_url)
            done = f"the {place.name} was sent and the rest was not"
    except Exception as exc:   # the library and its transfer raise their own kinds, and plain ones
        raise Wrong(f"{done}: {exc.__cause__ or exc}. {HINT} Then run it again") from exc


# --------------------------------------------------------------------------- the command

def run(args) -> int:
    """`tagbook publish`"""
    import httpx
    from huggingface_hub import HfApi
    from huggingface_hub.errors import HfHubHTTPError

    try:
        return _run(args, HfApi(), lambda: input("Send this to Hugging Face, where anyone can see it? [y/N] "))
    except FileNotFoundError:
        raise
    except (HfHubHTTPError, httpx.HTTPError, OSError) as exc:
        raise Wrong(f"Hugging Face: {exc}") from exc


def signed_in(api) -> None:
    from huggingface_hub.errors import HfHubHTTPError, LocalTokenNotFoundError

    try:
        api.whoami()
    except (LocalTokenNotFoundError, HfHubHTTPError) as exc:
        raise Wrong(f"no Hugging Face account here: the owner runs `hf auth login` or sets HF_TOKEN ({exc})") from exc


def _run(args, api, ask: Callable[[], str]) -> int:
    #: Whether it can end in something being sent: with nobody to answer, only --yes does.
    sends = not args.dry_run and (args.yes or sys.stdin.isatty())
    found, changed = None, []
    if args.what == "page":
        has_pictures(api)
    else:
        found = compare(api, args.undo_others)
        for what, which in (("new", found.new), ("drawn again", found.again), ("to take away", found.gone)):
            if which:
                print(f"pictures {what}: {len(which)} ({some(which)})")
        check(found, args.folder, sys.maxsize if args.dry_run else args.up_to)
    if args.what != "pictures":
        if (why := page.stale()) != [] and sends:
            if args.yes:   # nobody has seen what it would send
                raise Wrong("the page is behind what it is made from. Run `tagbook build`, show the owner what "
                            "`tagbook publish --dry-run` says, and then run this again")
            page.run()
        behind = why != [] and not sends   # there is no telling yet what changes in its data
        if behind:
            print("data: it is built again first,", f"{' and '.join(why)} changed" if why else "it was not on this computer")
        for place in places():
            if behind and place.kind == "dataset":
                changed.append(place)
            elif count := place.changed(api):
                changed.append(place)
                print(f"{place.name}: {count} files change")
    if not found and not changed:
        print("nothing to send")
        if found is not None and not args.dry_run:
            mark(found.listed)   # one that stopped at the last moment has none
        return 0
    if args.dry_run:
        return 0
    if not sends:
        print("nothing was sent: nobody is here to answer. With the owner's yes, run it again with --yes")
        return 0
    if not args.yes and ask().strip().lower() not in ("y", "yes"):
        print("nothing was sent")
        return 0
    signed_in(api)
    if found:
        send_pictures(api, found, args.folder)
        print(f"commit {KEPT.name}/{LAST.name} with {LIST}, and take them to the main branch soon")
    if changed:
        send_page(api, changed)
    return 0
