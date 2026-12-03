"""STAC catalogs as tools: find collections, list their items, map one.

The catalogs come from ``catalogs.yaml``; items are drawn with the
collection's own ``renders`` recipe through the catalog's titiler-pgstac
raster API. Tools pass only short ids between each other, which the model can
write itself, so nothing here depends on session state (Claude Desktop and
ChatGPT run no ``mcp_state`` agent).
"""

import asyncio
import json
import time
from typing import Any, Literal, NotRequired, TypedDict
from urllib.parse import urlencode

import httpx
from langchain_core.tools import tool
from mcp_runtime.tool_result import ToolError, ToolResult

from stac.catalogs import CATALOGS, origin
from stac.coverage import Coverage, ItemRecord, coverage_text, item_record, summarise
from stac.describe import AssetFacts, asset_facts, size_summary

# The catalog ids as an enum in each tool's schema, so the model sees which
# catalogs exist without a call to find out.
CatalogId = Literal[*CATALOGS]  # type: ignore[valid-type]

TIMEOUT = httpx.Timeout(30.0)


class ItemSummary(TypedDict):
    id: str
    datetime: str


class ListItemsResult(ToolResult):
    """Items in one collection, newest first as the catalog orders them."""

    items: NotRequired[list[ItemSummary]]


class ShowItemResult(ToolResult):
    """One item positioned for the map view, with links GIS tools can use."""

    catalog: NotRequired[str]
    collection_id: NotRequired[str]
    collection_title: NotRequired[str]
    item_id: NotRequired[str]
    item_datetime: NotRequired[str]
    render_title: NotRequired[str]
    bbox: NotRequired[list[float]]
    tile_url: NotRequired[str]
    tilejson_url: NotRequired[str]
    item_url: NotRequired[str]


def _item_datetime(item: dict[str, Any]) -> str:
    """``datetime``, or the start of the item's range when that is null."""
    props = item.get("properties") or {}
    return str(props.get("datetime") or props.get("start_datetime") or "")


def render_params(render: dict[str, Any]) -> list[tuple[str, str]]:
    """A STAC ``renders`` entry as titiler query parameters."""
    params: list[tuple[str, str]] = [("assets", a) for a in render.get("assets", [])]
    params += [("bidx", str(b)) for b in render.get("bidx", [])]
    for key in ("nodata", "resampling", "colormap_name", "expression"):
        if render.get(key) is not None:
            params.append((key, str(render[key])))
    if render.get("colormap"):
        params.append(("colormap", json.dumps(render["colormap"])))
    params += [("rescale", ",".join(map(str, r))) for r in render.get("rescale", [])]
    return params


def _pick_render(collection: dict[str, Any]) -> dict[str, Any] | None:
    """The ``dashboard`` render, else the first one, else None."""
    renders = collection.get("renders") or {}
    return renders.get("dashboard") or next(iter(renders.values()), None)


def _not_found(what: str, catalog: str) -> ToolError:
    return ToolError(
        error="not_found",
        detail=f"No {what} in catalog {catalog!r}. "
        "Check the id with list_items, or the collection id with the catalog.",
    )


class CollectionCard(TypedDict):
    """One collection, trimmed to what the picker and the model need."""

    catalog: str
    catalog_title: str
    id: str
    title: str
    description: str
    start: str
    end: str
    mappable: bool


class SearchCollectionsResult(ToolResult):
    """Collections matching a query, best match first, across catalogs."""

    collections: NotRequired[list[CollectionCard]]


#: How long a catalog's collection list is reused before it is refetched.
_COLLECTIONS_TTL_S = 600.0
_collections_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


async def _all_collections(
    client: httpx.AsyncClient, catalog: str
) -> list[dict[str, Any]]:
    """Every collection in a catalog, following ``next`` links; cached."""
    cached = _collections_cache.get(catalog)
    if cached and time.monotonic() - cached[0] < _COLLECTIONS_TTL_S:
        return cached[1]
    url: str | None = f"{CATALOGS[catalog]['stac']}/collections?limit=200"
    collections: list[dict[str, Any]] = []
    while url:
        response = await client.get(url)
        response.raise_for_status()
        page = response.json()
        collections += page.get("collections", [])
        url = next(
            (
                link["href"]
                for link in page.get("links", [])
                if link.get("rel") == "next"
            ),
            None,
        )
    _collections_cache[catalog] = (time.monotonic(), collections)
    return collections


def _score(raw: dict[str, Any], terms: list[str]) -> int:
    """How many query terms appear in a collection's id, title, description
    or keywords."""
    haystack = " ".join(
        [
            str(raw.get("id", "")),
            str(raw.get("title") or ""),
            str(raw.get("description") or ""),
            " ".join(map(str, raw.get("keywords") or [])),
        ]
    ).lower()
    return sum(term in haystack for term in terms)


def _card(catalog: str, raw: dict[str, Any]) -> CollectionCard:
    interval = ((raw.get("extent") or {}).get("temporal") or {}).get("interval") or [
        [None, None]
    ]
    start, end = (interval[0] + [None, None])[:2]
    description = " ".join(str(raw.get("description") or "").split())
    return CollectionCard(
        catalog=catalog,
        catalog_title=CATALOGS[catalog]["title"],
        id=str(raw.get("id", "")),
        title=str(raw.get("title") or raw.get("id", "")),
        description=description[:280] + ("…" if len(description) > 280 else ""),
        start=str(start or ""),
        end=str(end or ""),
        mappable=bool(raw.get("renders")) and "raster" in CATALOGS[catalog],
    )


async def _search(
    query: str, catalog: str | None, limit: int
) -> SearchCollectionsResult | ToolError:
    """Collections matching free text, best first, across catalogs."""
    terms = [t for t in query.lower().split() if t]
    if not terms:
        return ToolError(error="empty_query", detail="Pass words to search for.")
    targets = [catalog] if catalog else list(CATALOGS)
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        fetched = await asyncio.gather(
            *(_all_collections(client, t) for t in targets), return_exceptions=True
        )

    scored: list[tuple[int, CollectionCard]] = []
    failed: list[str] = []
    for target, result in zip(targets, fetched):
        if isinstance(result, BaseException):
            failed.append(target)
            continue
        for raw in result:
            if score := _score(raw, terms):
                scored.append((score, _card(target, raw)))
    if failed and len(failed) == len(targets):
        return ToolError(
            error="upstream_error",
            detail=f"Could not reach {', '.join(failed)}. Try again shortly.",
        )
    scored.sort(key=lambda pair: -pair[0])
    cards = [card for _, card in scored[: max(1, min(limit, 24))]]

    note = f" ({', '.join(failed)} could not be reached.)" if failed else ""
    if not cards:
        return SearchCollectionsResult(
            message=f"No collections matched {query!r}.{note}", collections=[]
        )
    lines = "\n".join(
        f"- {c['title']} (catalog: {c['catalog']}, id: {c['id']}"
        f"{'' if c['mappable'] else ', not mappable'})"
        for c in cards
    )
    return SearchCollectionsResult(
        message=f"{len(cards)} collection(s) matching {query!r}:{note}\n{lines}",
        collections=cards,
    )


@tool
async def find_collections(
    query: str, catalog: CatalogId | None = None, limit: int = 5
) -> SearchCollectionsResult | ToolError:
    """Look up the catalog and collection id of a dataset the user named or
    asked about, e.g. "Landsat natural color" or "MiCASA carbon flux". Shows
    the user nothing.

    Use this, not ``browse_collections``, when the user asks about one
    dataset: pass the best match's ids on to ``describe``, ``list_items`` or
    ``show_item``. Searches every catalog unless ``catalog`` is given.
    """
    return await _search(query, catalog, limit)


@tool
async def browse_collections(
    query: str, catalog: CatalogId | None = None, limit: int = 8
) -> SearchCollectionsResult | ToolError:
    """Show the user cards of the datasets matching a topic, e.g. "wildfire"
    or "methane", to choose from.

    Use this only when the user asks what data is available or wants options
    to explore, not for a dataset they already named (use
    ``find_collections``). Picking a card opens its description in the card
    view itself; the pick does not come back to you as a message.
    """
    return await _search(query, catalog, limit)


@tool
async def list_items(
    catalog: CatalogId,
    collection_id: str,
    limit: int = 10,
    datetime: str | None = None,
    bbox: list[float] | None = None,
) -> ListItemsResult | ToolError:
    """List items (dated scenes) in a STAC collection, newest first.

    ``datetime`` is an RFC 3339 instant or range (``2024-01-01/2024-12-31``);
    ``bbox`` is ``[west, south, east, north]`` in degrees. Pass an item id to
    ``show_item`` to put it on a map.
    """
    base = CATALOGS[catalog]["stac"]
    params: dict[str, Any] = {"limit": max(1, min(limit, 100))}
    if datetime:
        params["datetime"] = datetime
    if bbox:
        params["bbox"] = ",".join(map(str, bbox))
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.get(
                f"{base}/collections/{collection_id}/items", params=params
            )
            if response.status_code == 404:
                return _not_found(f"collection {collection_id!r}", catalog)
            response.raise_for_status()
            features = response.json().get("features", [])
    except httpx.HTTPError as error:
        return ToolError(error="upstream_error", detail=f"STAC request failed: {error}")

    items = [ItemSummary(id=f["id"], datetime=_item_datetime(f)) for f in features]
    if not items:
        return ListItemsResult(
            message=f"No items in {collection_id} match those filters.", items=[]
        )
    lines = "\n".join(f"- {i['id']} ({i['datetime'] or 'no date'})" for i in items)
    return ListItemsResult(
        message=f"{len(items)} item(s) in {collection_id}:\n{lines}", items=items
    )


@tool
async def show_item(
    catalog: CatalogId, collection_id: str, item_id: str | None = None
) -> ShowItemResult | ToolError:
    """Show one STAC item on an interactive map, drawn with the collection's
    own render recipe. Without ``item_id``, shows the newest item.

    The result also carries the XYZ tile template, TileJSON and STAC item URLs,
    which GIS tools (QGIS, ArcGIS) can load directly.
    """
    cat = CATALOGS[catalog]
    if "raster" not in cat:
        return ToolError(
            error="not_mappable",
            detail=f"Catalog {catalog!r} has no raster API, so its items cannot "
            "be drawn. Use list_items to describe them instead.",
        )
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            response = await client.get(f"{cat['stac']}/collections/{collection_id}")
            if response.status_code == 404:
                return _not_found(f"collection {collection_id!r}", catalog)
            response.raise_for_status()
            collection = response.json()

            render = _pick_render(collection)
            if render is None:
                return ToolError(
                    error="not_mappable",
                    detail=f"{collection_id!r} has no renders, so it cannot be "
                    "drawn. Use list_items to describe its items instead.",
                )

            if item_id:
                response = await client.get(
                    f"{cat['stac']}/collections/{collection_id}/items/{item_id}"
                )
                if response.status_code == 404:
                    return _not_found(f"item {item_id!r} in {collection_id}", catalog)
                response.raise_for_status()
                item = response.json()
            else:
                response = await client.get(
                    f"{cat['stac']}/collections/{collection_id}/items",
                    params={"limit": 1},
                )
                response.raise_for_status()
                features = response.json().get("features", [])
                if not features:
                    return ToolError(
                        error="empty_collection",
                        detail=f"{collection_id!r} has no items to show.",
                    )
                item = features[0]

            item_base = (
                f"{cat['raster']}/collections/{collection_id}/items/{item['id']}"
            )
            tilejson_url = (
                f"{item_base}/WebMercatorQuad/tilejson.json?"
                f"{urlencode(render_params(render))}"
            )
            response = await client.get(tilejson_url)
            if not response.is_success:
                return ToolError(
                    error="not_mappable",
                    detail=f"The raster API could not draw {item['id']} "
                    f"(HTTP {response.status_code}): {response.text[:200]}",
                )
            tilejson = response.json()
    except httpx.HTTPError as error:
        return ToolError(error="upstream_error", detail=f"Request failed: {error}")

    title = str(collection.get("title") or collection_id)
    when = _item_datetime(item)
    bbox = item.get("bbox") or tilejson.get("bounds")
    result = ShowItemResult(
        message=f"Showing {item['id']} ({when or 'no date'}) from {title}.",
        catalog=catalog,
        collection_id=collection_id,
        collection_title=title,
        item_id=item["id"],
        item_datetime=when,
        render_title=str(render.get("title") or ""),
        tile_url=tilejson["tiles"][0],
        tilejson_url=tilejson_url,
        item_url=f"{cat['stac']}/collections/{collection_id}/items/{item['id']}",
    )
    if bbox:
        result["bbox"] = [float(v) for v in bbox[:4]]
    return result


class DescribeResult(ToolResult):
    """When and where a collection has data, plus its STAC record and files."""

    catalog: NotRequired[str]
    collection_id: NotRequired[str]
    title: NotRequired[str]
    stac_url: NotRequired[str]
    #: The STAC collection record as fetched, so the view's eox-stacinfo
    #: reads it locally instead of fetching it from the catalog.
    collection: NotRequired[dict[str, Any]]
    coverage: NotRequired[Coverage]
    sampled_item: NotRequired[str]
    data_assets: NotRequired[list[AssetFacts]]
    size: NotRequired[str]
    renders: NotRequired[list[str]]
    mappable: NotRequired[bool]


#: Most items scanned for dates and footprints. A fields-limited page of 1000
#: is ~0.6 MB and ~1.5 s, so this bounds describe to roughly 15 s.
_SCAN_LIMIT = 10_000
_SCAN_FIELDS = {
    "include": ["id", "bbox", "properties.datetime", "properties.start_datetime"],
    "exclude": ["geometry", "assets", "links"],
}


async def _scan_items(
    client: httpx.AsyncClient, stac: str, collection_id: str
) -> tuple[list[ItemRecord], bool]:
    """Every item's (id, day, bbox), following ``next`` links (GET or POST),
    and whether the scan stopped at ``_SCAN_LIMIT`` with items left."""
    body: dict[str, Any] = {
        "collections": [collection_id],
        "limit": 1000,
        "fields": _SCAN_FIELDS,
    }
    method, url = "POST", f"{stac}/search"
    payload: dict[str, Any] | None = body
    records: list[ItemRecord] = []
    seen = 0
    while True:
        response = await client.request(method, url, json=payload)
        response.raise_for_status()
        page = response.json()
        features = page.get("features", [])
        seen += len(features)
        records += [r for f in features if (r := item_record(f))]
        link = next(
            (lk for lk in page.get("links", []) if lk.get("rel") == "next"), None
        )
        if not link or not features:
            return records, False
        if seen >= _SCAN_LIMIT:
            return records, True
        url = link["href"]
        if link.get("method", "GET").upper() == "POST":
            method, payload = "POST", {**body, **(link.get("body") or {})}
        else:
            method, payload = "GET", None


def _asset_line(fact: AssetFacts) -> str:
    parts = [fact["key"]]
    if "shape" in fact:
        parts.append(" × ".join(map(str, fact["shape"])))
    if "resolution" in fact:
        parts.append(f"{fact['resolution']:g} {fact.get('crs', 'CRS units')} per pixel")
    for field in ("data_type", "unit"):
        if field in fact:
            parts.append(str(fact[field]))
    return ", ".join(parts)


@tool
async def describe(
    catalog: CatalogId, collection_id: str
) -> DescribeResult | ToolError:
    """Describe what a STAC collection covers, from all of its items: how many
    dates and over what span, how often (cadence) and with which gaps, and
    which areas and countries of the world its items cover. Also lists its
    data files (grid, data type, size).

    Use this before stating any of those facts, and name places from the
    countries it returns rather than from coordinates. Also shows the
    collection's coverage and STAC record to the user.
    """
    stac = CATALOGS[catalog]["stac"]
    collection_url = f"{stac}/collections/{collection_id}"
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as client:
            collection_r = await client.get(collection_url)
            if collection_r.status_code == 404:
                return _not_found(f"collection {collection_id!r}", catalog)
            collection_r.raise_for_status()
            collection = collection_r.json()
            (records, capped), newest_r = await asyncio.gather(
                _scan_items(client, stac, collection_id),
                client.get(f"{collection_url}/items", params={"limit": 1}),
            )
            newest = (
                (newest_r.json().get("features") or [None])[0]
                if newest_r.is_success
                else None
            )
    except httpx.HTTPError as error:
        return ToolError(error="upstream_error", detail=f"STAC request failed: {error}")

    title = str(collection.get("title") or collection_id)
    renders = sorted((collection.get("renders") or {}).keys())
    coverage = summarise(records, capped)
    facts = asset_facts(newest) if newest else []
    size = size_summary(facts, None if capped else coverage["items"])

    lines = [f"{title} ({catalog}/{collection_id})"]
    lines += coverage_text(coverage) if records else ["No dated items found."]
    if facts and newest:
        lines.append(
            f"Files (on {newest['id']}): " + "; ".join(map(_asset_line, facts)) + "."
        )
    lines.append(size)
    lines.append(
        f"Renders: {', '.join(renders) if renders else 'none (cannot be mapped)'}"
    )

    result = DescribeResult(
        message="\n".join(lines),
        catalog=catalog,
        collection_id=collection_id,
        title=title,
        stac_url=collection_url,
        collection=collection,
        coverage=coverage,
        data_assets=facts,
        size=size,
        renders=renders,
        mappable=bool(renders) and "raster" in CATALOGS[catalog],
    )
    if newest:
        result["sampled_item"] = newest["id"]
    return result


TOOLS = [find_collections, browse_collections, describe, list_items, show_item]

VIEWS = {"browse_collections": "picker", "describe": "describe", "show_item": "map"}

# Where the map's tiles come from: each catalog's raster API, plus the
# basemap: CARTO when the view was built with a key, else OpenFreeMap.
# MapLibre fetch()es tiles from a worker (connectDomains); the same origins
# go in resourceDomains too, as veda-ui-mcp declares for its map.
_MAP_ORIGINS = sorted({origin(c["raster"]) for c in CATALOGS.values() if "raster" in c})
_BASEMAP_ORIGINS = [
    "https://tiles.openfreemap.org",
    "https://basemaps.cartocdn.com",
    "https://tiles.basemaps.cartocdn.com",
]
_MAP_ORIGINS += _BASEMAP_ORIGINS
VIEW_CSP = {
    "map": {"connectDomains": _MAP_ORIGINS, "resourceDomains": _MAP_ORIGINS},
    # eox-stacinfo reads the STAC record from the result (a blob: or data:
    # URL made in the view), so no STAC host is listed: the view contacts no
    # catalog. Its UI library loads the Inter font and icon CSS from eox.at,
    # and its icon fonts fall back to jsDelivr (the bundled copies are not
    # inlined into the single file). The footprint map needs the basemap hosts.
    "describe": {
        "connectDomains": _BASEMAP_ORIGINS,
        "resourceDomains": ["https://eox.at", "https://cdn.jsdelivr.net"]
        + _BASEMAP_ORIGINS,
    },
}
# A picked card opens the describe panel inside the picker, so it fetches
# what describe fetches.
VIEW_CSP["picker"] = VIEW_CSP["describe"]
