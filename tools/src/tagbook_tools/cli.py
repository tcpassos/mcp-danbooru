"""The command `tagbook`. Everything it takes is said here; the modules do the work."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .errors import Wrong

DESCRIPTION = """Keeps the tags of the repository and the Tagbook up to date.

Start with `tagbook status`: it changes nothing, and ends with the next step."""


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
            "check": sentences.check,
            "prompt": sentences.show_prompt}[args.what or "missing"](args)


def show(args) -> int:
    from . import show
    return show.run(args)


def draw(args) -> int:
    from . import pictures
    return pictures.draw(args)


def publish(args) -> int:
    from . import publish
    return publish.run(args)


def pods(args) -> int:
    from . import pods
    return pods.run(args)


def model(args) -> int:
    from . import model
    from .paths import SETTINGS
    try:
        return model.run(args.comfyui, SETTINGS, args.dry_run)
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
    one.add_argument("--where", choices=["in-page", "no-picture", "to-draw", "cannot-draw", "left-out"],
                     help="list all of these instead; no-picture and to-draw in the format of `sentences add`")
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
        if name == "start":
            some.add_argument("--up-to-dollars", type=float, required=True, help="what the owner agreed to spend")
    what.add_parser("status", help="which are there, and which are ready")
    what.add_parser("stop", help="delete them")

    one = command(model, "put the model of the pictures in a ComfyUI", "only say what is missing, and its size")
    one.add_argument("comfyui", type=Path, help="the folder of ComfyUI, which has `models` in it")
    return whole


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", line_buffering=True)   # the console of Windows has another one
    try:
        asked = parser()
        args = asked.parse_args(argv)
        if args.command == "draw" and args.again and not args.only:
            asked.error("--again needs --only")
        if args.command == "draw" and args.pod and args.url:
            asked.error("--pod or --url, not both")
        if args.command == "show" and bool(args.names) == bool(args.where):
            asked.error("a name, or --where")
        if args.command == "show" or args.command == "sentences" and args.what == "remove":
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
