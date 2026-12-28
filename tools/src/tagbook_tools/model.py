"""Puts the files of tagbook/pictures.toml's model in a ComfyUI, the ones it does not have.

Each file is checked against its sha256. A file with the name of one of them that is anywhere in the
folder of its kind is taken as it is. For what Civitai asks a login for, put an API key in
CIVITAI_TOKEN.

Only the standard library here: a rented machine runs it too (pods.py), as
`python -m tagbook_tools.model <ComfyUI folder> <settings> characters`. The last word also brings what the
pictures of the characters need.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import ssl
import struct
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .errors import Wrong

TRIES = 5
#: The certificates to trust, or None for the ones of the system. Windows can keep an old one of a good site, which
#: Python then takes for the right one: on this computer `trust` puts the ones of certifi here.
TRUST: ssl.SSLContext | None = None


class _SameHost(urllib.request.HTTPRedirectHandler):
    """The key goes to the site it is of, and not to where the site keeps its files."""
    def redirect_request(self, request, fp, code, msg, headers, url):
        new = super().redirect_request(request, fp, code, msg, headers, url)
        if new and urllib.parse.urlsplit(url).hostname != urllib.parse.urlsplit(request.full_url).hostname:
            new.remove_header("Authorization")
        return new


def opened(url: str, start: int = 0):
    """The answer of an address, from a byte on."""
    request = urllib.request.Request(url, headers={"User-Agent": "mcp-danbooru"})
    if start:
        request.add_header("Range", f"bytes={start}-")
    key = os.environ.get("CIVITAI_TOKEN")
    if key and urllib.parse.urlsplit(url).hostname == "civitai.com":
        request.add_header("Authorization", f"Bearer {key}")
    try:
        return urllib.request.build_opener(_SameHost, urllib.request.HTTPSHandler(context=TRUST)).open(request, timeout=60)
    except urllib.error.HTTPError as exc:
        if exc.code >= 500:
            raise
        hint = ": put an API key in CIVITAI_TOKEN" if exc.code in (401, 403) and "civitai" in url else ""
        raise Wrong(f"{urllib.parse.urlsplit(url).hostname} answered {exc.code}{hint}") from None


def fetch(url: str, sha256: str, to: Path) -> None:
    """All of the file, and the right one, or nothing. It goes on from where a connection was lost."""
    to.parent.mkdir(parents=True, exist_ok=True)
    part, seen, got = to.with_name(to.name + ".part"), hashlib.sha256(), 0
    try:
        with part.open("wb") as file:
            for left in reversed(range(TRIES)):
                try:
                    with opened(url, got) as answer:
                        if got and answer.status != 206:   # it sends all of it again
                            file.seek(0)
                            file.truncate()
                            seen, got = hashlib.sha256(), 0
                        size = got + int(answer.headers.get("Content-Length") or 0)
                        while data := answer.read(1 << 20):
                            file.write(data)
                            seen.update(data)
                            got += len(data)
                    if got >= size:
                        break
                    raise OSError(f"it stopped at {got} of {size} bytes")
                except (OSError, http.client.HTTPException) as exc:
                    if not left:
                        raise Wrong(f"{to.name} did not come: {exc}") from exc
                    print(f"{to.name}: {exc}; trying again", flush=True)
                    time.sleep(3)
        if seen.hexdigest() != sha256:
            raise Wrong(f"{to.name} came with another sha256: {seen.hexdigest()}")
        os.replace(part, to)
    finally:
        part.unlink(missing_ok=True)


def renumber(source: Path, to: Path, blocks: list[int]) -> None:
    """A copy of a LoRA where block i is called blocks[i]. The weights stay as they are: only the
    names at the start of the file change."""
    data = source.read_bytes()
    size, = struct.unpack("<Q", data[:8])
    names = {re.sub(r"^((?:lora_unet_|diffusion_model\.|transformer\.)?blocks[._])(\d+)(?=[._])",
                    lambda found: found[1] + str(blocks[int(found[2])]), name): value
             for name, value in json.loads(data[8:8 + size]).items()}
    head = json.dumps(names, separators=(",", ":")).encode()
    head += b" " * (-len(head) % 8)
    part = to.with_name(to.name + ".part")
    part.write_bytes(struct.pack("<Q", len(head)) + head + data[8 + size:])
    os.replace(part, to)


def used_name(file: dict) -> str:
    """The file ComfyUI loads."""
    return file.get("renumbered", file["name"])


def run(comfyui: Path, settings: Path, dry_run: bool = False, characters: bool = False) -> int:
    models = comfyui / "models"
    if not models.is_dir():
        raise Wrong(f"{comfyui} has no folder `models`")
    asked = tomllib.loads(settings.read_text(encoding="utf-8"))
    for part in ("model", "characters") if characters else ("model",):
        for file in asked[part]["files"].values():
            install(file, models / file["folder"], dry_run)
    if characters:
        install_node(asked["characters"]["node"], comfyui / "custom_nodes", dry_run)
    return 0


def install_node(node: dict, folder: Path, dry_run: bool) -> None:
    """The node, whole or not at all. One of that name that is there stays as it is."""
    to = folder / node["name"]
    if to.exists():
        print("there:", node["name"])
    elif dry_run:
        print("missing: the node", node["name"])
    else:
        part = folder / f"{node['name']}.part.disabled"   # ComfyUI does not load a folder called so
        shutil.rmtree(part, ignore_errors=True)
        for name, sha256 in node["files"].items():
            fetch(node["url"] + name, sha256, part / name)
        os.replace(part, to)
        print("ready: the node", node["name"], flush=True)


def install(file: dict, folder: Path, dry_run: bool) -> None:
    def there(name: str) -> Path | None:
        return next(iter(sorted(folder.rglob(name))), None)

    if there(used_name(file)):
        print("there:", used_name(file))
        return
    original = there(file["name"])
    if dry_run:
        print("missing:", used_name(file),
              "(made from the one that is there)" if original else f"({file['gigabytes']} GB to download)")
        return
    if original is None:
        print("downloading", file["name"], f"({file['gigabytes']} GB)", flush=True)
        original = folder / file["name"]
        fetch(file["url"], file["sha256"], original)
    if "renumbered" in file:
        renumber(original, folder / file["renumbered"], file["blocks"])
    print("ready:", used_name(file), flush=True)


if __name__ == "__main__":
    try:
        sys.exit(run(*map(Path, sys.argv[1:3]), characters="characters" in sys.argv[3:]))
    except (Wrong, OSError) as exc:
        sys.exit(f"error: {exc}")
