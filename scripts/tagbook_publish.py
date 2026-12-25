"""Sends the Tagbook to Hugging Face: its pictures, its data and its page.

    uv run --extra pictures python scripts/tagbook_publish.py plan
    uv run --extra pictures python scripts/tagbook_publish.py send
    uv run --extra pictures python scripts/tagbook_publish.py page

The dataset, named in tagbook/pictures.toml, has the files of pictures/ and a copy of
tagbook/pictures.json. `plan` compares that copy with the one here: it needs no account. `send`
adds the pictures that are new or were drawn again and takes away the ones that left the list, all
in one commit, so that whoever reads the dataset never finds the list and the files apart. It needs
an account that can write there: `hf auth login`, or the variable HF_TOKEN.

tagbook/published.txt says which list was sent last. When the dataset has another one, it was sent
from a branch that is not in this one, and sending from here would undo it.

`page` sends what scripts/build_tagbook.py made to the folder tagbook/ of the dataset, and page/ to
the Space, which reads everything from the dataset. Run it after `send`.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import tagbook_pictures as pictures
from tagbook_sentences import KEPT, ROOT, TAGS, Wrong, settings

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


def send_page(api, data: Path) -> None:
    """The data first: a page newer than its data would not open."""
    try:
        names = json.loads((data / "index.json").read_text(encoding="utf-8"))["names"]
    except (FileNotFoundError, ValueError):
        names = []
    if sorted(names) != sorted(json.loads(TAGS.read_text(encoding="utf-8"))):
        raise Wrong(f"{data} does not have the tags of {TAGS.name}. Make it again: scripts/build_tagbook.py {data}")
    asked = settings()
    dataset, space = asked["dataset"], asked["space"]
    at, sent = published(api, dataset)
    if pictures.digest(sent) != pictures.digest(pictures.MANIFEST.read_bytes()):
        raise Wrong("the list of pictures here is not the one of the dataset: run `plan`, and `send` when it says so")
    done = "nothing was sent"
    try:
        api.create_repo(space, repo_type="space", space_sdk="static", exist_ok=True)
        print("data:", api.upload_folder(
            repo_id=dataset, repo_type="dataset", folder_path=data, path_in_repo=KEPT.name, delete_patterns="*",
            commit_message="Update the data of the Tagbook", parent_commit=at).commit_url)
        done = "the data was sent and the page was not"
        print("page:", api.upload_folder(repo_id=space, repo_type="space", folder_path=PAGE, delete_patterns="*",
                                         commit_message="Update the page").commit_url)
    except Exception as exc:   # the library and its transfer raise their own kinds, and plain ones
        raise Wrong(f"{done}: {exc.__cause__ or exc}. {HINT} Then run `page` again") from exc
    print(f"https://huggingface.co/spaces/{space}")


def some(what: list) -> str:
    return ", ".join(tag for _, tag, _ in what[:8]) + (", ..." if len(what) > 8 else "")


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("what", choices=["plan", "send", "page"])
    parser.add_argument("--folder", type=Path, default=ROOT / "pictures", help="where the pictures are kept")
    parser.add_argument("--data", type=Path, default=ROOT / "build" / "tagbook",
                        help="with `page`: where scripts/build_tagbook.py wrote")
    parser.add_argument("--up-to", type=int, default=300, metavar="N",
                        help="send nothing when more pictures than this (%(default)s) change: the owner decides")
    parser.add_argument("--undo-others", action="store_true",
                        help="send even over what another branch sent, which is lost: the owner decides")
    args = parser.parse_args(argv)

    import httpx
    from huggingface_hub.errors import HfHubHTTPError

    try:
        if args.what == "page":
            from huggingface_hub import HfApi
            send_page(HfApi(), args.data)
            return 0
        return run(args)
    except Wrong as exc:
        print(f"error: {exc}", file=sys.stderr)
    except (HfHubHTTPError, httpx.HTTPError, OSError) as exc:
        print(f"error: Hugging Face: {exc}", file=sys.stderr)
    return 1


def run(args) -> int:
    from huggingface_hub import CommitOperationAdd, CommitOperationDelete, HfApi
    from huggingface_hub.errors import HfHubHTTPError, LocalTokenNotFoundError

    api, repo = HfApi(), settings()["dataset"]
    listed = pictures.MANIFEST.read_bytes()   # once: `draw` may be writing it
    at, sent = published(api, repo)
    here, there = json.loads(listed), json.loads(sent)
    new, again, gone = changes(here, there)
    print(f"https://huggingface.co/datasets/{repo}: {sum(map(len, there.values()))} pictures")
    for what, which in (("new", new), ("drawn again", again), ("to take away", gone)):
        if which:
            print(f"{what}: {len(which)} ({some(which)})")
    if not (count := len(new) + len(again) + len(gone)):
        print("nothing to send")
        if args.what == "send":
            mark(listed)   # a send that stopped at the last moment has none
        return 0
    if there and not args.undo_others and pictures.digest(sent) != last():
        raise Wrong("the dataset has pictures sent from another branch, and these changes would undo them. "
                    "Merge that branch into this one first")
    # The picture of a renamed tag is there already, under the same file.
    held = {(name, entry["picture"]) for who, tags in there.items() for entry in tags.values() for name in files(who, entry)}
    drawn = [(who, tag, entry) for who, tag, entry in new + again
             if not all((name, entry["picture"]) in held for name in files(who, entry))]
    if lacking := not_here(drawn, args.folder):
        raise Wrong(f"{len(lacking)} of them are not in {args.folder} as the list says: {', '.join(lacking[:8])}. "
                    "Send from the machine that drew them, or draw them again here: "
                    "tagbook_pictures.py draw --only <tag> --again")
    if args.what == "plan":
        return 0
    if count > args.up_to:
        raise Wrong(f"{count} pictures change, more than {args.up_to}. Ask the owner, then run it with --up-to {count}")

    kept = {name for who, tags in here.items() for entry in tags.values() for name in files(who, entry)}
    added = [name for who, _, entry in drawn for name in files(who, entry)]
    left = [name for who, _, entry in gone for name in files(who, entry) if name not in kept]
    message = ", ".join(f"{len(which)} {what}" for what, which in (("new", new), ("drawn again", again), ("gone", gone))
                        if which)
    try:
        api.whoami()
    except (LocalTokenNotFoundError, HfHubHTTPError) as exc:
        raise Wrong(f"no Hugging Face account here: the owner runs `hf auth login` or sets HF_TOKEN ({exc})") from exc
    try:
        done = api.create_commit(
            repo, [*(CommitOperationAdd(name, args.folder / name) for name in added),
                   *(CommitOperationDelete(name) for name in left), CommitOperationAdd(LIST, listed)],
            commit_message=f"Update the pictures: {message}", repo_type="dataset",
            parent_commit=at)   # refused if someone else sent something meanwhile
    except Exception as exc:   # the library and its transfer raise their own kinds, and plain ones
        raise Wrong(f"{repo} did not take them: {exc.__cause__ or exc}. {HINT} Run `plan` to see what is there") from exc
    mark(listed)
    print("sent:", done.commit_url)
    return 0


if __name__ == "__main__":
    sys.exit(main())
