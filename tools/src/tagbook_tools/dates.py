"""When each character was drawn, by which model, and whether the model could know it.

A model knows the characters of when its training data was made: --known-until says until which day. One that came to Danbooru
later is drawn from its tags alone. `made.json` has the day and the model of each front, and `recent.json` the characters
their model could not know, which the page says and `characters batch --redraw-recent` draws again with a later model.
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date

from . import characters
from .pictures import write_whole
from .sentences import settings


def made_file():
    return characters.FOLDER / "made.json"


def recent_file():
    return characters.FOLDER / "recent.json"


def reminder() -> str:
    """What the model says of itself, for whoever chooses the day."""
    said = settings()["characters"]["known_until"]
    return (f"{said['model']} says it knows the characters until {said['day']}, as looked up on {said['looked']}. "
            f"If it has a newer version, change it in tagbook/pictures.toml: {said['card']}")


def usual(known: dict[str, list]) -> str:
    """The day for a front with none written down: the one most fronts of this model have, or what the model says."""
    model = settings()["model"]["name"]
    given = Counter(until for _, by, until in known.values() if by == model)
    return given.most_common(1)[0][0] if given else settings()["characters"]["known_until"]["day"]


def too_new(name: str, day: str) -> bool:
    """Whether the character came to Danbooru after this day, and not only its name of today."""
    from mcp_danbooru import vocab

    return vocab.default().check(name, day)["status"] == "too_new"


def read() -> dict[str, list]:
    """{name: [day, model, the day it knows until]}."""
    return unpacked(json.loads(made_file().read_text(encoding="utf-8"))) if made_file().is_file() else {}


def unpacked(kept: dict) -> dict[str, list]:
    return {name: [day, *kept["models"][model]] for name, (day, model) in kept.get("pictures", {}).items()}


def write(all_of: dict[str, list]) -> None:
    models = sorted({tuple(one[1:]) for one in all_of.values()})
    kept = {"models": models, "pictures": {name: [one[0], models.index(tuple(one[1:]))] for name, one in sorted(all_of.items())}}
    write_whole(made_file(), json.dumps(kept, ensure_ascii=False, separators=(",", ":")).encode())


def drawn_now(name: str, until: str | None = None) -> None:
    """Writes down a front that was just drawn."""
    with characters.NOTING:
        known = read()
        write(known | {name: [date.today().isoformat(), settings()["model"]["name"], until or usual(known)]})


def fill(theirs: dict[str, list] | None = None, only_look: bool = False) -> list[str]:
    """Brings both files up to date with the pictures there are, and gives the recent ones. One with nothing written has the
    day of `theirs`, or the one of its original, which the model of now drew."""
    with characters.NOTING:
        made, known = characters.drawn(), read()
        until = usual(known)
        for name in made.keys() - known.keys():
            original = characters.original_of(name)
            if name in (theirs or {}):
                known[name] = theirs[name]
            elif original.is_file():
                known[name] = [date.fromtimestamp(original.stat().st_mtime).isoformat(), settings()["model"]["name"], until]
        known = {name: one for name, one in known.items() if name in made}
        some = sorted(name for name, one in known.items() if too_new(name, one[2]))
        if only_look:
            return some
        write(known)
        write_whole(recent_file(), json.dumps(some, ensure_ascii=False, separators=(",", ":")).encode())
        return some
