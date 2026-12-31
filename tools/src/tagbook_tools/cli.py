"""The command `tagbook`. Everything it takes is said here; the modules do the work."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .errors import Wrong

DESCRIPTION = """Keeps the tags of the repository and the Tagbook up to date.

Start with `tagbook status`: it changes nothing, and ends with the next step."""


def day(text: str) -> str:
    from datetime import date
    return date.fromisoformat(text).isoformat()


def status(args) -> int:
    from . import status
    return status.run()


def tags(args) -> int:
    from . import tags
    return tags.run(args.only, args.dry_run, args.discover, args.new_meanings)


def build(args) -> int:
    from . import page
    return page.run(args.dry_run)


def sentences(args) -> int:
    from . import sentences
    return {"missing": sentences.show_missing, "look": sentences.look, "add": sentences.add, "remove": sentences.remove,
            "fail": sentences.fail, "retry": sentences.retry, "check": sentences.check,
            "prompt": sentences.show_prompt}[args.what or "missing"](args)


def show(args) -> int:
    from . import show
    return show.run(args)


def draw(args) -> int:
    from . import pictures
    return pictures.draw(args)


def characters(args) -> int:
    from . import characters
    return characters.run(args)


def publish(args) -> int:
    from . import publish
    return publish.run(args)


def pods(args) -> int:
    from . import pods
    return pods.run(args)


def model(args) -> int:
    from . import model, pods
    from .paths import SETTINGS
    pods.trust()
    try:
        return model.run(args.comfyui, SETTINGS, args.dry_run, args.characters)
    except OSError as exc:
        raise Wrong(str(exc)) from exc


def parser() -> argparse.ArgumentParser:
    from .paths import ROOT
    from .tags import PARTS

    whole = argparse.ArgumentParser(prog="tagbook", description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = whole.add_subparsers(dest="command", required=True, metavar="command")

    def command(run, text: str, dry_run: str = "") -> argparse.ArgumentParser:
        made = commands.add_parser(run.__name__, help=text, description=text)
        made.set_defaults(run=run)
        if dry_run:
            made.add_argument("--dry-run", action="store_true", help=dry_run)
        return made

    def narrow(some: argparse.ArgumentParser, when: str) -> None:
        some.add_argument("--group", help=f"{when} of this group of the page")
        some.add_argument("--rule", help=f"{when} decided by this rule of rules.toml, by its name; it takes some seconds")
        some.add_argument("--like", metavar="TEXT",
                          help=f'{when} with this in the name; * is anything, as in "holding *"; a comma for the pairs')
        some.add_argument("--min-posts", type=int, metavar="N", help=f"{when} with this many posts or more, of a pair both")

    folder = {"type": Path, "default": ROOT / "pictures", "help": "where the pictures are kept (%(default)s)"}

    command(status, "what is out of date, and the next step")

    one = command(show, "how a tag or a pair stands, or all that stand in one way")
    one.add_argument("names", nargs="*", metavar="NAME", help='a tag, or two as in "arms up, smile"')
    one.add_argument("--where", choices=["in-page", "no-picture", "failed", "to-draw", "cannot-draw", "left-out"],
                     help="list all of these instead; no-picture, failed and to-draw in the format of `sentences add`")
    narrow(one, "with --where: only")

    one = command(tags, "read Danbooru again: about 40 minutes, 12 GB of memory, from a home connection",
                  "read the tags and say what would change")
    one.add_argument("--only", action="append", choices=PARTS, metavar="PART",
                     help=f"only this part, can be repeated: {', '.join(PARTS)}")
    one.add_argument("--new-meanings", action="store_true",
                     help="in the part wiki, ask only for the meanings never asked for, and keep the others as they were read")
    one.add_argument("--discover", nargs="*", metavar="PAGE",
                     help="with --only taxonomy: show the sections of the pages it reads, and of these, to write its rules")

    command(build, "make the data of the page from the files here: about 2 minutes, 9 GB of memory",
            "only say, in seconds, which tags the rules let in and leave out")

    one = command(sentences, "the sentences the pictures are drawn from; alone, the tags that have none")
    one.set_defaults(min_posts=1000, limit=100)
    what = one.add_subparsers(dest="what", metavar="what")
    lack = what.add_parser("missing", help="the tags with no line yet")
    lack.add_argument("--min-posts", type=int, default=1000)
    lack.add_argument("--limit", type=int, default=100)
    looking = what.add_parser("look", help="what a tag looks like, in posts of Danbooru")
    looking.add_argument("tag")
    looking.add_argument("--posts", type=int, default=6, choices=range(1, 13), metavar="1-12")
    adding = what.add_parser("add", help="put the lines of a file in sentences.txt")
    adding.add_argument("file", type=Path)
    adding.add_argument("--dry-run", action="store_true", help="only check them")
    removing = what.add_parser("remove", help="take the `-` off, so that they can have a picture")
    removing.add_argument("names", nargs="*", metavar="NAME", help='a tag, or two as in "arms up, smile"')
    narrow(removing, "instead of names:")
    removing.add_argument("--dry-run", action="store_true", help="only say which")
    failing = what.add_parser("fail", help="mark with `? `, keep the sentence, and do not draw the picture")
    failing.add_argument("names", nargs="*", metavar="NAME", help='a tag, or two as in "arms up, smile"')
    narrow(failing, "instead of names:")
    failing.add_argument("--dry-run", action="store_true", help="only say which")
    retrying = what.add_parser("retry", help="take the `? ` off, so that `draw` asks for the picture again")
    retrying.add_argument("names", nargs="*", metavar="NAME", help='a tag, or two as in "arms up, smile"')
    narrow(retrying, "instead of names:")
    retrying.add_argument("--dry-run", action="store_true", help="only say which")
    what.add_parser("check", help="what is wrong in sentences.txt")
    shown = what.add_parser("prompt", help="what is sent to the model")
    shown.add_argument("tag")
    shown.add_argument("--person", help="the first one who can have the tag when none is given")

    one = command(draw, "draw the missing pictures with ComfyUI", "say what is to be drawn and why; it needs no ComfyUI")
    one.add_argument("--url", action="append", help="ComfyUI's address, http://127.0.0.1:8188 when none is given; "
                                                    "can be repeated, to share the work")
    one.add_argument("--pod", action="store_true", help="use the pods of `tagbook pods`")
    one.add_argument("--minutes", type=float, default=1e9, help="stop by itself after this long; run it again to go on")
    one.add_argument("--folder", **folder)
    one.add_argument("--only", action="append", metavar="TAG", help="only this tag; can be repeated")
    one.add_argument("--again", action="store_true", help="with --only: draw it again though nothing changed")
    one.add_argument("--look", action="store_true", help="also draw again for a changed person or model")
    one.add_argument("--up-to", type=int, default=300, metavar="N",
                     help="stop before drawing when there are more than this (%(default)s): it is hours of the "
                          "graphics card, so its owner decides")

    one = command(characters, "the page of the characters: its data and its pictures")
    what = one.add_subparsers(dest="what", required=True, metavar="what")
    what.add_parser("data", help="write the list of the characters and the filters, from the files here: seconds")
    telling = what.add_parser("about", help="read in the Danbooru wiki who the characters are, for the sheets: some minutes")
    telling.add_argument("--again", action="store_true", help="also those already read: the wiki changes")
    drawing = what.add_parser("draw", help="draw characters with ComfyUI: those named, or the most used with no picture")
    drawing.add_argument("names", nargs="*", metavar="NAME", help="drawn again when it has a picture")
    drawing.add_argument("--top", type=int, metavar="N",
                         help="instead of names: of the N with the most posts, those with no picture; run it again to go on")
    drawing.add_argument("--dry-run", action="store_true", help="only say which; it needs no ComfyUI")
    drawing.add_argument("--seed", type=int, default=0, metavar="N", help="with names: another number gives another picture")
    drawing.add_argument("--remove", action="store_true",
                         help="take the named ones off the page, with their faces and backs, when none came out right")
    viewing = what.add_parser("views", help="draw the face and the back, for the sheets, of the characters with a picture")
    viewing.add_argument("names", nargs="*", metavar="NAME", help="these again; when none is given, all that lack one")
    viewing.add_argument("--only", choices=["face", "back"], help="only this one")
    viewing.add_argument("--seed", type=int, default=0, metavar="N", help="another number gives another picture")
    viewing.add_argument("--remove", action="store_true", help="take them off the page, when none came out right")
    viewing.add_argument("--dry-run", action="store_true", help="only say how many")
    many = what.add_parser("batch", help="draw the front, the face and the back of the most used with no picture, on several "
                                         "machines; only the cutting is checked; run it again to go on")
    many.add_argument("--top", type=int, required=True, metavar="N", help="of the N with the most posts")
    many.add_argument("--views", nargs="+", choices=("front", "face", "back"), default=["front", "face", "back"],
                      help="only these; run it again with others to add them (all three)")
    many.add_argument("--people", action="store_true",
                      help="only those the data knows to be a girl or a boy: robots and creatures often come out wrong")
    many.add_argument("--known-until", type=day, metavar="YYYY-MM-DD",
                      help="needed: until when the model knows the characters. Who came to Danbooru later is passed over. "
                           "Without it, the command says what the model declares")
    many.add_argument("--redraw-recent", action="store_true",
                      help="only draw again those a model drew without knowing them, and that the one of now knows, by --known-until")
    many.add_argument("--pod", action="store_true", help="use the pods of `tagbook pods`")
    many.add_argument("--url", action="append", help="ComfyUI's address; more than one with more of these")
    many.add_argument("--minutes", type=float, default=600, metavar="M", help="stop after this long (%(default)s)")
    many.add_argument("--dry-run", action="store_true", help="only say how many and how long, on --cards")
    many.add_argument("--cards", type=int, default=1, metavar="N", help="for --dry-run (%(default)s)")
    cutting = what.add_parser("cut", help="cut the drawn pictures off their ground again")
    cutting.add_argument("names", nargs="*", metavar="NAME", help="only these; when none is given, all")
    for some in (drawing, viewing, cutting):
        some.add_argument("--url", default="http://127.0.0.1:8188", help="ComfyUI's address (%(default)s)")
    sending = what.add_parser("publish", help="show what changes on Hugging Face, ask, and send the data and the page")
    sending.add_argument("--dry-run", action="store_true", help="only show what changes")
    sending.add_argument("--yes", action="store_true", help="do not ask: the owner saw what changes and agreed")
    sending.add_argument("--take-away", action="store_true", help="send even when pictures there are not here, and leave with it")
    fetching = what.add_parser("fetch", help="bring from Hugging Face the pictures and the originals that are not on this computer")
    fetching.add_argument("--dry-run", action="store_true", help="only say how many")
    serving = what.add_parser("serve", help="open the page on this computer")
    serving.add_argument("--port", type=int, default=8790, help="(%(default)s)")
    serving.add_argument("--no-browser", action="store_true", help="only say the address")

    one = command(publish, "show what changes on Hugging Face, ask, and send the pictures and the page",
                  "only show what changes")
    one.add_argument("what", nargs="?", choices=["pictures", "page"], help="only this half; both when none is given")
    one.add_argument("--yes", action="store_true", help="do not ask: the owner saw what changes and agreed")
    one.add_argument("--folder", **folder)
    one.add_argument("--up-to", type=int, default=300, metavar="N",
                     help="send nothing when more pictures than this (%(default)s) change: the owner decides")
    one.add_argument("--undo-others", action="store_true",
                     help="send even over what another branch sent, which is lost: the owner decides")

    one = command(pods, "rent graphics cards on Runpod to draw with: it costs money")
    what = one.add_subparsers(dest="what", required=True, metavar="what")
    for name, text in (("price", "what it would cost"), ("start", "rent them")):
        some = what.add_parser(name, help=text)
        some.add_argument("--cards", type=int, choices=range(1, 9), default=1)
        some.add_argument("--hours", type=float, default=1, help="after this long they delete themselves")
        some.add_argument("--community", action="store_true",
                          help="first the cheaper machines of other people, which can stop at any time; the usual ones when there are no more")
        if name == "start":
            some.add_argument("--up-to-dollars", type=float, required=True, help="what the owner agreed to spend")
    what.add_parser("status", help="which are there, and which are ready")
    what.add_parser("stop", help="delete them")

    one = command(model, "put the model of the pictures in a ComfyUI", "only say what is missing, and its size")
    one.add_argument("comfyui", type=Path, help="the folder of ComfyUI, which has `models` in it")
    one.add_argument("--characters", action="store_true", help="also what the pictures of the characters need")
    return whole


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", line_buffering=True)   # the console of Windows has another one
    try:
        asked = parser()
        args = asked.parse_args(argv)
        if args.command == "draw" and args.again and not args.only:
            asked.error("--again needs --only")
        if (args.command == "draw" or args.command == "characters" and args.what == "batch") and args.pod and args.url:
            asked.error("--pod or --url, not both")
        if args.command == "characters" and args.what == "batch":
            if args.top < 1:
                asked.error("--top is 1 or more")
            if not args.known_until:
                from . import dates
                asked.error(f"say with --known-until YYYY-MM-DD until when the model knows the characters.\n{dates.reminder()}")
        if args.command == "characters" and args.what == "draw":
            if bool(args.names) == (args.top is not None):
                asked.error("names, or --top")
            if args.top is not None and (args.seed or args.remove):
                asked.error("--seed and --remove go with names")
            if args.seed and args.remove:
                asked.error("--seed or --remove")
            if args.top is not None and args.top < 1:
                asked.error("--top is 1 or more")
        if args.command == "show" and bool(args.names) == bool(args.where):
            asked.error("a name, or --where")
        if args.command == "show" or args.command == "sentences" and args.what in ("remove", "fail", "retry"):
            from .show import filters
            if args.command == "show" and filters(args) and not args.where:
                asked.error("the filters need --where")
            if args.command == "sentences" and bool(args.names) == bool(filters(args)):
                asked.error("names, or filters: --group, --rule, --like, --min-posts")
        return args.run(args)
    except BrokenPipeError:   # whoever reads it, such as `head`, has enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0
    except (Wrong, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
    except (KeyboardInterrupt, EOFError):
        print("stopped: `tagbook status` says where things are", file=sys.stderr)
    return 1
