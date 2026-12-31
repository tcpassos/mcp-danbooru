"""The command `tagbook`: reading Danbooru in parts, and what `status` says."""
from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from tagbook_tools import characters, index, page, pictures, pods, publish, sentences, status, tags
from tagbook_tools.cli import main
from tagbook_tools.errors import Wrong


@pytest.fixture
def reading(tmp_path, monkeypatch):
    """A repository whose parts only write their name. `reading.fails` is the one that does not end."""
    repo = SimpleNamespace(root=tmp_path, ran=[], fails=None)

    def git(*what: str) -> None:
        real(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *what], cwd=tmp_path, check=True,
             capture_output=True)

    def run(command, **how):
        if command[0] == "git":
            return real(command, **how)
        part, repo.command = command[-1], command
        repo.ran.append(part)
        if part == repo.fails:
            return SimpleNamespace(returncode=1)
        (tmp_path / "data" / f"{part}.json").write_text("new")
        return SimpleNamespace(returncode=0)

    real = subprocess.run
    for folder in ("data", "tagbook"):
        (tmp_path / folder).mkdir()
    (tmp_path / "tagbook" / "rules.toml").write_text("")
    (tmp_path / "data" / "info.json").write_text("{}")
    for part in tags.PARTS:
        (tmp_path / "data" / f"{part}.json").write_text("old")
    git("init", "-q")
    git("add", ".")
    git("commit", "-qm", "x")
    repo.git = git
    monkeypatch.setattr(tags, "ROOT", tmp_path)
    monkeypatch.setattr(tags, "BUILD", tmp_path / "build")
    monkeypatch.setattr(tags, "LEFT", tmp_path / "build" / "tags.json")
    monkeypatch.setattr(tags, "REPORT", tmp_path / "build" / "tags.md")
    monkeypatch.setattr(index, "INFO_JSON", tmp_path / "data" / "info.json")
    monkeypatch.setattr(tags.subprocess, "run", run)
    repo.date = lambda: json.loads((tmp_path / "data" / "info.json").read_text()).get("snapshot")
    return repo


def test_the_parts_run_in_order_and_the_date_comes_last(reading, capsys):
    assert main(["tags"]) == 0
    assert reading.ran == list(tags.PARTS) and reading.date()["date"] and not tags.LEFT.exists()
    assert main(["tags"]) == 1 and "commit or put back first" in capsys.readouterr().err   # what it wrote


def test_a_run_that_stops_can_go_on_or_go_back(reading, capsys):
    reading.fails = "meanings"
    assert main(["tags"]) == 1
    said = capsys.readouterr().err
    assert "--only meanings --only related --only cast --only wiki`, or go back with `git restore --source" in said
    assert reading.date() is None and main(["build"]) == 1 and "did not end" in capsys.readouterr().err
    assert main(["tags"]) == 1 and "did not end" in capsys.readouterr().err
    reading.git("add", ".")
    reading.git("commit", "-qm", "half")   # to go on in another computer: it is still of two days
    assert tags.cut_short()
    reading.fails = None
    assert main(["tags", "--only", "meanings"]) == 0 and reading.date() is None and tags.cut_short()
    assert main(["tags", "--only", "wiki", "--only", "cast", "--only", "related"]) == 0
    assert reading.date()["date"] and tags.cut_short() is None
    assert reading.ran[-4:] == ["meanings", "related", "cast", "wiki"]


def test_a_run_put_back_with_git_is_forgotten(reading):
    reading.fails = "groups"
    assert main(["tags"]) == 1 and tags.cut_short()
    reading.git("restore", "data")
    assert tags.cut_short() is None
    (reading.root / "tagbook" / "rules.toml").write_text("# mine")
    assert tags.cut_short() is None and main(["tags"]) == 1   # and mine is not in the way of being undone
    reading.git("restore", "tagbook")
    reading.fails = None
    assert main(["tags"]) == 0 and reading.date()


def test_a_part_that_fails_does_not_put_at_risk_what_was_there(reading, capsys):
    reading.fails = "index"
    assert main(["tags"]) == 1 and "nothing was changed" in capsys.readouterr().err and tags.cut_short() is None
    reading.fails = None
    assert main(["tags"]) == 0
    reading.fails = "taxonomy"
    assert main(["tags", "--only", "taxonomy"]) == 1   # with all of the run above uncommitted
    assert "nothing was changed" in capsys.readouterr().err and tags.cut_short() is None
    (reading.root / "data" / "groups.json").write_text("mine")
    assert main(["tags", "--only", "groups", "--only", "taxonomy"]) == 1
    said = capsys.readouterr().err
    assert "go on with `tagbook tags --only taxonomy`" in said and "restore" not in said


def test_a_new_index_asks_for_all_the_rest(reading, capsys):
    assert main(["tags", "--only", "index"]) == 0 and reading.date() is None
    assert "--only groups --only taxonomy" in capsys.readouterr().out


def test_only_new_meanings_goes_to_the_part_that_reads_them(reading, capsys):
    assert main(["tags", "--only", "wiki", "--new-meanings"]) == 0 and reading.command[-2:] == ["--new-meanings", "wiki"]
    assert main(["tags", "--only", "index", "--new-meanings"]) == 1 and "goes with the part wiki" in capsys.readouterr().err
    reading.git("restore", ".")
    reading.fails = "related"
    assert main(["tags", "--new-meanings"]) == 1 and "--only related --only cast --only wiki --new-meanings`" in capsys.readouterr().err


def test_one_part_does_not_change_the_date(reading):
    assert main(["tags", "--only", "groups"]) == 0 and reading.ran == ["groups"] and reading.date() is None


def test_a_dry_run_of_a_part_that_has_none_says_so(reading, capsys):
    assert main(["tags", "--only", "related", "--dry-run"]) == 1 and "only index, groups, taxonomy" in capsys.readouterr().err
    assert not reading.ran


def test_the_page_is_behind_what_it_was_made_from(tmp_path, monkeypatch):
    monkeypatch.setattr(page, "BUILT", tmp_path / "tagbook")
    monkeypatch.setattr(page, "MADE_FROM", tmp_path / "tagbook.json")
    assert page.stale() is None
    (tmp_path / "tagbook").mkdir()
    names = list(json.loads(page.TAGS.read_text(encoding="utf-8")))
    (tmp_path / "tagbook" / "index.json").write_text(json.dumps({"names": names[::-1]}))
    made = page.digests()
    page.MADE_FROM.write_text(json.dumps(made))
    assert page.stale() == []
    page.MADE_FROM.write_text(json.dumps(made | {"the rules": "others", "the code": "older"}))
    assert page.stale() == ["the rules", "the code"]


@pytest.fixture
def state(monkeypatch, tmp_path):
    """Where everything is up to date."""
    monkeypatch.setattr(tags, "cut_short", lambda: None)
    monkeypatch.setattr(page, "stale", lambda: [])
    monkeypatch.setattr(characters, "stale", lambda: False)
    monkeypatch.setattr(sentences, "missing", lambda posts: [])
    monkeypatch.setattr(pictures, "waiting", lambda: ([], []))
    monkeypatch.setattr(pictures, "unasked", lambda people, drawn: [])
    monkeypatch.setattr(publish, "compare", lambda api: None)
    monkeypatch.setattr(publish.Place, "changed", lambda place, api: 0)
    monkeypatch.setattr(pods, "KEPT", tmp_path / "pod.json")


def step(capsys) -> str:
    assert main(["status"]) == 0
    return capsys.readouterr().out.rsplit("Next step: ", 1)[1].strip()


def test_the_next_step_is_the_nearest_to_done(state, monkeypatch, capsys):
    assert step(capsys).startswith("tagbook tags")
    monkeypatch.setattr(sentences, "missing", lambda posts: ["hat"])
    assert step(capsys) == "tagbook sentences"
    monkeypatch.setattr(pictures, "unasked", lambda people, drawn: [("anyone", "hat")])
    assert step(capsys) == "tagbook draw"
    monkeypatch.setattr(publish.Place, "changed", lambda place, api: 2)
    assert step(capsys) == "tagbook publish"
    monkeypatch.setattr(characters, "stale", lambda: True)
    assert step(capsys) == "tagbook characters data"
    monkeypatch.setattr(page, "stale", lambda: ["the rules"])
    assert step(capsys) == "tagbook build"
    monkeypatch.setattr(tags, "cut_short", lambda: "go back")
    assert step(capsys) == "do what the first line says"


def test_sentences_alone_lists_the_missing_ones(capsys):
    assert main(["sentences"]) == 0 and "with 1000 posts or more have no line" in capsys.readouterr().out


def test_another_branch_is_merged_before_anything_else(state, monkeypatch, capsys):
    def other(api):
        raise Wrong("sent from another branch")
    monkeypatch.setattr(publish, "compare", other)
    assert step(capsys).startswith("merge the branch")


def test_ctrl_c_ends_in_one_line(state, monkeypatch, capsys):
    def stopped(*args):
        raise KeyboardInterrupt
    monkeypatch.setattr(status, "run", stopped)
    assert main(["status"]) == 1 and "stopped" in capsys.readouterr().err


def test_status_needs_no_network_and_names_the_pods(state, monkeypatch, capsys):
    def offline(api):
        raise OSError("no network")
    monkeypatch.setattr(publish, "compare", offline)
    pods.KEPT.write_text("{}")
    assert status.run() == 0
    said = capsys.readouterr().out
    assert "did not answer: no network" in said and "tagbook pods status" in said
