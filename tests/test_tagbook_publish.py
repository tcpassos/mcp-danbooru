"""Sending the pictures to their dataset: publish.py, with a Hugging Face of our own."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import huggingface_hub as hub
import pytest
from huggingface_hub.errors import LocalTokenNotFoundError

from tagbook_tools import page, pictures, publish
from tagbook_tools.cli import main


class Dataset:
    """The files of a dataset, by name."""

    def __init__(self, folder: Path) -> None:
        self.files, self.commits, self.folder = {"README.md": b"about"}, [], folder
        self.account, self.fails = True, None

    def whoami(self):
        if not self.account:
            raise LocalTokenNotFoundError("no token")

    def repo_info(self, repo, repo_type):
        return SimpleNamespace(sha=str(len(self.commits)))

    def file_exists(self, repo, name, repo_type, revision):
        return name in self.files

    def hf_hub_download(self, repo, name, repo_type, revision):
        (self.folder / "there.json").write_bytes(self.files[name])
        return str(self.folder / "there.json")

    def create_commit(self, repo, operations, commit_message, repo_type, parent_commit):
        assert parent_commit == str(len(self.commits))
        if self.fails:
            raise self.fails
        for each in operations:
            if isinstance(each, hub.CommitOperationAdd):
                self.files[each.path_in_repo] = (
                    each.path_or_fileobj if isinstance(each.path_or_fileobj, bytes)
                    else Path(each.path_or_fileobj).read_bytes())
            else:
                del self.files[each.path_in_repo]
        self.commits.append(commit_message)
        return SimpleNamespace(commit_url="the commit")


@pytest.fixture
def dataset(tmp_path, monkeypatch):
    made = Dataset(tmp_path)
    monkeypatch.setattr(hub, "HfApi", lambda: made)
    monkeypatch.setattr(pictures, "MANIFEST", tmp_path / "pictures.json")
    monkeypatch.setattr(publish, "LAST", tmp_path / "published.txt")
    return made


def draw(tmp_path: Path, what: dict[str, bytes]) -> None:
    """The list and the files, as `draw` leaves them."""
    found = {}
    for tag, data in what.items():
        found[tag] = {"file": pictures.file_name(tag), "picture": pictures.digest(data), "side": ""}
        for size in pictures.SIZES:
            pictures.write_whole(tmp_path / "pictures" / pictures.path("anyone", size, found[tag]["file"]), data)
    pictures.write_manifest({"anyone": found})


def test_only_what_changed_is_sent_and_what_left_is_taken_away(dataset, tmp_path, capsys):
    def run(*args) -> int:
        return main(["publish", "pictures", *args, "--folder", str(tmp_path / "pictures")])

    def names() -> set[str]:
        return {name.rsplit("-", 1)[0] for name in dataset.files if name.endswith(".avif")}

    draw(tmp_path, {"hat": b"1", "sword": b"2"})
    assert run("--dry-run") == 0 and "new: 2 (hat, sword)" in capsys.readouterr().out and not dataset.commits
    assert run("--yes") == 0 and names() == {"anyone/h/hat", "anyone/small/h/hat", "anyone/s/sword", "anyone/small/s/sword"}
    assert run("--yes") == 0 and len(dataset.commits) == 1 and "nothing to send" in capsys.readouterr().out

    draw(tmp_path, {"hat": b"3", "scarf": b"4"})
    (tmp_path / "pictures" / pictures.path("anyone", "", pictures.file_name("sword"))).unlink()
    assert run("--yes") == 0 and names() == {"anyone/h/hat", "anyone/small/h/hat", "anyone/s/scarf", "anyone/small/s/scarf"}
    assert dataset.commits[1] == "Update the pictures: 1 new, 1 drawn again, 1 gone"
    assert dataset.files[f"anyone/h/{pictures.file_name('hat')}.avif"] == b"3" and "README.md" in dataset.files
    assert json.loads(dataset.files["pictures.json"]) == pictures.manifest()


def test_a_renamed_tag_is_sent_without_its_picture(dataset, tmp_path):
    draw(tmp_path, {"hat": b"1"})
    assert main(["publish", "pictures", "--yes", "--folder", str(tmp_path / "pictures")]) == 0
    before = set(dataset.files)
    pictures.write_manifest({"anyone": {"cap": pictures.manifest()["anyone"]["hat"]}})
    assert main(["publish", "pictures", "--yes", "--folder", str(tmp_path / "elsewhere")]) == 0
    assert set(dataset.files) == before and list(json.loads(dataset.files["pictures.json"])["anyone"]) == ["cap"]


def test_nothing_is_sent_when_a_picture_is_not_here_or_they_are_too_many(dataset, tmp_path, capsys):
    folder = tmp_path / "pictures"
    draw(tmp_path, {"hat": b"1", "sword": b"2"})
    assert main(["publish", "pictures", "--yes", "--folder", str(folder), "--up-to", "1"]) == 1
    assert "2 pictures change, more than 1" in capsys.readouterr().err
    (folder / pictures.path("anyone", "", pictures.file_name("hat"))).write_bytes(b"older")
    (folder / pictures.path("anyone", "small", pictures.file_name("sword"))).unlink()
    assert main(["publish", "pictures", "--yes", "--folder", str(folder)]) == 1
    assert "2 of them are not in" in capsys.readouterr().err and not dataset.commits


def test_what_another_branch_sent_is_not_undone(dataset, tmp_path, capsys):
    folder = ["--folder", str(tmp_path / "pictures")]
    draw(tmp_path, {"hat": b"1"})
    assert main(["publish", "pictures", "--yes", *folder]) == 0
    before = publish.LAST.read_bytes()
    draw(tmp_path, {"hat": b"1", "sword": b"2"})   # there
    assert main(["publish", "pictures", "--yes", *folder]) == 0
    publish.LAST.write_bytes(before)
    draw(tmp_path, {"hat": b"1"})   # and here, where nobody knows of the sword
    for what in ("--dry-run", "--yes"):
        assert main(["publish", "pictures", what, *folder]) == 1 and "another branch" in capsys.readouterr().err
    assert len(dataset.commits) == 2
    assert main(["publish", "pictures", "--yes", *folder, "--undo-others"]) == 0 and len(dataset.commits) == 3


def test_a_send_that_fails_says_why_and_leaves_no_mark(dataset, tmp_path, capsys):
    draw(tmp_path, {"hat": b"1"})
    dataset.account = False
    assert main(["publish", "pictures", "--yes", "--folder", str(tmp_path / "pictures")]) == 1
    assert "no Hugging Face account" in capsys.readouterr().err
    dataset.account, dataset.fails = True, RuntimeError("an upload was cut")
    assert main(["publish", "pictures", "--yes", "--folder", str(tmp_path / "pictures")]) == 1
    assert "did not take them: an upload was cut" in capsys.readouterr().err and not publish.LAST.exists()


@pytest.fixture
def built(dataset, tmp_path, monkeypatch):
    """A page that is built, and places for it in the Hugging Face of ours."""
    dataset.sent, dataset.space, dataset.refuses = [], {}, ""

    def upload_folder(repo_id, repo_type, folder_path, path_in_repo, delete_patterns, commit_message, parent_commit):
        if repo_type == dataset.refuses:
            raise RuntimeError("no")
        assert delete_patterns == "*" and parent_commit == (str(len(dataset.commits)) if repo_type == "dataset" else None)
        there, below = (dataset.space, "") if repo_type == "space" else (dataset.files, f"{path_in_repo}/")
        for name in [name for name in there if name.startswith(below)]:
            del there[name]
        there |= {below + file.relative_to(folder_path).as_posix(): file.read_bytes()
                  for file in folder_path.rglob("*") if file.is_file()}
        dataset.sent.append((repo_type, repo_id, path_in_repo))
        return SimpleNamespace(commit_url="the commit")

    def list_repo_tree(repo, below, recursive, repo_type):
        there = dataset.space if repo_type == "space" else dataset.files
        for name, data in there.items():
            if name.startswith(f"{below}/" if below else ""):
                large = {"size": len(data), "oid": hashlib.sha256(data).hexdigest(), "pointerSize": 1}
                yield hub.RepoFile(path=name, size=len(data), oid=hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest(),
                                   lfs=large if name.endswith("index.json") else None)

    dataset.upload_folder, dataset.list_repo_tree = upload_folder, list_repo_tree
    dataset.create_repo = lambda repo, **how: None
    monkeypatch.setattr(page, "BUILT", tmp_path / "built")
    monkeypatch.setattr(page, "stale", lambda: [])
    (tmp_path / "built" / "t").mkdir(parents=True)
    (tmp_path / "built" / "index.json").write_text("{}")
    (tmp_path / "built" / "t" / "0.json").write_text("{}")
    draw(tmp_path, {"hat": b"1"})
    return dataset


def test_the_page_goes_after_its_pictures_and_only_when_it_changed(built, tmp_path, capsys):
    folder = ["--folder", str(tmp_path / "pictures")]
    assert main(["publish", "page", "--yes"]) == 1
    assert "`tagbook publish pictures` first" in capsys.readouterr().err and not built.sent
    assert main(["publish", "--yes", *folder]) == 0
    where = publish.settings()
    assert built.sent == [("dataset", where["dataset"], "tagbook"), ("space", where["space"], None)]
    assert len(built.commits) == 1 and "tagbook/t/0.json" in built.files and "index.html" in built.space
    built.space[".gitattributes"] = b"theirs"
    capsys.readouterr()
    assert main(["publish", "--yes", *folder]) == 0 and "nothing to send" in capsys.readouterr().out
    (tmp_path / "built" / "t" / "0.json").write_text("[]")
    (tmp_path / "built" / "t" / "1.json").write_text("{}")
    assert main(["publish", "page", "--yes"]) == 0 and "data: 2 files change" in capsys.readouterr().out
    assert len(built.sent) == 3 and built.sent[2][0] == "dataset"


def test_a_page_that_is_not_taken_says_what_was(built, tmp_path, capsys):
    built.refuses = "space"
    assert main(["publish", "--yes", "--folder", str(tmp_path / "pictures")]) == 1
    assert "the data was sent and the rest was not: no" in capsys.readouterr().err


@pytest.mark.parametrize("terminal, answer, more, sent", [
    (True, "y", [], True), (True, "", [], False), (True, "no", [], False), (False, "y", [], False),
    (True, "y", ["--dry-run"], False), (False, "y", ["--dry-run", "--yes"], False), (False, "", ["--yes"], True)])
def test_nothing_is_sent_without_a_yes(built, tmp_path, monkeypatch, capsys, terminal, answer, more, sent):
    monkeypatch.setattr(publish.sys, "stdin", SimpleNamespace(isatty=lambda: terminal))
    monkeypatch.setattr("builtins.input", lambda question: answer)
    assert main(["publish", *more, "--folder", str(tmp_path / "pictures")]) == 0
    said = capsys.readouterr().out
    assert "new: 1 (hat)" in said and "data: 2 files change" in said
    assert bool(built.commits) == bool(built.sent) == publish.LAST.exists() == sent


def test_a_page_that_is_behind_is_built_before_it_is_shown(built, tmp_path, monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(page, "stale", lambda: ["the rules"])
    monkeypatch.setattr(page, "run", lambda: ran.append("built"))
    folder = ["--folder", str(tmp_path / "pictures")]
    assert main(["publish", "--dry-run", *folder]) == 0
    said = capsys.readouterr().out
    assert "built again first, the rules changed" in said and re.search(r"^page: \d+ files change", said, re.M) and not ran
    assert main(["publish", "pictures", "--yes", *folder]) == 0 and not ran
    capsys.readouterr()
    assert main(["publish", "page", "--yes", *folder]) == 1   # nobody saw what it would send
    assert "Run `tagbook build`" in capsys.readouterr().err and not ran and not built.sent
    monkeypatch.setattr(publish.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda question: "y" if ran else "")
    assert main(["publish", "page", *folder]) == 0 and ran and built.sent


def test_the_page_reads_the_dataset_of_the_settings():
    page = (publish.PAGE / "index.html").read_text(encoding="utf-8")
    assert f"https://huggingface.co/datasets/{publish.settings()['dataset']}/resolve/main/" in page
