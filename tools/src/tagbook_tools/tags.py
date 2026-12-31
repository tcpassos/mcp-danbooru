"""Reads Danbooru again: the tags, and all that is made from what it says of them.

Each part is a program of its own, so that the memory of one is free for the next and none works
with what another read before. They run in the order of PARTS, because each uses what those before
it wrote. The date of the index is written at the end, and until then build/tags.json says which
parts are left: a run that stops halfway leaves the data of two days mixed.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib
import json
import subprocess
import sys

import httpx

from .errors import Wrong
from .paths import BUILD, ROOT

PARTS = {
    "index": "the tags and their names",
    "groups": "the groups of the wiki",
    "taxonomy": "what kind of thing each tag is",
    "meanings": "what each tag means, and the search by meaning",
    "related": "the tags used together",
    "cast": "who the characters are: looks, clothes, series and versions",
    "wiki": "what only the Tagbook uses: kinds, links to the groups and the meanings of rare tags",
}
#: The ones that can say what they would change.
DRY = ("index", "groups", "taxonomy")

LEFT = BUILD / "tags.json"
REPORT = BUILD / "tags.md"
#: What the parts write, and nobody else does.
WRITTEN = ("data", "tagbook/sources.json", "tagbook/meanings.json", "tagbook/closest.json")
#: And what the last one changes in the lists of the sentences and the pictures.
RENAMED = ("tagbook/sentences.txt", "tagbook/pictures.json")


def git(*what: str) -> str:
    try:
        done = subprocess.run(["git", *what], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=False)
    except FileNotFoundError:
        raise Wrong("this needs git: it is how the data goes back when something fails") from None
    if done.returncode:
        raise Wrong(f"git: {done.stderr.strip()}")
    return done.stdout


def changed(*paths: str) -> list[str]:
    """The files that are not as in the last commit."""
    return [line[3:] for line in git("status", "--porcelain", "--", *paths).splitlines()]


def differs(commit: str) -> dict[str, str]:
    """What the parts write that is not as in a commit: file and digest."""
    names = git("diff", "--name-only", commit, "--", *WRITTEN).splitlines()
    return {name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest() if (ROOT / name).is_file() else "gone"
            for name in names}


def left() -> dict:
    """{"date", "parts", "from", "new_meanings"} of a run that did not end, or nothing. `from` is the commit it began at,
    when there was nothing uncommitted that going back to it would lose."""
    if not LEFT.is_file():
        return {}
    found = json.loads(LEFT.read_text(encoding="utf-8"))
    # As it was before: it was put back with git. A commit of what was left halfway does not count.
    return found if differs(found["from"] or "HEAD") else {}


def cut_short() -> str | None:
    """What to do about a run that did not end."""
    if not (found := left()):
        return None
    on = f"go on with `tagbook tags {' '.join(f'--only {part}' for part in found['parts'])}{' --new-meanings' if found.get('new_meanings') else ''}`"
    back = f", or go back with `git restore --source {found['from']} {' '.join(WRITTEN + RENAMED)}`" if found["from"] else ""
    return f"the last `tagbook tags` did not end. If none is running, {on}{back}"


def run(only: list[str] | None = None, dry_run: bool = False, discover: list[str] | None = None,
        new_meanings: bool = False) -> int:
    """`tagbook tags`"""
    parts = [part for part in PARTS if not only or part in only]
    if new_meanings and (dry_run or "wiki" not in parts):
        raise Wrong("--new-meanings goes with the part wiki, and without --dry-run")
    if discover is not None:
        if parts != ["taxonomy"]:
            raise Wrong("--discover goes with --only taxonomy")
        from .taxonomy import discover as sections
        print(sections(discover))
        return 0
    if dry_run:
        if only and (cannot := [part for part in parts if part not in DRY]):
            raise Wrong(f"{', '.join(cannot)}: only {', '.join(DRY)} can say what would change without writing it")
        # What the others would do depends on the new index.
        for part in parts if only else ["index"]:
            print(one(part, dry_run=True))
        return 0
    before = left()
    dirty = changed("data", "tagbook")
    if dirty and not only:
        raise Wrong(cut_short() or f"commit or put back first what changed in data/ and tagbook/, so that a run that "
                                   f"fails can be undone: {', '.join(dirty[:8])}")
    if not only:
        REPORT.unlink(missing_ok=True)
        before = {}
    todo = {*parts, *before.get("parts", ())}
    date, commit = before.get("date"), before["from"] if before else None if dirty else git("rev-parse", "HEAD").strip()
    if "index" in parts:   # all the rest is made from it, and is of another day until it is read again
        todo, date = set(PARTS), dt.date.today().isoformat()

    def keep() -> None:
        LEFT.write_text(json.dumps({"date": date, "parts": [part for part in PARTS if part in todo], "from": commit,
                                    "new_meanings": new_meanings}),
                        encoding="utf-8")

    BUILD.mkdir(exist_ok=True)
    start = differs("HEAD")
    keep()
    for part in parts:
        print(f"{part}: {PARTS[part]} ...", file=sys.stderr, flush=True)
        if subprocess.run([sys.executable, "-m", __spec__.name, *(["--new-meanings"] if new_meanings else []), part], cwd=ROOT, check=False).returncode:
            if not before and differs("HEAD") == start:
                LEFT.unlink()
                raise Wrong(f"{part} was not read, and nothing was changed")
            raise Wrong(cut_short() or f"{part} was not read")
        todo.remove(part)
        keep()
    if todo:
        print(cut_short() or "")
        return 0
    if date:
        from .index import write_date
        write_date(dt.date.fromisoformat(date))
    LEFT.unlink()
    print(f"Done. Read {REPORT.relative_to(ROOT).as_posix()} and `git diff --stat`, then run `tagbook build`")
    return 0


def one(part: str, dry_run: bool = False, new_meanings: bool = False) -> str:
    """Runs a part here, and gives its report."""
    if part == "wiki":
        from .page import read_wiki
        return read_wiki(new_meanings)
    module = importlib.import_module(f".{part}", __package__)
    return (module.run(dry_run) if part in DRY else module.run()) or ""


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")   # the console of Windows has another one
    try:
        said = one(sys.argv[-1], new_meanings="--new-meanings" in sys.argv)
    except (Wrong, httpx.HTTPError, OSError) as exc:
        sys.exit(f"error: {exc}")
    print(said)
    with REPORT.open("a", encoding="utf-8", newline="\n") as file:
        file.write(said + "\n" if said else "")
