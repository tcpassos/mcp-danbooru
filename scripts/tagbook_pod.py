"""Rents graphics cards on Runpod to draw the Tagbook's pictures. It costs money.

    uv run python scripts/tagbook_pod.py price --cards 2 --hours 1
    uv run python scripts/tagbook_pod.py start --cards 2 --hours 1 --up-to-dollars 2
    uv run python scripts/tagbook_pod.py status
    uv run --extra pictures python scripts/tagbook_pictures.py draw --pod
    uv run python scripts/tagbook_pod.py stop

Each card is a pod of its own, with ComfyUI and the model of tagbook/pictures.toml. `start`
returns at once, and `status` says when they are ready, some minutes later. A pod deletes itself
after --hours, or before when nobody uses it (scripts/pod_server.py). `stop` deletes them now. Pods
with another name are never touched.

The key of the account goes in RUNPOD_API_KEY, and CIVITAI_TOKEN is used when it is there. Neither
goes to the pod.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import io
import json
import os
import secrets
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import comfyui_models
from comfyui_models import SETTINGS, Wrong

ROOT = Path(__file__).resolve().parents[1]
#: The address and the token of the pods, for `draw --pod`. Not in git.
KEPT = ROOT / "build" / "pod.json"
NAME = "mcp-danbooru-pictures"
API = "https://api.runpod.io/graphql"
DISK = 40
#: Minutes Runpod gives the pod after its hours, to end itself.
GRACE = 10


def ask(query: str, **variables) -> dict:
    headers = {"Content-Type": "application/json", "User-Agent": "mcp-danbooru"}
    if key := os.environ.get("RUNPOD_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    request = urllib.request.Request(API, json.dumps({"query": query, "variables": variables}).encode(), headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as answer:
            found = json.loads(answer.read())
    except urllib.error.HTTPError as exc:
        hint = ": put the key of the account in RUNPOD_API_KEY" if exc.code in (401, 403) else ""
        raise Wrong(f"Runpod answered {exc.code}{hint}") from None
    if found.get("errors"):
        raise Wrong(f"Runpod: {found['errors'][0]['message']}")
    return found["data"]


def account() -> dict:
    found = ask("{myself{clientBalance currentSpendPerHr pods{id name costPerHr}}}")["myself"]
    if found is None:
        raise Wrong("Runpod does not know who asks: put the key of the account in RUNPOD_API_KEY")
    return found


def ours(found: dict) -> list[dict]:
    return [pod for pod in found["pods"] if pod["name"] == NAME]


def pod_settings() -> dict:
    return tomllib.loads(SETTINGS.read_text(encoding="utf-8"))["pod"]


def price(args) -> float:
    """Dollars an hour for a card, now."""
    card = pod_settings()["card"]
    found = ask("query($id:String){gpuTypes(input:{id:$id}){lowestPrice(input:{gpuCount:1,secureCloud:true})"
                "{uninterruptablePrice stockStatus}}}", id=card)["gpuTypes"]
    each = found[0]["lowestPrice"] if found else None
    if not each or not each["uninterruptablePrice"]:
        raise Wrong(f"Runpod has no {card} now")
    hour, balance = each["uninterruptablePrice"], account()["clientBalance"]
    print(f"{args.cards} x {card}: ${hour:.2f} an hour each, at most ${most(hour, args):.2f} "
          f"for {args.hours:g} h. In stock: {each['stockStatus']}. Balance: ${balance:.2f}")
    return hour


def most(hour: float, args) -> float:
    """What it costs if nothing ends the pods but Runpod itself."""
    return hour * args.cards * (args.hours + GRACE / 60)


def bundle() -> str:
    """The files the pod runs. An address of Civitai is changed for the one it leads to, which works
    for some hours and has no key in it."""
    text = SETTINGS.read_text(encoding="utf-8")
    for file in tomllib.loads(text)["model"]["files"].values():
        if "civitai.com" in file["url"]:
            with comfyui_models.opened(file["url"]) as answer:
                text = text.replace(file["url"], answer.url)
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as tar:
        for name, data in {"tagbook/pictures.toml": text.encode(),
                           **{f"scripts/{name}": (ROOT / "scripts" / name).read_bytes()
                              for name in ("comfyui_models.py", "pod_server.py")}}.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return base64.b64encode(held.getvalue()).decode()


def start(args) -> int:
    if there := ours(account()):
        raise Wrong(f"{len(there)} pods named {NAME} are already there: use them, or `stop` first")
    hour = price(args)
    if most(hour, args) > args.up_to_dollars:
        raise Wrong(f"that is more than ${args.up_to_dollars:.2f}: nothing was rented")
    settings, token = pod_settings(), secrets.token_hex(24)
    pods: list[str] = []
    keep(token, pods)   # before there is anything to lose
    end = dt.datetime.now(dt.UTC) + dt.timedelta(hours=args.hours)
    given = {
        "name": NAME, "cloudType": "SECURE", "gpuTypeId": settings["card"], "gpuCount": 1, "imageName": settings["image"],
        "containerDiskInGb": DISK, "volumeInGb": 0, "ports": "8000/http", "startSsh": False,
        "allowedCudaVersions": settings["cuda"],
        "dockerArgs": "bash -c 'mkdir -p /work/repo && echo $CODE | base64 -d | tar xz -C /work/repo && "
                      "exec python3 -u /work/repo/scripts/pod_server.py'",
        "env": [{"key": key, "value": value} for key, value in {
            "CODE": bundle(), "TOKEN": token, "END": str(end.timestamp()), "COMFYUI": settings["comfyui"]}.items()],
        # The pod ends itself before; this is for when it cannot.
        "terminateAfter": (end + dt.timedelta(minutes=GRACE)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    for _ in range(args.cards):
        try:
            made = ask("mutation($input:PodFindAndDeployOnDemandInput){podFindAndDeployOnDemand(input:$input)"
                       "{id costPerHr}}", input=given)["podFindAndDeployOnDemand"]
        except (Wrong, OSError, ValueError) as exc:   # and it can have been rented all the same
            print(f"Runpod did not confirm one: {exc}", file=sys.stderr)
            break
        if not made:
            print("one was not rented: Runpod has no more now", file=sys.stderr)
            break
        pods.append(made["id"])
        keep(token, pods)
        if made["costPerHr"] > hour * 1.05:
            stop(args)
            raise Wrong(f"it came at ${made['costPerHr']:.2f} an hour, not ${hour:.2f}: all were deleted")
    pods = [pod["id"] for pod in ours(account())]   # there were none before: they are all of this run
    keep(token, pods)
    print(f"{len(pods)} of {args.cards} rented. `status` says when they are ready, in some minutes")
    return int(not pods)


def keep(token: str, pods: list[str]) -> None:
    KEPT.parent.mkdir(exist_ok=True)
    KEPT.write_text(json.dumps({"token": token, "urls": [f"https://{pod}-8000.proxy.runpod.net" for pod in pods]}),
                    encoding="utf-8")


def addresses() -> tuple[list[str], str]:
    """(where the ready ones are, their token)."""
    if not KEPT.is_file():
        raise Wrong("no pods were rented from this folder: tagbook_pod.py start")
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    ready = [url for url in kept["urls"] if state(url, kept["token"])["is"] == "ready"]
    if not ready:
        raise Wrong("no pod is ready: tagbook_pod.py status")
    return ready, kept["token"]


def state(url: str, token: str) -> dict:
    request = urllib.request.Request(f"{url}/state", headers={"X-Token": token, "User-Agent": "mcp-danbooru"})
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            return json.loads(answer.read())
    except (OSError, ValueError) as exc:   # the machine is still being given, or the network has no way to it
        return {"is": "not answering", "log": [str(exc)]}


def status(args) -> int:
    found = account()
    there = {pod["id"] for pod in ours(found)}
    kept = json.loads(KEPT.read_text(encoding="utf-8")) if KEPT.is_file() else {"token": "", "urls": []}
    for pod in sorted(there):
        url = f"https://{pod}-8000.proxy.runpod.net"
        now = state(url, kept["token"]) if url in kept["urls"] else {"is": "rented from another folder", "log": []}
        print(f"{pod}: {now['is']}")
        if now["is"] != "ready":
            print("\n".join(f"    {line}" for line in now["log"][-4:]))
    print(f"{len(there)} pods. The account spends ${found['currentSpendPerHr']:.2f} an hour and has "
          f"${found['clientBalance']:.2f}")
    return 0


def stop(args) -> int:
    for _ in range(3):
        for pod in ours(account()):
            try:
                ask("mutation($id:String!){podTerminate(input:{podId:$id})}", id=pod["id"])
            except (Wrong, OSError, ValueError) as exc:   # it can have ended by itself just now
                print(f"{pod['id']}: {exc}", file=sys.stderr)
        found = account()
        if not (left := ours(found)):
            break
        time.sleep(5)
    if left:
        print(f"STILL COSTING MONEY: {', '.join(pod['id'] for pod in left)}. Run it again, or delete them at "
              "https://console.runpod.io/pods", file=sys.stderr)
    print(f"{len(left)} pods left. The account spends ${found['currentSpendPerHr']:.2f} an hour and has "
          f"${found['clientBalance']:.2f}")
    if not left:
        KEPT.unlink(missing_ok=True)
    return int(bool(left))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    what = parser.add_subparsers(dest="what", required=True)
    for name, text in (("price", "what it would cost"), ("start", "rent them")):
        one = what.add_parser(name, help=text)
        one.add_argument("--cards", type=int, choices=range(1, 9), default=1)
        one.add_argument("--hours", type=float, default=1, help="after this long they delete themselves")
        if name == "start":
            one.add_argument("--up-to-dollars", type=float, required=True, help="what the owner agreed to spend")
    what.add_parser("status", help="which are there, and which are ready")
    what.add_parser("stop", help="delete them")
    args = parser.parse_args(argv)
    try:
        if args.what == "price":
            price(args)
            return 0
        return {"start": start, "status": status, "stop": stop}[args.what](args)
    except (Wrong, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        if args.what in ("start", "stop"):
            print("Run `status` to see whether any pod is there: each costs money until `stop`", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
