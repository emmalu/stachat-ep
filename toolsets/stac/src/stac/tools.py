"""STAC catalogs as tools: list a collection's items, show one on a map.

Spike scope: two VEDA-stack catalogs (STAC API + titiler-pgstac raster API),
items drawn with the collection's own ``renders`` recipe. Tools pass only
short ids between each other, which the model can write itself, so nothing
here depends on session state (Claude Desktop and ChatGPT run no
``mcp_state`` agent).
"""

import json
from typing import Any, Literal, NotRequired, TypedDict
from urllib.parse import urlencode

import httpx
from langchain_core.tools import tool

from mcp_runtime.tool_result import ToolError, ToolResult

CATALOGS: dict[str, dict[str, str]] = {
    "veda-disasters": {
        "title": "VEDA Disasters (dev)",
        "stac": "https://dev.disasters.openveda.cloud/api/stac",
        "raster": "https://dev.disasters.openveda.cloud/api/raster",
    },
    "eic-staging": {
        "title": "Earth Information Center (staging)",
        "stac": "https://eic-staging.staging.earth.gov/api/stac",
        "raster": "https://eic-staging.staging.earth.gov/api/raster",
    },
}

CatalogId = Literal["veda-disasters", "eic-staging"]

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


TOOLS = [list_items, show_item]

VIEWS = {"show_item": "map"}

# Where the map's tiles come from: each catalog's raster API, plus the
# basemap: CARTO when the view was built with a key, else OpenFreeMap.
# MapLibre fetch()es tiles from a worker (connectDomains); the same origins
# go in resourceDomains too, as veda-ui-mcp declares for its map.
_MAP_ORIGINS = [
    "https://dev.disasters.openveda.cloud",
    "https://eic-staging.staging.earth.gov",
    "https://tiles.openfreemap.org",
    "https://basemaps.cartocdn.com",
    "https://tiles.basemaps.cartocdn.com",
]
VIEW_CSP = {"map": {"connectDomains": _MAP_ORIGINS, "resourceDomains": _MAP_ORIGINS}}
