"""What a machine rented by pods.py runs: a ComfyUI with the model, behind a token, that
does not outlive its use.

It ends its own pod when nobody asked it anything for IDLE minutes, when it could not be made
ready, and when its time is over. Nothing has to stay awake for that: not the agent that rented it,
nor the computer it did it from.

Only the standard library here, and what pods.py sends with it.
"""
from __future__ import annotations

import hmac
import http.server
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from importlib import metadata
from pathlib import Path

PORT, COMFY = 8000, "http://127.0.0.1:8188"
#: Minutes: with no request, and for the log of a failure to be read.
IDLE, FAILED = 20, 5
#: What drawing needs, and no more: ComfyUI also has ways to change the machine.
OPEN = ("/system_stats", "/object_info/", "/prompt", "/queue", "/history/", "/view?", "/upload/image")

log: deque[str] = deque(maxlen=30)
state = {"is": "starting", "asked": time.monotonic()}


def say(text: str) -> None:
    log.append(f"{time.strftime('%H:%M:%S')} {text}")
    print(text, flush=True)


def run(*command: str) -> None:
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f"{' '.join(command[:4])}: {(done.stdout + done.stderr)[-1500:]}")


class Door(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def answer(self, code: int, body: bytes) -> None:
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) or None
        if not hmac.compare_digest(self.headers.get("X-Token") or "", os.environ["TOKEN"]):
            return self.answer(403, b"no")
        state["asked"] = time.monotonic()
        if self.path == "/state":
            return self.answer(200, json.dumps({"is": state["is"], "log": list(log)}).encode())
        if state["is"] != "ready" or not self.path.startswith(OPEN):
            return self.answer(404, b"not ready, or not something drawing needs")
        try:
            request = urllib.request.Request(COMFY + self.path, body, {
                "Content-Type": self.headers.get("Content-Type") or "application/json"})
            with urllib.request.urlopen(request, timeout=90) as found:
                return self.answer(found.status, found.read())
        except urllib.error.HTTPError as exc:
            return self.answer(exc.code, exc.read())
        except OSError as exc:
            return self.answer(502, str(exc).encode())

    do_POST = do_GET


def cores(limit: Path = Path("/sys/fs/cgroup/cpu.max")) -> int:
    """How many cores this pod can use. The machine shows all of its own, which other pods use too, and a program that
    starts a thread for each is held back so much that it takes minutes for seconds of work."""
    try:
        quota, period = limit.read_text().split()
        return max(1, int(quota) // int(period))
    except (OSError, ValueError):   # no limit is written there
        return min(os.cpu_count() or 1, 16)


def prepare(comfyui: Path) -> subprocess.Popen:
    """ComfyUI, running with its model."""
    repo = Path(__file__).resolve().parents[1]
    run("git", "clone", "-q", "--depth", "1", "--branch", os.environ["COMFYUI"],
        "https://github.com/Comfy-Org/ComfyUI.git", str(comfyui))
    say("ComfyUI is here; installing what it uses, and the model")
    models = subprocess.Popen([sys.executable, "-u", "-m", f"{__package__}.model", str(comfyui),
                               str(repo / "pictures.toml"), "characters"], cwd=repo, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    # The image has the torch of its card: pip must not put another over it.
    kept = comfyui / "kept.txt"
    kept.write_text("".join(f"{each.name}=={each.version}\n" for each in metadata.distributions()
                            if each.name in ("torch", "torchvision", "torchaudio")))
    run(sys.executable, "-m", "pip", "install", "-q", "--break-system-packages",
        "-r", str(comfyui / "requirements.txt"), "-c", str(kept))
    said, _ = models.communicate()
    if models.returncode:
        raise RuntimeError(said[-1500:])
    say("starting ComfyUI")
    out = (comfyui / "log.txt").open("w")
    started = subprocess.Popen([sys.executable, "main.py", "--listen", "127.0.0.1", "--port", COMFY.rsplit(":", 1)[1],
                                # Several kinds of work take turns here: the models stay loaded from one to the next.
                                "--disable-auto-launch", "--cache-lru", "60"], cwd=comfyui, stdout=out, stderr=subprocess.STDOUT,
                               env=os.environ | dict.fromkeys(("OMP_NUM_THREADS", "MKL_NUM_THREADS"), str(cores())))
    for _ in range(180):
        try:
            urllib.request.urlopen(f"{COMFY}/system_stats", timeout=5).close()
            return started
        except OSError:
            if started.poll() is not None:
                break
            time.sleep(1)
    raise RuntimeError((comfyui / "log.txt").read_text()[-1500:])


def end(why: str) -> None:
    """Deletes this pod, and keeps at it: until then it costs money."""
    say(f"ending: {why}")
    pod = os.environ["RUNPOD_POD_ID"]
    while True:
        for command in (["pod", "delete", pod], ["remove", "pod", pod]):   # the newer runpodctl, and the older
            try:
                subprocess.run(["runpodctl", *command], check=False, timeout=60)
            except (OSError, subprocess.SubprocessError) as exc:
                say(f"runpodctl: {exc}")
        try:   # with the key Runpod gives a pod for itself
            urllib.request.urlopen(urllib.request.Request("https://api.runpod.io/graphql", json.dumps({
                "query": "mutation($id:String!){podTerminate(input:{podId:$id})}", "variables": {"id": pod}}).encode(), {
                "Content-Type": "application/json", "User-Agent": "mcp-danbooru",
                "Authorization": f"Bearer {os.environ.get('RUNPOD_API_KEY', '')}"}), timeout=60).close()
        except OSError as exc:
            say(f"Runpod: {exc}")
        time.sleep(30)


def main() -> None:
    over = float(os.environ["END"])   # a moment, and not a while: the machine can start again
    threading.Thread(target=http.server.ThreadingHTTPServer(("0.0.0.0", PORT), Door).serve_forever, daemon=True).start()

    def watch() -> None:
        while time.time() < over and time.monotonic() - state["asked"] < IDLE * 60:
            time.sleep(5)
        end("its time is over" if time.time() >= over else f"nobody asked for {IDLE} minutes")

    threading.Thread(target=watch, daemon=True).start()
    try:
        comfyui = prepare(Path("/work/ComfyUI"))
        state["is"] = "ready"
        say("ready")
        comfyui.wait()
        raise RuntimeError("ComfyUI stopped")
    except Exception as exc:
        say(f"failed: {exc}")
        state["is"] = "failed"
        time.sleep(FAILED * 60)
        end("it has no ComfyUI")   # and never returns: when this program ends, Runpod starts it again


if __name__ == "__main__":
    main()
