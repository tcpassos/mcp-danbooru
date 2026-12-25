"""Where things are in the repository. The tools change its files, so they only work from a clone."""
from __future__ import annotations

from pathlib import Path

from .errors import Wrong

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
VOCAB = DATA / "vocabulary" / "danbooru"
KEPT = ROOT / "tagbook"               # what the Tagbook is made from, in git
SETTINGS = KEPT / "pictures.toml"
BUILD = ROOT / "build"                # what can be made again, out of git

if not SETTINGS.is_file():
    raise Wrong(f"there is no mcp-danbooru repository in {ROOT}: run `uv run tagbook` from a clone of it")
