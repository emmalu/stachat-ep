"""Facts about a collection's data, read from STAC rather than guessed.

Everything here is either stated by the catalog (``proj:shape``,
``raster:bands``, ``file:size``, the search's ``numberMatched``) or computed
from those statements, and labelled as computed. Nothing is inferred from a
description, so the model can answer "how much data is there?" from the tool
result instead of from what similar datasets usually look like.
"""

import math
from typing import Any, NotRequired, TypedDict

#: Bytes per value of the ``raster:bands`` data types.
_DTYPE_BYTES = {
    "int8": 1,
    "uint8": 1,
    "int16": 2,
    "uint16": 2,
    "int32": 4,
    "uint32": 4,
    "float16": 2,
    "float32": 4,
    "int64": 8,
    "uint64": 8,
    "float64": 8,
    "cint16": 4,
    "cint32": 8,
    "cfloat32": 8,
    "cfloat64": 16,
}


class AssetFacts(TypedDict):
    """One data asset of an item, as its STAC metadata states it."""

    key: str
    media_type: str
    shape: NotRequired[list[int]]
    resolution: NotRequired[float]
    crs: NotRequired[str]
    bands: NotRequired[int]
    data_type: NotRequired[str]
    unit: NotRequired[str]
    nodata: NotRequired[str]
    file_size: NotRequired[int]
    uncompressed_bytes: NotRequired[int]


def _is_data(asset: dict[str, Any]) -> bool:
    roles = asset.get("roles") or []
    if "data" in roles:
        return True
    if {"overview", "thumbnail", "metadata", "visual"} & set(roles):
        return False
    return "tiff" in str(asset.get("type", "")) or "netcdf" in str(
        asset.get("type", "")
    )


def _crs(asset: dict[str, Any], props: dict[str, Any]) -> str | None:
    for source in (asset, props):
        if code := source.get("proj:code"):
            return str(code)
        if epsg := source.get("proj:epsg"):
            return f"EPSG:{epsg}"
    return None


def asset_facts(item: dict[str, Any]) -> list[AssetFacts]:
    """The data assets of one item, with what their metadata states."""
    props = item.get("properties") or {}
    facts: list[AssetFacts] = []
    for key, asset in (item.get("assets") or {}).items():
        if not _is_data(asset):
            continue
        fact = AssetFacts(key=key, media_type=str(asset.get("type") or ""))
        shape = asset.get("proj:shape") or props.get("proj:shape")
        if isinstance(shape, list) and shape:
            fact["shape"] = [int(v) for v in shape]
        transform = asset.get("proj:transform") or props.get("proj:transform")
        if isinstance(transform, list) and transform:
            fact["resolution"] = abs(float(transform[0]))
        if crs := _crs(asset, props):
            fact["crs"] = crs
        bands = asset.get("raster:bands") or []
        if bands:
            fact["bands"] = len(bands)
            first = bands[0]
            for field, stac_key in (
                ("data_type", "data_type"),
                ("unit", "unit"),
                ("nodata", "nodata"),
            ):
                if first.get(stac_key) is not None:
                    fact[field] = str(first[stac_key])  # type: ignore[literal-required]
        if isinstance(asset.get("file:size"), int):
            fact["file_size"] = asset["file:size"]
        width = _DTYPE_BYTES.get(fact.get("data_type", ""))
        if "shape" in fact and width:
            fact["uncompressed_bytes"] = (
                math.prod(fact["shape"]) * width * fact.get("bands", 1)
            )
        facts.append(fact)
    return facts


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    raise AssertionError("unreachable")


def size_summary(facts: list[AssetFacts], item_count: int | None) -> str:
    """How much data, saying which numbers are stated and which computed."""
    if not facts:
        return "Size: no data assets found on the sampled item."
    if all("file_size" in f for f in facts):
        per_item = sum(f["file_size"] for f in facts)
        basis = "file:size (stated by the catalog)"
    elif all("uncompressed_bytes" in f for f in facts):
        per_item = sum(f["uncompressed_bytes"] for f in facts)
        basis = (
            "uncompressed, computed from proj:shape × data type; the catalog "
            "states no file:size, so the files on disk may be much smaller"
        )
    else:
        return "Size: unknown; the catalog states neither file:size nor enough of proj:shape and raster:bands to compute it."
    line = f"Size per item: {human_bytes(per_item)} ({basis})."
    if item_count is not None:
        line += (
            f" × {item_count} items ≈ {human_bytes(per_item * item_count)},"
            " assuming every item has the sampled item's assets."
        )
    return line
