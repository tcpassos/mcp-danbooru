"""`tagbook show`: how a tag or a pair of tags stands, or all the ones that stand in one way.

It changes nothing, and keeps nothing: what it says comes from the files and from the parts that use
them. Which rule left a tag out is in no file, so that alone applies the rules again, in some seconds.
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from functools import cache

from . import pairs, pictures, sentences
from .errors import Wrong
from .sentences import FAILED, NONE, settings

#: What `--where` takes, and what it lists. Those of `no-picture`, `failed` and `to-draw` are lines as in
#: sentences.txt, for `add`.
WHERE = {"in-page": "in the page",
         "no-picture": "decided to have no picture, with `-`",
         "failed": "could not be drawn, with `?`, and the sentence kept",
         "to-draw": "have a sentence, and `draw` will draw them",
         "cannot-draw": "pairs that the page suggests and their lines do not let be drawn, and why",
         "left-out": "left out of the page, and by which rule"}
#: What narrows a list, by the names of the arguments. A pair is in when either of its tags is, and with
#: `min_posts`, both.
FILTERS = ("group", "rule", "like", "min_posts")


@cache
def lines() -> dict[str, dict[str, str]]:
    return {item["tag"]: item for item in sentences.read()}


@cache
def waiting() -> tuple[dict[str, pictures.Job], ...]:
    """By name, what `draw` takes and what waits for --look."""
    return tuple({job.tag: job for job in jobs} for jobs in pictures.waiting())


@cache
def gone() -> set[str]:
    return {tag for _, tag in pictures.unasked(settings()["drawn"], pictures.manifest())}


@cache
def by_rules() -> tuple[dict[str, str | None], dict[str, str]]:
    """The rule that decided each tag, and why each one that is not in the page is not."""
    from . import page
    arranged = page.arranged()[0]
    return page.decided(arranged), page.left_out(arranged)


def written(item: dict[str, str]) -> str:
    return " | ".join(item[key] for key in sentences.KEYS)


def picture(name: str) -> str:
    """How the picture is of something that has a line, of its own or from its tags."""
    now, later = waiting()
    if job := now.get(name):
        return f"to draw, {pictures.WHY[job.why]}: `tagbook draw`"
    if name in gone():
        return "drawn, but no line asks for it now: `tagbook draw` takes it off the list"
    if name in later:
        return f"drawn, but {pictures.WHY['look']}: `tagbook draw --look`"
    who = [person for person, tags in pictures.manifest().items() if name in tags]
    if who:
        return f"drawn, of {', '.join(who)}"
    return f"none: nobody who is drawn now can have it ({', '.join(settings()['drawn'])})"


def of_tag(tag: str) -> list[tuple[str, str]]:
    facts, item = sentences.tags().get(tag), lines().get(tag)
    if facts is None:
        found = [("page", outside(tag))]
        return found + [("sentence", written(item))] if item else found
    found = [("page", f"in {facts['group']}, {facts['posts']} posts")]
    if item is None:
        return [*found, ("sentence", "none yet: write one and `tagbook sentences add` it")]
    if item["sentence"] == NONE:
        return [*found, ("picture", "none, decided with `-`")]
    if item["sentence"].startswith(FAILED):
        return [*found, ("sentence", written(item)), ("picture", "none, could not draw, with `?`")]
    return [*found, ("sentence", written(item)), ("picture", picture(tag))]


def outside(tag: str) -> str:
    """Why a tag is not in the page."""
    from mcp_danbooru import vocab
    index = vocab.default()
    if tag not in index.tags:
        return "not a tag of Danbooru"
    if why := by_rules()[1].get(tag):
        return f"not in it: {why}"
    if (category := index.tags[tag][0]) != "general":
        return f"not in it: a {category} in no group of the wiki"
    return "not in it yet: the rules let it in, and `tagbook build` puts it there"


def of_pair(tags: list[str]) -> list[tuple[str, str]]:
    known, asked = sentences.tags(), settings()["pairs"]
    for tag in tags:
        if tag not in known:
            return [("page", f"{tag} is {outside(tag)}")]
    if tuple(tags) not in set(pairs.suggested()):
        others = [f"{tag} is in {known[tag]['group']}" for tag in tags if known[tag]["group"] not in asked["groups"]]
        why = (f"{' and '.join(others)}, and [pairs] in {sentences.SETTINGS.name} has only {', '.join(asked['groups'])}"
               if others else f"the page does not suggest it, or they share fewer than {asked['posts']} posts")
        return [("picture", f"not asked for: {why}")]
    name, of = pairs.name(tags), lines()
    own = of.get(name)
    if own and own["sentence"] == NONE:
        return [("picture", "none, decided with `-`")]
    if own and own["sentence"].startswith(FAILED):
        return [("sentence", f"{written(own)} (its own)"), ("picture", "none, could not draw, with `?`")]
    if why := cannot(tags):
        return [("picture", f"none: {why}")]
    if own:
        return [("sentence", f"{written(own)} (its own)"), ("picture", picture(name))]
    return [("sentence", f"{written(pairs.joined(*(of[tag] for tag in tags)))} (from both tags)"), ("picture", picture(name))]


def cannot(tags: list[str] | tuple[str, str]) -> str | None:
    """Why a pair is not drawn, or None: both tags need a line, also when the pair has its own."""
    of = lines()
    if lacking := [tag for tag in tags if tag not in of]:
        return f"{' and '.join(lacking)} has no sentence" if len(lacking) == 1 else "neither has a sentence"
    return None if pairs.name(tags) in of else pairs.apart(*(of[tag] for tag in tags))


def every(where: str) -> Iterator[tuple[str, str]]:
    """(name, what to print), of all that stand in one way."""
    known = sentences.tags()
    if where == "in-page":
        yield from ((tag, f"{tag}: {facts['group']}, {facts['posts']} posts") for tag, facts in known.items())
    elif where == "no-picture":
        yield from ((name, written(item)) for name, item in lines().items() if item["sentence"] == NONE
                    and all(tag in known for tag in name.split(", ")))
    elif where == "failed":
        yield from ((name, written(item)) for name, item in lines().items() if item["sentence"].startswith(FAILED)
                    and all(tag in known for tag in name.split(", ")))
    elif where == "to-draw":
        yield from ((name, written(job.line)) for name, job in waiting()[0].items())
    elif where == "cannot-draw":
        for tags in pairs.suggested():
            name = pairs.name(tags)
            own = lines().get(name, {}).get("sentence", "")
            if own != NONE and not own.startswith(FAILED) and (why := cannot(tags)):
                yield name, f"{name}: {why}"
    else:
        yield from ((name, f"{name}: {why}") for name, why in sorted(by_rules()[1].items()))


def current(name: str) -> str:
    """The name of a tag as in the Tagbook: a former one, or with _, is taken too."""
    name = " ".join(name.replace("_", " ").lower().split())
    if name in sentences.tags():
        return name
    from mcp_danbooru import vocab
    return vocab.default().current(name)


def named(name: str) -> str:
    """The name of a tag, or of a pair, as sentences.txt has it."""
    tags = [current(each) for each in name.split(",")]
    if not all(tags) or len(tags) > 2 or len(set(tags)) < len(tags):
        raise Wrong(f"one tag, or two different ones with a comma between them: {name!r}")
    return pairs.name(tags)


def filters(args) -> dict[str, str | int]:
    return {what: value for what in FILTERS if (value := getattr(args, what)) is not None}


def tests_of(where: str, group: str | None = None, rule: str | None = None, like: str | None = None,
             min_posts: int | None = None) -> list:
    """The filters of `--where`, as tests of a name."""
    known, tests = sentences.tags(), []
    if like is not None:
        if not like.strip():
            raise Wrong("--like needs a text")
        # As in the search of Danbooru, * is anything; with none, the text can be anywhere.
        pattern = re.compile(".*".join(map(re.escape, (like if "*" in like else f"*{like}*").lower().replace("_", " ").split("*"))))
        tests.append(lambda name: any(pattern.fullmatch(each) for each in (name, *name.split(", "))))
    if min_posts is not None:
        if min_posts < 1:
            raise Wrong("--min-posts needs 1 or more")
        from mcp_danbooru import vocab
        index = vocab.default().tags if where == "left-out" else {tag: ("", facts["posts"]) for tag, facts in known.items()}
        tests.append(lambda name: min(index[tag][1] for tag in name.split(", ")) >= min_posts)
    if group is not None:
        if where == "left-out":
            raise Wrong("a tag that was left out has no group in the page")
        group = one_of(group, "group", {facts["group"] for facts in known.values()})
        tests.append(lambda name: any(known[tag]["group"] == group for tag in name.split(", ")))
    if rule is not None:
        from . import page
        rule = one_of(rule, "rule", {each["name"] for each in page.rules()["rule"]})
        decided = by_rules()[0]
        tests.append(lambda name: any(decided.get(tag) == rule for tag in name.split(", ")))
    return tests


def only(names, group: str | None = None, rule: str | None = None, like: str | None = None,
         min_posts: int | None = None) -> set[str]:
    """The names that pass the filters. `where` is `in-page` so a group can be asked."""
    tests = tests_of("in-page", group, rule, like, min_posts)
    return {name for name in names if all(test(name) for test in tests)}


def chosen(where: str, group: str | None = None, rule: str | None = None, like: str | None = None,
           min_posts: int | None = None) -> dict[str, str]:
    """What to print of each one that stands in this way and passes the filters."""
    tests = tests_of(where, group, rule, like, min_posts)
    return {name: text for name, text in every(where) if all(test(name) for test in tests)}


def one_of(asked: str, what: str, names: set[str]) -> str:
    found = next((name for name in names if name.lower() == asked.lower()), None)
    if found is None:
        raise Wrong(f"no {what} {asked!r}: {', '.join(sorted(names))}")
    return found


def run(args) -> int:
    if args.where:
        found = chosen(args.where, **filters(args))
        print("\n".join([f"# {len(found)} {WHERE[args.where]}", *found.values()]))
        return 0
    for name in map(named, args.names):
        tags = name.split(", ")
        print(name)
        for what, text in of_pair(tags) if len(tags) == 2 else of_tag(name):
            print(f"  {what:<9} {text}")
    return 0
