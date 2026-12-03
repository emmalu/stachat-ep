"""The catalogs this toolset reads, loaded once from ``catalogs.yaml``.

Malformed config fails at import, which is server startup, naming the entry
at fault — not at the first tool call.
"""

import re
from pathlib import Path
from typing import NotRequired, TypedDict
from urllib.parse import urlparse

import yaml


class Catalog(TypedDict):
    title: str
    stac: str
    raster: NotRequired[str]


_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def _check_url(where: str, value: object) -> str:
    if not isinstance(value, str) or urlparse(value).scheme != "https":
        raise RuntimeError(f"catalogs.yaml {where} must be an https:// URL")
    return value.rstrip("/")


def load(path: Path) -> dict[str, Catalog]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw:
        raise RuntimeError(f"{path} must map catalog ids to catalogs")
    catalogs: dict[str, Catalog] = {}
    for cid, entry in raw.items():
        if not isinstance(cid, str) or not _ID.match(cid):
            raise RuntimeError(f"catalogs.yaml: bad catalog id {cid!r}")
        if not isinstance(entry, dict) or not isinstance(entry.get("title"), str):
            raise RuntimeError(f"catalogs.yaml {cid}: needs a title")
        catalog = Catalog(
            title=entry["title"], stac=_check_url(f"{cid}.stac", entry.get("stac"))
        )
        if "raster" in entry:
            catalog["raster"] = _check_url(f"{cid}.raster", entry["raster"])
        catalogs[cid] = catalog
    return catalogs


def origin(url: str) -> str:
    parts = urlparse(url)
    return f"{parts.scheme}://{parts.netloc}"


CATALOGS = load(Path(__file__).with_name("catalogs.yaml"))
