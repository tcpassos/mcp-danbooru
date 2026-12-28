"""The model's files and the rented machines: model.py, pods.py and pod_server.py."""
from __future__ import annotations

import ast
import base64
import hashlib
import io
import json
import os
import struct
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

import pytest

from tagbook_tools import model, pod_server
from tagbook_tools import pods as pod
from tagbook_tools.cli import main
from tagbook_tools.errors import Wrong

# --------------------------------------------------------------------------- the files

def lora(names: list[str]) -> bytes:
    head = json.dumps({"__metadata__": {"a": "b"}, **{name: {"data_offsets": [0, 4]} for name in names}}).encode()
    return struct.pack("<Q", len(head)) + head + b"data"


def names_of(data: bytes) -> list[str]:
    size, = struct.unpack("<Q", data[:8])
    assert size % 8 == 0 and data[8 + size:] == b"data"
    return [name for name in json.loads(data[8:8 + size]) if name != "__metadata__"]


@pytest.fixture
def served(tmp_path):
    """A folder over HTTP."""
    class Files(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            data = (tmp_path / self.path[1:]).read_bytes()
            start = int((self.headers.get("Range") or "bytes=0-")[6:-1])
            self.send_response(206 if start else 200)
            self.send_header("Content-Length", str(len(data) - start))
            self.end_headers()
            self.wfile.write(data[start:] if start or not self.path.endswith("cut") else data[:5])

    server = HTTPServer(("127.0.0.1", 0), Files)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield tmp_path, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_a_file_is_downloaded_checked_and_renumbered_once(served, capsys):
    folder, url = served
    data = lora(["diffusion_model.blocks.0.a", "lora_unet_blocks_2_b", "final_layer.a"])
    (folder / "x").write_bytes(data)
    file = {"name": "x.safetensors", "folder": "loras", "url": f"{url}/x", "sha256": hashlib.sha256(data).hexdigest(),
            "gigabytes": 0, "renumbered": "x-40.safetensors", "blocks": [0, 1, 3]}
    models = folder / "models"
    model.install(file, models, dry_run=True)
    assert not models.exists()
    model.install(file, models, dry_run=False)
    assert names_of((models / "x-40.safetensors").read_bytes()) == [
        "diffusion_model.blocks.0.a", "lora_unet_blocks_3_b", "final_layer.a"]
    (folder / "x").unlink()   # it is not asked for again, wherever the person keeps it
    (models / "mine").mkdir()
    (models / "x-40.safetensors").rename(models / "mine" / "x-40.safetensors")
    model.install(file, models, dry_run=False)
    assert "there: x-40.safetensors" in capsys.readouterr().out


def test_the_node_comes_whole_or_not_at_all(served):
    folder, url = served
    (folder / "a.py").write_bytes(b"a")
    node = {"name": "node", "url": f"{url}/", "files": {"a.py": hashlib.sha256(b"a").hexdigest(), "b.py": "0" * 64}}
    (folder / "b.py").write_bytes(b"b")
    with pytest.raises(Wrong, match="another sha256"):
        model.install_node(node, folder / "nodes", dry_run=False)
    assert not (folder / "nodes" / "node").exists()
    node["files"]["b.py"] = hashlib.sha256(b"b").hexdigest()
    model.install_node(node, folder / "nodes", dry_run=False)
    assert [each.name for each in (folder / "nodes").iterdir()] == ["node"]
    assert sorted(each.name for each in (folder / "nodes" / "node").iterdir()) == ["a.py", "b.py"]


def test_another_file_under_that_address_is_not_kept(served):
    folder, url = served
    (folder / "x").write_bytes(b"other")
    with pytest.raises(Wrong, match="another sha256"):
        model.fetch(f"{url}/x", "0" * 64, folder / "models" / "x")
    assert list((folder / "models").iterdir()) == []


def test_a_lost_connection_goes_on_from_there(served, monkeypatch, capsys):
    folder, url = served
    monkeypatch.setattr(model.time, "sleep", lambda seconds: None)
    (folder / "cut").write_bytes(b"0123456789")
    model.fetch(f"{url}/cut", hashlib.sha256(b"0123456789").hexdigest(), folder / "whole")
    assert (folder / "whole").read_bytes() == b"0123456789" and "trying again" in capsys.readouterr().out


# --------------------------------------------------------------------------- renting

class Runpod:
    """An account that answers as Runpod does."""
    def __init__(self):
        self.pods = [{"id": "theirs", "name": "something else", "costPerHr": 1}]
        self.price, self.given, self.stock = .8, .8, 9
        self.community, self.clouds = 0, []   # how many it has there, at half the price
        self.lost = self.stuck = 0   # creates with no answer, deletes that fail

    def ask(self, query, **variables):
        if "podFindAndDeployOnDemand" in query:
            self.clouds.append(variables["input"]["cloudType"])
            if self.clouds[-1] == "COMMUNITY":
                if not self.community:
                    raise pod.Refusal("there are no instances available")
                self.community -= 1
                self.pods.append({"id": f"p{len(self.pods)}", "name": variables["input"]["name"], "costPerHr": .4})
                return {"podFindAndDeployOnDemand": self.pods[-1]}
            if not self.stock:
                return {"podFindAndDeployOnDemand": None}
            self.stock -= 1
            self.input = variables["input"]
            made = {"id": f"p{len(self.pods)}", "name": self.input["name"], "costPerHr": self.given}
            self.pods.append(made)
            if self.lost:
                self.lost -= 1
                raise TimeoutError("timed out")
            return {"podFindAndDeployOnDemand": made}
        if "podTerminate" in query:
            if self.stuck:
                self.stuck -= 1
                raise pod.Wrong("pod not found")
            self.pods = [each for each in self.pods if each["id"] != variables["id"]]
            return {"podTerminate": None}
        if "gpuTypes" in query:
            return {"gpuTypes": [{"lowestPrice": {"uninterruptablePrice": self.price if variables["secure"] else .4, "stockStatus": "High"}}]}
        return {"myself": {"clientBalance": 20, "currentSpendPerHr": 0, "pods": self.pods}}


@pytest.fixture
def runpod(monkeypatch, tmp_path):
    account = Runpod()
    monkeypatch.setattr(pod, "ask", account.ask)
    monkeypatch.setattr(pod, "KEPT", tmp_path / "build" / "pod.json")
    monkeypatch.setattr(pod, "bundle", lambda: "code")
    monkeypatch.setattr(pod.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("RUNPOD_API_KEY", "secret-key")
    return account


def start(*more: str) -> int:
    return main(["pods", "start", "--cards", "2", "--hours", "1", "--up-to-dollars", "2", *more])


def test_start_rents_within_what_was_agreed_and_stop_leaves_the_others(runpod, capsys):
    assert start() == 0
    assert len(runpod.pods) == 3 and "secret-key" not in json.dumps(runpod.input)
    kept = json.loads(pod.KEPT.read_text(encoding="utf-8"))
    assert kept["urls"] == ["https://p1-8000.proxy.runpod.net", "https://p2-8000.proxy.runpod.net"]
    assert start() == 1 and len(runpod.pods) == 3   # never twice
    assert main(["pods", "stop"]) == 0 and [each["id"] for each in runpod.pods] == ["theirs"]
    assert not pod.KEPT.exists()
    said = capsys.readouterr()
    assert kept["token"] not in said.out + said.err


def test_runpod_deletes_the_pod_shortly_after_its_time(runpod):
    assert start() == 0
    end = float(next(each["value"] for each in runpod.input["env"] if each["key"] == "END"))
    last = pod.dt.datetime.strptime(runpod.input["terminateAfter"] + "+0000", "%Y-%m-%dT%H:%M:%SZ%z").timestamp()
    assert 9 * 60 < last - end <= 10 * 60 and abs(end - pod.time.time() - 3600) < 60


def test_a_pod_rented_with_no_answer_is_not_lost(runpod, capsys):
    runpod.lost = 1
    assert start() == 0 and "1 of 2 rented" in capsys.readouterr().out
    assert len(json.loads(pod.KEPT.read_text(encoding="utf-8"))["urls"]) == 1


def test_stop_tries_all_of_them_and_again(runpod, capsys):
    assert start() == 0
    runpod.stuck = 1
    assert main(["pods", "stop"]) == 0 and [each["id"] for each in runpod.pods] == ["theirs"]
    assert start() == 0
    runpod.stuck = 99
    assert main(["pods", "stop"]) == 1 and "STILL COSTING MONEY" in capsys.readouterr().err
    assert pod.KEPT.exists()


def test_nothing_is_rented_above_what_was_agreed(runpod, capsys):
    runpod.price = .9   # 1.80 for the hour, and 2.10 until Runpod itself would end them
    assert start() == 1 and len(runpod.pods) == 1
    assert "more than $2.00" in capsys.readouterr().err


def test_one_that_costs_more_than_it_said_is_deleted(runpod):
    runpod.given = 2
    assert start() == 1 and [each["id"] for each in runpod.pods] == ["theirs"]


def test_the_cheap_ones_come_first_and_the_others_complete_them(runpod, capsys):
    runpod.community = 1
    assert start("--community") == 0 and runpod.clouds == ["COMMUNITY", "COMMUNITY", "SECURE"]
    assert "2 of 2 rented" in capsys.readouterr().out
    assert main(["pods", "stop"]) == 0
    runpod.price = .9   # though the cheap ones would do, all can come from the others
    assert start("--community") == 1 and len(runpod.pods) == 1


def test_fewer_than_asked_are_used(runpod, capsys):
    runpod.stock = 1
    assert start() == 0 and "1 of 2 rented" in capsys.readouterr().out


def test_the_pod_gets_the_files_and_no_address_of_civitai(monkeypatch):
    class Answer(io.BytesIO):
        url = "https://files.example/signed"

    monkeypatch.setattr(model, "opened", lambda url: Answer())
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode(pod.bundle()))) as tar:
        assert set(tar.getnames()) == {"pictures.toml", *(f"tagbook_tools/{name}.py" for name in pod.SENT)}
        text = tar.extractfile("pictures.toml").read().decode()
    assert "civitai.com/api" not in text and text.count(Answer.url) == 2


def test_what_the_pod_runs_needs_nothing_but_python(tmp_path):
    """It gets these files alone, in a machine without the rest of the package."""
    for name in pod.SENT:
        source = Path(pod.__file__).with_name(f"{name}.py")
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                assert node.module in pod.SENT, f"{name}.py imports {node.module}"
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [node.module] if isinstance(node, ast.ImportFrom) else [each.name for each in node.names]
                assert {each.split(".")[0] for each in names} <= sys.stdlib_module_names, f"{name}.py imports {names}"
        (tmp_path / "tagbook_tools").mkdir(exist_ok=True)
        (tmp_path / "tagbook_tools" / source.name).write_bytes(source.read_bytes())
    # And alone it runs: -I would not see the folder, so only the packages of this one are hidden.
    done = subprocess.run([sys.executable, "-S", "-m", "tagbook_tools.model", str(tmp_path), str(pod.SETTINGS)],
                          cwd=tmp_path, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": ""}, check=False)
    assert "has no folder `models`" in done.stderr


# --------------------------------------------------------------------------- on the pod

@pytest.fixture
def door(monkeypatch):
    """The pod's door, with a ComfyUI behind it that says what it was asked."""
    class Behind(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(400 if body == b"bad" else 200)
            self.end_headers()
            self.wfile.write(self.path.encode() + b" " + body)

        do_GET = do_POST

    servers = [HTTPServer(("127.0.0.1", 0), Behind), ThreadingHTTPServer(("127.0.0.1", 0), pod_server.Door)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(pod_server, "COMFY", f"http://127.0.0.1:{servers[0].server_port}")
    monkeypatch.setattr(pod_server, "state", {"is": "ready", "asked": 0})
    monkeypatch.setenv("TOKEN", "t")

    def ask(path: str, body: bytes | None = None, token: str = "t") -> tuple[int, bytes]:
        url = f"http://127.0.0.1:{servers[1].server_port}{path}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, body, {"X-Token": token})) as found:
                return found.status, found.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    yield ask
    for server in servers:
        server.shutdown()
        server.server_close()


def test_the_door_opens_with_the_token_and_only_to_what_drawing_needs(door):
    assert door("/prompt", b"x") == (200, b"/prompt x") and door("/prompt", b"bad") == (400, b"/prompt bad")
    assert door("/view?filename=a") == (200, b"/view?filename=a ")
    assert door("/prompt", b"x", token="")[0] == 403 and door("/state", token="other")[0] == 403
    assert door("/upload/image", b"x")[0] == 200 and door("/")[0] == 404 and door("/free", b"x")[0] == 404
    pod_server.state["is"] = "starting"
    assert door("/prompt", b"x")[0] == 404 and json.loads(door("/state")[1])["is"] == "starting"


def test_only_who_has_the_token_keeps_the_pod_awake(door):
    door("/state", token="other")
    assert pod_server.state["asked"] == 0
    door("/state")
    assert pod_server.state["asked"] > 0


def test_the_pod_uses_the_cores_it_has_and_not_the_ones_it_sees(tmp_path):
    (tmp_path / "max").write_text("1275000 100000\n")
    assert pod_server.cores(tmp_path / "max") == 12
    (tmp_path / "max").write_text("max 100000\n")
    assert 1 <= pod_server.cores(tmp_path / "max") <= 16 and 1 <= pod_server.cores(tmp_path / "none") <= 16


class Ended(BaseException):
    pass


def test_ending_tries_every_way_until_the_pod_is_gone(monkeypatch):
    tried = []

    def command(line, **more):
        tried.append(line[0])
        raise FileNotFoundError("runpodctl")

    def asked(request, timeout):
        tried.append(request.full_url)
        raise TimeoutError

    def slept(seconds):
        if len(tried) > 5:
            raise Ended

    monkeypatch.setenv("RUNPOD_POD_ID", "p")
    monkeypatch.setattr(pod_server.subprocess, "run", command)
    monkeypatch.setattr(pod_server.urllib.request, "urlopen", asked)
    monkeypatch.setattr(pod_server.time, "sleep", slept)
    with pytest.raises(Ended):
        pod_server.end("a test")
    assert tried == ["runpodctl", "runpodctl", "https://api.runpod.io/graphql"] * 2


@pytest.mark.parametrize("left, stops, why", [(3600, False, "no ComfyUI"), (3600, True, "no ComfyUI"),
                                              (0, False, "time is over")])
def test_a_pod_that_fails_or_is_over_ends_itself(monkeypatch, left, stops, why):
    ended = threading.Event()
    said = []

    def end(text):
        said.append(text)
        ended.set()
        raise Ended

    def prepare(folder):
        if not left:
            ended.wait(10)
        if stops:   # ComfyUI comes up, and dies
            return type("Program", (), {"wait": lambda self: 1})()
        raise RuntimeError("no disk")

    monkeypatch.setenv("END", str(pod_server.time.time() + left))
    monkeypatch.setattr(pod_server, "PORT", 0)
    monkeypatch.setattr(pod_server, "FAILED", 0)
    monkeypatch.setattr(pod_server, "state", {"is": "starting", "asked": pod_server.time.monotonic()})
    monkeypatch.setattr(pod_server, "end", end)
    monkeypatch.setattr(pod_server, "prepare", prepare)
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    with pytest.raises(Ended):
        pod_server.main()
    assert why in said[0]
