"""Data-level checks of docs/use-cases: the catalog really has what each
scenario assumes. Live (they query the catalogs), so they run only with
``./scripts/test -m live``.
"""

import io
import math
from datetime import date
from pathlib import Path

import httpx
import pytest
import yaml
from PIL import Image

from stac.tools import list_items, show_item

USE_CASES = Path(__file__).parents[3] / "docs" / "use-cases"
#: Zoom of the tile checked at a place (~20 km across at these latitudes).
_ZOOM = 11


def _front_matter(path: Path) -> dict:
    """The YAML between the leading ``---`` lines, or {} without one."""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        return {}
    return yaml.safe_load(text.split("---\n", 2)[1]) or {}


CASES = [
    (case, collection, place)
    for path in sorted(USE_CASES.glob("*.md"))
    if (case := _front_matter(path))
    for collection in case["expect"]["collections"]
    for place in case["expect"]["places"]
]


def _tile(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2**z
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n
    return int((lon + 180) / 360 * n), int(y)


async def _has_pixels(client, catalog, collection, item_id, lon, lat) -> bool:
    """The item's rendered tile at (lon, lat) is at least half filled."""
    shown = await show_item.ainvoke(
        {"catalog": catalog, "collection_id": collection, "item_id": item_id}
    )
    w, s, e, n = shown.get("bbox") or (0, 0, 0, 0)
    if "tile_url" not in shown or not (w <= lon <= e and s <= lat <= n):
        return False
    x, y = _tile(lon, lat, _ZOOM)
    url = shown["tile_url"].format(z=_ZOOM, x=x, y=y)
    response = await client.get(url)
    if response.status_code != 200:
        return False
    alpha = Image.open(io.BytesIO(response.content)).convert("RGBA").getchannel("A")
    # Fraction of non-transparent pixels: the 0/255 histogram of the alpha band.
    empty = alpha.histogram()[0]
    return empty <= alpha.width * alpha.height / 2


@pytest.mark.live
@pytest.mark.parametrize(
    ("case", "collection", "place"),
    CASES,
    ids=[f"{c['id']}/{col}/{place}" for c, col, place in CASES],
)
async def test_place_has_pixels_before_and_after_the_event(case, collection, place):
    start, end = str(case["dates"]).split("/")
    result = await list_items.ainvoke(
        {
            "catalog": case["catalog"],
            "collection_id": collection,
            "limit": 100,
            "datetime": f"{start}T00:00:00Z/{end}T23:59:59Z",
            "bbox": case["bbox"],
        }
    )
    assert "items" in result, result
    event = case["event"].isoformat()
    items = sorted(result["items"], key=lambda i: i["datetime"])
    lon, lat = case["expect"]["places"][place]
    async with httpx.AsyncClient(timeout=60) as client:
        # Nearest the event first, stopping at the first item with pixels.
        for side, candidates in (
            ("before", [i for i in reversed(items) if i["datetime"][:10] < event]),
            ("on or after", [i for i in items if i["datetime"][:10] >= event]),
        ):
            for item in candidates:
                if await _has_pixels(
                    client, case["catalog"], collection, item["id"], lon, lat
                ):
                    break
            else:
                pytest.fail(f"no pixels at {place} {side} {event}")


def test_use_cases_parse():
    """Offline: every use case with front matter has what the live test reads."""
    for path in sorted(USE_CASES.glob("*.md")):
        case = _front_matter(path)
        if not case:
            continue
        for key in ("id", "catalog", "bbox", "dates", "event", "expect"):
            assert key in case, f"{path.name} lacks {key!r}"
        for key in ("collections", "places"):
            assert key in case["expect"], f"{path.name} lacks expect.{key}"
        assert isinstance(case["event"], date), f"{path.name}: event is not a date"
