"""`tagbook characters batch`: the front, the face and the back of many characters, on several machines at once.

Nobody looks at these. Only the cutting is checked (judge.py): a front that was cut badly is drawn again with another
seed, and when none is right, the character stays without a picture. So does a view, and the sheet goes without it.
Only what is lacking is drawn: `--views front` now and `--views face back` another day come to the same as all at once.
What was left out is written down, so that it is not tried again each time.
"""
from __future__ import annotations

import io
import json

from . import characters, dates, judge
from .pictures import Comfy, digest, machines, ready, shared, write_whole

#: How many seeds each view gets.
SEEDS = {"front": 3, "face": 2, "back": 3}
#: Characters at a time in each machine: most of a turn is on the way, and not in the card.
AT_ONCE = {"pod": 6, "url": 2}
#: Seconds for each view on the card of `tagbook pods`, an RTX 4090. The three together took 16 for each of 948 characters;
#: how much of it is each one's is a guess.
SECONDS = {"front": 5, "face": 5, "back": 7}


def record():
    """What came of each: {name: {view: why it was left out, or nothing when it was drawn}}."""
    return characters.ORIGINALS / "batch.json"


def came() -> dict[str, dict[str, str]]:
    return json.loads(record().read_text(encoding="utf-8")) if record().is_file() else {}


def take_off(names: list[str], views: list[str]) -> None:
    """Writes down what a person took off the page, so that it does not come back by itself."""
    done = came()
    for name in names:
        done[name] = done.get(name, {}) | dict.fromkeys(views, "taken off")
    write_whole(record(), json.dumps(done, ensure_ascii=False, indent=0).encode())


def put_back(name: str, view: str) -> None:
    """One drawn by its name is on the page again, whatever was written down of it."""
    done = came()
    if done.get(name, {}).pop(view, None):
        write_whole(record(), json.dumps(done, ensure_ascii=False, indent=0).encode())


def lacking(name: str, made: dict, done: dict, views: list[str]) -> list[str]:
    """Which of these views are still to draw. Not one there is, nor one that was left out or taken off. The others are
    drawn from the front, so without it there are none."""
    why = done.get(name, {})
    if name not in made and ("front" not in views or why.get("front")):
        return []
    has = {"front", *made[name]} if name in made else set()
    return [view for view in SEEDS if view in views and view not in has and not why.get(view)]


def run(args) -> int:
    found, made, done = characters.records(), characters.drawn(), came()
    known = {one["name"].replace("_", " "): one for one in reversed(found)}
    names = characters.most_used(found, args.top)
    until = args.known_until
    print(dates.reminder())
    # Those to draw again, with the views they have now: a front that was drawn again has none.
    recent = {name: [view for view in SEEDS if view == "front" or view in made[name]]
              for name in dates.fill(only_look=True)} if args.redraw_recent else {}

    def still(name: str) -> list[str]:
        """What is still to draw of it: what it lacks or, of one to draw again, the front and the views it has."""
        if not args.redraw_recent:
            return lacking(name, made, done, args.views)
        return recent.get(name, [])

    everyone, names = names, [name for name in names if not dates.too_new(name, until)]
    if other := sum(bool(still(name)) for name in set(everyone) - set(names)):
        print(f"{other} passed over, new on Danbooru after {until}")
    if args.people:   # with little known about it, a robot or a Pokemon comes out as something else
        everyone, names = names, [name for name in names if characters.gender(known[name])]
        if other := sum(bool(still(name)) for name in set(everyone) - set(names)):
            print(f"{other} passed over, not known to be a girl or a boy")
    needs = {name: some for name in names if (some := still(name))}
    # The others are drawn from the picture of the front as it came, which is only where it was drawn.
    if far := [name for name in needs if name in made and not args.redraw_recent and not characters.original_of(name).is_file()]:
        print(f"{len(far)} left as they are, the originals of their fronts are not in {characters.ORIGINALS}")
    todo = [name for name in needs if name not in set(far)]
    count = {view: sum(view in needs[name] for name in todo) for view in SEEDS}
    if "front" not in args.views and (none := sum(name not in made for name in names)):
        print(f"{none} have no front yet, and the other views are drawn from it")
    working = len(machines(args)) if not args.dry_run else args.cards
    print(f"{len(todo)} characters to draw{' again' if args.redraw_recent else ''}, about {sum(count[view] * SECONDS[view] for view in SEEDS) / 60 / working:.0f} minutes on "
          f"{working} RTX 4090{': ' + ', '.join(todo[:8]) + (', ...' if len(todo) > 8 else '') if todo else ''}")
    if todo:
        print(", ".join(f"{number} {view}" for view, number in count.items() if number))
    if args.dry_run or not todo:
        return 0
    there = [(comfy, ready(comfy)) for comfy in machines(args)]
    for comfy, _ in there:   # before the first picture, and not at the first back
        if count["back"]:
            characters.reference(comfy)
        characters.remover(comfy)

    def write(name: str, view: str, why: str) -> None:
        with characters.NOTING:
            done.setdefault(name, {})[view] = why
            write_whole(record(), json.dumps(done, ensure_ascii=False, indent=0).encode())

    def one(comfy: Comfy, files: dict[str, str], name: str) -> dict[str, str]:
        came_of = {}
        for view in still(name):   # again here: another machine may have begun it
            came_of[view] = draw(comfy, files, known[name], name, view, made)
            if not args.redraw_recent:   # there, the picture of before stays when none is right
                write(name, view, came_of[view])
            if view == "front" and not came_of[view]:
                dates.drawn_now(name, until)
            if view == "front" and came_of[view]:
                break
            if args.redraw_recent and came_of[view]:   # the view of before is of another front
                write(name, view, came_of[view])
                (characters.FOLDER / view / f"{made[name]['file']}.avif").unlink(missing_ok=True)
        recent.pop(name, None)
        return came_of

    drawn, failed, left = 0, [], {}
    try:
        for number, (name, entry, seconds) in enumerate(
                shared(todo, there, args.minutes, one, AT_ONCE["pod" if args.pod else "url"]), 1):
            if entry is None:
                failed.append(name)
                continue
            drawn += not entry.get("front")
            why = {view: said for view, said in entry.items() if said}
            for view in why:
                left.setdefault(view, []).append(name)
            print(f"{number}/{len(todo)} {name}: {seconds:.0f} s{''.join(f'; no {view}: {said}' for view, said in why.items())}")
    except KeyboardInterrupt:
        print("stopped")
    dates.fill()
    print(f"{drawn} characters drawn{''.join(f', {len(names)} without {view}' for view, names in left.items())}, {len(failed)} failed"
          f"{': ' + ', '.join(failed) if failed else ''}")
    if waited := sum(bool(still(name)) for name in todo):
        print(f"{waited} left: run it again to go on")
    if args.pod:
        print("The pods still cost money: `tagbook pods stop`")
    return int(bool(waited))


def draw(comfy: Comfy, files: dict[str, str], one: dict, name: str, view: str, made: dict) -> str:
    """Draws a view until one is right, and keeps it. If none is, why the last one was not."""
    from PIL import Image

    why = ""
    for turn in range(SEEDS[view]):
        seed = int(digest(name)[:8], 16) + turn * 1000
        if view == "front":
            picture = comfy.draw(characters.prompt(one), seed, files, characters.SIZE)
        else:
            picture = characters.draw_view(comfy, files, one, view, characters.original_of(name).read_bytes(), seed)
        mask = characters.mask(comfy, picture)
        if why := judge.badly_cut(view, mask.resize(Image.open(io.BytesIO(picture)).size)):
            # For whoever wants to see what is left out, and never on the page.
            write_whole(characters.ORIGINALS / "left out" / f"{characters.file_name(name)}-{view}-{turn}.jpg", picture)
            continue
        mask = characters.open_mask(comfy, picture, mask)
        write_whole(characters.original_of(name, view), picture)
        if view == "front":
            characters.keep(comfy, name, picture, made, mask=mask)
        else:
            characters.keep_view(comfy, name, view, picture, made, mask=mask)
        return ""
    return why
