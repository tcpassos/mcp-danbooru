"""`tagbook status`: what is out of date, and the next step. It changes nothing, and asks the parts
themselves: what is out of date is for them to say."""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from dataclasses import dataclass

from . import characters, page, pictures, pods, publish, sentences, tags
from .errors import Wrong
from .index import INFO_JSON

#: A tag used less than this can wait for its sentence.
MIN_POSTS = 1000


@dataclass
class Line:
    name: str
    text: str
    step: str = ""   # what to run about it, when there is something to do


def some(names: list[str]) -> str:
    return f"({', '.join(names[:3])}{', ...' if len(names) > 3 else ''})"


def of_tags() -> Line:
    day = dt.date.fromisoformat(json.loads(INFO_JSON.read_text(encoding="utf-8"))["snapshot"]["date"])
    days = (dt.date.today() - day).days
    ago = "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"
    if left := tags.cut_short():
        return Line("Tags", f"of two days, mixed: {left}", "do what the first line says")
    return Line("Tags", f"of {day.isoformat()}, {ago}")


def of_page() -> Line:
    why = page.stale()
    if why is None:
        return Line("Page", "not built on this computer")
    if why:
        return Line("Page", f"out of date: {' and '.join(why)} changed", "tagbook build")
    return Line("Page", "up to date")


def of_characters() -> Line:
    old = characters.stale()
    if old is None:
        return Line("Characters", "their page is not built on this computer")
    have = f"{len(characters.drawn())} with a picture"
    if old:
        return Line("Characters", f"their page is out of date; {have}", "tagbook characters data")
    return Line("Characters", f"their page is up to date; {have}")


def of_sentences() -> Line:
    lacking, all_lacking = sentences.missing(MIN_POSTS), sentences.missing(0)
    rest = f"; {count} with fewer have none" if (count := len(all_lacking) - len(lacking)) else ""
    if not lacking:
        return Line("Sentences", f"all the tags with {MIN_POSTS} posts or more have one{rest}")
    return Line("Sentences", f"{len(lacking)} tags with {MIN_POSTS} posts or more have none {some(lacking)}{rest}",
                "tagbook sentences")


def of_pictures() -> Line:
    now, later = pictures.waiting()
    gone = pictures.unasked(sentences.settings()["drawn"], pictures.manifest())
    text = f"{len(now)} to draw {some([job.tag for job in now])}" if now else "none to draw"
    if gone:   # no longer among the tags, or with a sentence: `draw` does it, without ComfyUI
        text += f"; {len(gone)} to take off the list {some([tag for _, tag in gone])}"
    if later:
        text += f"; {len(later)} of a person or a model that changed"
    return Line("Pictures", text, "tagbook draw" if now or gone else "")


def of_published(built: bool) -> Line:
    """`built`: whether the page here is up to date. If not, there is nothing to compare."""
    import httpx
    from huggingface_hub import HfApi
    from huggingface_hub.errors import HfHubHTTPError

    try:
        found = publish.compare(api := HfApi())
        there = [f"pictures: {found}"] if found else []
        there += [f"{place.name}: {count} files" for place in publish.places() if built or place.kind == "space"
                  if (count := place.changed(api))]
    except FileNotFoundError:
        raise
    except Wrong as exc:
        return Line("Published", str(exc), "merge the branch that sent those pictures into this one")
    except (HfHubHTTPError, httpx.HTTPError, OSError) as exc:
        return Line("Published", f"not known: Hugging Face did not answer: {str(exc).splitlines()[0][:120]}")
    if there:
        return Line("Published", f"not as here: {', '.join(there)}", "tagbook publish")
    return Line("Published", "the same as here" if built else "the same pictures")


def of_pods() -> Line:
    return Line("Pods", "rented from here, and may still cost money: `tagbook pods status`")


def run() -> int:
    def ask(name: str, line: Callable[[], Line]) -> Line:
        try:
            return line()
        except (Wrong, FileNotFoundError) as exc:
            return Line(name, str(exc))

    lines = {name: ask(name, line) for name, line in {
        "Tags": of_tags, "Page": of_page, "Sentences": of_sentences, "Pictures": of_pictures,
        "Characters": of_characters}.items()}
    lines["Published"] = ask("Published", lambda: of_published(lines["Page"].text == "up to date"))
    if pods.KEPT.is_file():
        lines["Pods"] = of_pods()
    for line in lines.values():
        print(f"{line.name:<11} {line.text}")

    # The nearest to done first. A page that is behind says nothing yet of what is to be sent.
    step = next((lines[name].step for name in ("Tags", "Page", "Characters", "Published", "Pictures", "Sentences") if lines[name].step), "")
    if not step:
        step = "tagbook tags, when the tags are old" if page.stale() is not None else "tagbook build"
    print(f"\nNext step: {step}")
    return 0
