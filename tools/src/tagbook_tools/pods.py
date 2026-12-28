"""Rents graphics cards on Runpod to draw the pictures of the Tagbook and of the characters. It costs money.

Each card is a pod of its own, with ComfyUI and the model of tagbook/pictures.toml. `start` returns
at once, and `status` says when they are ready, some minutes later; then `tagbook draw --pod` and
`tagbook characters batch --pod` use them. A pod deletes itself after --hours, or before when nobody uses it (pod_server.py). `stop`
deletes them now. Pods with another name are never touched.

The key of the account goes in RUNPOD_API_KEY, and CIVITAI_TOKEN is used when it is there. Neither
goes to the pod.

What a pod gets (`bundle`) is unpacked in /work/repo: pictures.toml, and the folder tagbook_tools with
the modules of SENT. They have to work there alone, with nothing but Python.
"""
from __future__ import annotations

import base64
import datetime as dt
import io
import json
import os
import secrets
import ssl
import sys
import tarfile
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

from . import model
from .errors import Wrong
from .paths import BUILD, SETTINGS

#: The address and the token of the pods, for `draw --pod`. Not in git.
KEPT = BUILD / "pod.json"
#: The modules a pod runs.
SENT = ("__init__", "errors", "model", "pod_server")
NAME = "mcp-danbooru-pictures"
API = "https://api.runpod.io/graphql"
DISK = 40
#: Minutes Runpod gives the pod after its hours, to end itself.
GRACE = 10


class Refusal(Wrong):
    """Runpod answered that it did not do it."""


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
        raise Refusal(f"Runpod: {found['errors'][0]['message']}")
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


def price(args) -> dict[str, float]:
    """Dollars an hour for a card, now, in each cloud that has it, in the order to rent from."""
    card, hours = pod_settings()["card"], {}
    for cloud in ("COMMUNITY", "SECURE") if args.community else ("SECURE",):
        found = ask("query($id:String,$secure:Boolean){gpuTypes(input:{id:$id}){lowestPrice(input:{gpuCount:1,secureCloud:$secure})"
                    "{uninterruptablePrice stockStatus}}}", id=card, secure=cloud == "SECURE")["gpuTypes"]
        each = found[0]["lowestPrice"] if found else None
        if each and each["uninterruptablePrice"]:
            hour = hours[cloud] = each["uninterruptablePrice"]
            print(f"{args.cards} x {card}, {cloud.lower()} cloud: ${hour:.2f} an hour each, at most ${most(hour, args):.2f} "
                  f"for {args.hours:g} h. In stock: {each['stockStatus']}")
    if not hours:
        raise Wrong(f"Runpod has no {card} now")
    print(f"Balance: ${account()['clientBalance']:.2f}")
    return hours


def most(hour: float, args) -> float:
    """What it costs if nothing ends the pods but Runpod itself."""
    return hour * args.cards * (args.hours + GRACE / 60)


def trust() -> None:
    """The certificates of certifi for the files of the model."""
    import certifi

    model.TRUST = ssl.create_default_context(cafile=certifi.where())


def bundle() -> str:
    """The files the pod runs. An address of Civitai is changed for the one it leads to, which works
    for some hours and has no key in it."""
    trust()
    text = SETTINGS.read_text(encoding="utf-8")
    for file in tomllib.loads(text)["model"]["files"].values():
        if "civitai.com" in file["url"]:
            with model.opened(file["url"]) as answer:
                text = text.replace(file["url"], answer.url)
    held = io.BytesIO()
    with tarfile.open(fileobj=held, mode="w:gz") as tar:
        for name, data in {SETTINGS.name: text.encode(),
                           **{f"{__package__}/{name}.py": Path(__file__).with_name(f"{name}.py").read_bytes()
                              for name in SENT}}.items():
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            tar.addfile(entry, io.BytesIO(data))
    return base64.b64encode(held.getvalue()).decode()


def start(args) -> int:
    if there := ours(account()):
        raise Wrong(f"{len(there)} pods named {NAME} are already there: use them, or `stop` first")
    hours = price(args)
    if most(max(hours.values()), args) > args.up_to_dollars:   # all of them can come from the dearest
        raise Wrong(f"that is more than ${args.up_to_dollars:.2f}: nothing was rented")
    settings, token = pod_settings(), secrets.token_hex(24)
    pods: list[str] = []
    keep(token, pods)   # before there is anything to lose
    end = dt.datetime.now(dt.UTC) + dt.timedelta(hours=args.hours)
    given = {
        "name": NAME, "gpuTypeId": settings["card"], "gpuCount": 1, "imageName": settings["image"],
        "containerDiskInGb": DISK, "volumeInGb": 0, "ports": "8000/http", "startSsh": False,
        "allowedCudaVersions": settings["cuda"],
        "dockerArgs": "bash -c 'mkdir -p /work/repo && cd /work/repo && echo $CODE | base64 -d | tar xz && "
                      f"exec python3 -u -m {__package__}.pod_server'",
        "env": [{"key": key, "value": value} for key, value in {
            "CODE": bundle(), "TOKEN": token, "END": str(end.timestamp()), "COMFYUI": settings["comfyui"]}.items()],
        # The pod ends itself before; this is for when it cannot.
        "terminateAfter": (end + dt.timedelta(minutes=GRACE)).strftime("%Y-%m-%dT%H:%M:%SZ")}
    clouds = list(hours)
    while clouds and len(pods) < args.cards:
        hour = hours[clouds[0]]
        try:
            made = ask("mutation($input:PodFindAndDeployOnDemandInput){podFindAndDeployOnDemand(input:$input)"
                       "{id costPerHr}}", input=given | {"cloudType": clouds[0]})["podFindAndDeployOnDemand"]
        except Refusal as exc:   # so Runpod says that it has no more, too
            print(f"the {clouds[0].lower()} cloud rented no more: {exc}", file=sys.stderr)
            clouds.pop(0)
            continue
        except (Wrong, OSError, ValueError) as exc:   # and it can have been rented all the same
            print(f"Runpod did not confirm one: {exc}", file=sys.stderr)
            break
        if not made:
            print(f"the {clouds[0].lower()} cloud has no more now", file=sys.stderr)
            clouds.pop(0)
            continue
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
        raise Wrong("no pods were rented from this folder: `tagbook pods start`")
    kept = json.loads(KEPT.read_text(encoding="utf-8"))
    ready = [url for url in kept["urls"] if state(url, kept["token"])["is"] == "ready"]
    if not ready:
        raise Wrong("no pod is ready: `tagbook pods status`")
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
    if not there:
        KEPT.unlink(missing_ok=True)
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


def run(args) -> int:
    """`tagbook pods price|start|status|stop`"""
    try:
        if args.what == "price":
            price(args)
            return 0
        return {"start": start, "status": status, "stop": stop}[args.what](args)
    except (Wrong, OSError, ValueError) as exc:
        there = ("\nRun `tagbook pods status` to see whether any pod is there: each costs money until `tagbook pods stop`"
                 if args.what in ("start", "stop") else "")
        raise Wrong(f"{exc}{there}") from exc
