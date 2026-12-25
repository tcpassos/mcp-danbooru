"""Sending the pictures to their dataset: scripts/tagbook_publish.py, with a Hugging Face of our own."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

hub = pytest.importorskip("huggingface_hub")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from huggingface_hub.errors import LocalTokenNotFoundError  # noqa: E402

import tagbook_pictures as pictures  # noqa: E402
import tagbook_publish as publish  # noqa: E402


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
        return publish.main([*args, "--folder", str(tmp_path / "pictures")])

    def names() -> set[str]:
        return {name.rsplit("-", 1)[0] for name in dataset.files if name.endswith(".avif")}

    draw(tmp_path, {"hat": b"1", "sword": b"2"})
    assert run("plan") == 0 and "new: 2 (hat, sword)" in capsys.readouterr().out and not dataset.commits
    assert run("send") == 0 and names() == {"anyone/h/hat", "anyone/small/h/hat", "anyone/s/sword", "anyone/small/s/sword"}
    assert run("send") == 0 and len(dataset.commits) == 1 and "nothing to send" in capsys.readouterr().out

    draw(tmp_path, {"hat": b"3", "scarf": b"4"})
    (tmp_path / "pictures" / pictures.path("anyone", "", pictures.file_name("sword"))).unlink()
    assert run("send") == 0 and names() == {"anyone/h/hat", "anyone/small/h/hat", "anyone/s/scarf", "anyone/small/s/scarf"}
    assert dataset.commits[1] == "Update the pictures: 1 new, 1 drawn again, 1 gone"
    assert dataset.files[f"anyone/h/{pictures.file_name('hat')}.avif"] == b"3" and "README.md" in dataset.files
    assert json.loads(dataset.files["pictures.json"]) == pictures.manifest()


def test_a_renamed_tag_is_sent_without_its_picture(dataset, tmp_path):
    draw(tmp_path, {"hat": b"1"})
    assert publish.main(["send", "--folder", str(tmp_path / "pictures")]) == 0
    before = set(dataset.files)
    pictures.write_manifest({"anyone": {"cap": pictures.manifest()["anyone"]["hat"]}})
    assert publish.main(["send", "--folder", str(tmp_path / "elsewhere")]) == 0
    assert set(dataset.files) == before and list(json.loads(dataset.files["pictures.json"])["anyone"]) == ["cap"]


def test_nothing_is_sent_when_a_picture_is_not_here_or_they_are_too_many(dataset, tmp_path, capsys):
    folder = tmp_path / "pictures"
    draw(tmp_path, {"hat": b"1", "sword": b"2"})
    assert publish.main(["send", "--folder", str(folder), "--up-to", "1"]) == 1
    assert "2 pictures change, more than 1" in capsys.readouterr().err
    (folder / pictures.path("anyone", "", pictures.file_name("hat"))).write_bytes(b"older")
    (folder / pictures.path("anyone", "small", pictures.file_name("sword"))).unlink()
    assert publish.main(["send", "--folder", str(folder)]) == 1
    assert "2 of them are not in" in capsys.readouterr().err and not dataset.commits


def test_what_another_branch_sent_is_not_undone(dataset, tmp_path, capsys):
    folder = ["--folder", str(tmp_path / "pictures")]
    draw(tmp_path, {"hat": b"1"})
    assert publish.main(["send", *folder]) == 0
    before = publish.LAST.read_bytes()
    draw(tmp_path, {"hat": b"1", "sword": b"2"})   # there
    assert publish.main(["send", *folder]) == 0
    publish.LAST.write_bytes(before)
    draw(tmp_path, {"hat": b"1"})   # and here, where nobody knows of the sword
    for what in ("plan", "send"):
        assert publish.main([what, *folder]) == 1 and "another branch" in capsys.readouterr().err
    assert len(dataset.commits) == 2
    assert publish.main(["send", *folder, "--undo-others"]) == 0 and len(dataset.commits) == 3


def test_a_send_that_fails_says_why_and_leaves_no_mark(dataset, tmp_path, capsys):
    draw(tmp_path, {"hat": b"1"})
    dataset.account = False
    assert publish.main(["send", "--folder", str(tmp_path / "pictures")]) == 1
    assert "no Hugging Face account" in capsys.readouterr().err
    dataset.account, dataset.fails = True, RuntimeError("an upload was cut")
    assert publish.main(["send", "--folder", str(tmp_path / "pictures")]) == 1
    assert "did not take them: an upload was cut" in capsys.readouterr().err and not publish.LAST.exists()


def test_the_page_goes_with_the_data_of_the_same_tags(dataset, tmp_path, monkeypatch, capsys):
    sent = []

    def upload_folder(**what):
        sent.append((what["repo_type"], what["repo_id"], what.get("path_in_repo"), Path(what["folder_path"]).name))
        return SimpleNamespace(commit_url="the commit")

    monkeypatch.setattr(dataset, "upload_folder", upload_folder, raising=False)
    monkeypatch.setattr(dataset, "create_repo", lambda repo, **how: sent.append(("create", repo)), raising=False)
    monkeypatch.setattr(publish, "TAGS", tmp_path / "tags.json")
    publish.TAGS.write_text(json.dumps({"hat": {}, "sword": {}}), encoding="utf-8")
    data = tmp_path / "data"
    data.mkdir()
    run = ["page", "--data", str(data)]
    draw(tmp_path, {"hat": b"1"})
    assert publish.main(run) == 1 and "build_tagbook.py" in capsys.readouterr().err
    (data / "index.json").write_text(json.dumps({"names": ["hat"]}), encoding="utf-8")
    assert publish.main(run) == 1 and not sent
    (data / "index.json").write_text(json.dumps({"names": ["sword", "hat"]}), encoding="utf-8")   # in the page's order
    assert publish.main(run) == 1 and "run `plan`" in capsys.readouterr().err and not sent
    assert publish.main(["send", "--folder", str(tmp_path / "pictures")]) == 0
    assert publish.main(run) == 0
    where = publish.settings()
    assert sent == [("create", where["space"]), ("dataset", where["dataset"], "tagbook", "data"),
                    ("space", where["space"], None, "page")]

    def refused(**what):
        if what["repo_type"] == "space":
            raise RuntimeError("no")
        return SimpleNamespace(commit_url="the commit")
    monkeypatch.setattr(dataset, "upload_folder", refused)
    assert publish.main(run) == 1 and "the data was sent and the page was not: no" in capsys.readouterr().err


def test_the_page_reads_the_dataset_of_the_settings():
    page = (publish.PAGE / "index.html").read_text(encoding="utf-8")
    assert f"https://huggingface.co/datasets/{publish.settings()['dataset']}/resolve/main/" in page
