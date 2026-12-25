"""Puts the files of tagbook/pictures.toml's model in a ComfyUI, the ones it does not have.

    python scripts/comfyui_models.py <ComfyUI folder> --dry-run
    python scripts/comfyui_models.py <ComfyUI folder>

Each file is checked against its sha256. A file with the name of one of them that is anywhere in the
folder of its kind is taken as it is. For what Civitai asks a login for, put an API key in
CIVITAI_TOKEN. It needs nothing but Python: a rented machine runs it too.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import struct
import sys
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

SETTINGS = Path(__file__).resolve().parents[1] / "tagbook" / "pictures.toml"

TRIES = 5


class Wrong(Exception):
    """Something the person has to solve."""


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
        return urllib.request.build_opener(_SameHost).open(request, timeout=60)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("comfyui", type=Path, help="the folder of ComfyUI, which has `models` in it")
    parser.add_argument("--dry-run", action="store_true", help="only say what is missing")
    args = parser.parse_args(argv)
    models = args.comfyui / "models"
    try:
        if not models.is_dir():
            raise Wrong(f"{args.comfyui} has no folder `models`")
        for file in tomllib.loads(SETTINGS.read_text(encoding="utf-8"))["model"]["files"].values():
            install(file, models / file["folder"], args.dry_run)
    except (Wrong, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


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
    sys.exit(main())
