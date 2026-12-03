"""When and where a collection has data, from its items' dates and bboxes.

Pure functions over the small per-item records (id, date, bbox) that a
fields-limited ``/search`` returns, so a collection of thousands of items is
summarised without fetching a single geometry or asset.

Where: items are grouped into areas — footprints whose 1° grid cells touch or
neighbour each other — and each area is named by the Natural Earth countries
its footprints intersect, so place names come from data, not from the model.
"""

import json
import math
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import NotRequired, TypedDict

from shapely import STRtree, box
from shapely.geometry import shape
from shapely.ops import unary_union

#: A footprint at least this wide (degrees lon) or tall (lat) is "global".
_GLOBAL_LON, _GLOBAL_LAT = 180.0, 90.0
#: Grid cell size for grouping footprints into areas.
_CELL_DEG = 1.0
#: Most cells one footprint may mark; bigger ones are coarsened, not dropped.
_MAX_CELLS = 400


class ItemRecord(TypedDict):
    id: str
    day: date
    bbox: list[float]


class Gap(TypedDict):
    after: str
    before: str
    days: int


class Area(TypedDict):
    bbox: list[float]
    items: int
    dates: int
    first: str
    last: str
    countries: list[str]
    #: Items per UTC day in this area, so the view can filter its chart to it.
    per_day: dict[str, int]


class Coverage(TypedDict):
    items: int
    dates: int
    first: str
    last: str
    cadence: str
    gaps: list[Gap]
    #: Items per UTC day (ISO date), for the view's year → month → day chart.
    per_day: dict[str, int]
    global_items: int
    areas: list[Area]
    countries: list[str]
    capped: NotRequired[bool]


def item_record(feature: dict) -> ItemRecord | None:
    """The id, UTC day and bbox of a search feature; None if it has none."""
    props = feature.get("properties") or {}
    stamp = props.get("datetime") or props.get("start_datetime")
    bbox = feature.get("bbox")
    if not stamp or not isinstance(bbox, list) or len(bbox) < 4:
        return None
    try:
        day = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).date()
    except ValueError:
        return None
    # A 3D bbox is [w, s, zmin, e, n, zmax].
    w, s, e, n = (bbox[0], bbox[1], bbox[3], bbox[4]) if len(bbox) == 6 else bbox[:4]
    return ItemRecord(id=str(feature.get("id", "")), day=day, bbox=[w, s, e, n])


def cadence(days: list[date]) -> str:
    """The typical spacing of distinct dates, in words."""
    if len(days) < 2:
        return "a single date" if days else "no dates"
    median = statistics.median((b - a).days for a, b in zip(days, days[1:]))
    for name, low, high in (
        ("daily", 0, 1.5),
        ("weekly", 6, 8),
        ("roughly biweekly", 13, 17),
        ("monthly", 27, 32),
        ("quarterly", 88, 93),
        ("yearly", 360, 370),
    ):
        if low <= median <= high:
            return name
    return f"irregular (typically {median:g} days apart)"


def gaps(days: list[date], top: int = 5) -> list[Gap]:
    """The largest breaks in an otherwise regular series of dates."""
    if len(days) < 3:
        return []
    spans = [(b - a).days for a, b in zip(days, days[1:])]
    threshold = max(3 * statistics.median(spans), 2)
    found = [
        Gap(after=a.isoformat(), before=b.isoformat(), days=(b - a).days)
        for a, b in zip(days, days[1:])
        if (b - a).days > threshold
    ]
    return sorted(found, key=lambda g: -g["days"])[:top]


def _cells(bbox: list[float]) -> set[tuple[int, int]]:
    w, s, e, n = bbox
    size = _CELL_DEG
    while (math.floor(e / size) - math.floor(w / size) + 1) * (
        math.floor(n / size) - math.floor(s / size) + 1
    ) > _MAX_CELLS:
        size *= 2
    scale = int(size / _CELL_DEG)
    return {
        (x * scale, y * scale)
        for x in range(math.floor(w / size), math.floor(e / size) + 1)
        for y in range(math.floor(s / size), math.floor(n / size) + 1)
    }


def _group(records: list[ItemRecord]) -> list[list[ItemRecord]]:
    """Items whose footprints share or neighbour a grid cell, together."""
    parent: dict[tuple[int, int], tuple[int, int]] = {}

    def find(c: tuple[int, int]) -> tuple[int, int]:
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    def union(a: tuple[int, int], b: tuple[int, int]) -> None:
        parent[find(a)] = find(b)

    item_cells = [_cells(r["bbox"]) for r in records]
    for cells in item_cells:
        for c in cells:
            parent.setdefault(c, c)
        first = next(iter(cells))
        for c in cells:
            union(first, c)
    for cx, cy in list(parent):
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if (cx + dx, cy + dy) in parent:
                    union((cx, cy), (cx + dx, cy + dy))

    groups: dict[tuple[int, int], list[ItemRecord]] = defaultdict(list)
    for record, cells in zip(records, item_cells):
        groups[find(next(iter(cells)))].append(record)
    return sorted(groups.values(), key=len, reverse=True)


class _Countries:
    """Natural Earth 1:50m countries, loaded on first use."""

    _tree: STRtree | None = None
    _names: list[str] = []

    @classmethod
    def touching(cls, footprints: list[list[float]]) -> list[str]:
        if cls._tree is None:
            path = Path(__file__).with_name("data") / "countries.geojson"
            features = json.loads(path.read_text(encoding="utf-8"))["features"]
            cls._names = [f["properties"]["name"] for f in features]
            cls._tree = STRtree([shape(f["geometry"]) for f in features])
        area = unary_union([box(b[0], b[1], b[2], b[3]) for b in footprints])
        hits = cls._tree.query(area, predicate="intersects")
        return sorted({cls._names[i] for i in hits})


def _by_items(areas: list[Area]) -> list[str]:
    """Countries, most items first (ties alphabetical)."""
    items: Counter[str] = Counter()
    for a in areas:
        for country in a["countries"]:
            items[country] += a["items"]
    return sorted(items, key=lambda c: (-items[c], c))


def summarise(records: list[ItemRecord], capped: bool = False) -> Coverage:
    days = sorted({r["day"] for r in records})
    per_day = Counter(r["day"].isoformat() for r in records)
    is_global = [
        r["bbox"][2] - r["bbox"][0] >= _GLOBAL_LON
        or r["bbox"][3] - r["bbox"][1] >= _GLOBAL_LAT
        for r in records
    ]
    local = [r for r, g in zip(records, is_global) if not g]

    areas: list[Area] = []
    for group in _group(local) if local else []:
        group_days = sorted({r["day"] for r in group})
        boxes = [r["bbox"] for r in group]
        areas.append(
            Area(
                bbox=[
                    min(b[0] for b in boxes),
                    min(b[1] for b in boxes),
                    max(b[2] for b in boxes),
                    max(b[3] for b in boxes),
                ],
                items=len(group),
                dates=len(group_days),
                first=group_days[0].isoformat(),
                last=group_days[-1].isoformat(),
                countries=_Countries.touching(boxes),
                per_day=dict(
                    sorted(Counter(r["day"].isoformat() for r in group).items())
                ),
            )
        )

    coverage = Coverage(
        items=len(records),
        dates=len(days),
        first=days[0].isoformat() if days else "",
        last=days[-1].isoformat() if days else "",
        cadence=cadence(days),
        gaps=gaps(days),
        per_day=dict(sorted(per_day.items())),
        global_items=sum(is_global),
        areas=areas,
        countries=_by_items(areas),
    )
    if capped:
        coverage["capped"] = True
    return coverage


def coverage_text(c: Coverage, limit: int = 8) -> list[str]:
    """The coverage as lines for the model, stated plainly."""
    note = (
        " (first items only: the collection is larger than the scan limit)"
        if c.get("capped")
        else ""
    )
    lines = [
        f"When: {c['items']} items on {c['dates']} distinct dates, {c['first']} to {c['last']}, {c['cadence']}{note}."
    ]
    if c["gaps"]:
        lines.append(
            "Largest gaps: "
            + "; ".join(
                f"{g['after']} → {g['before']} ({g['days']} days)" for g in c["gaps"]
            )
            + "."
        )
    if c["global_items"]:
        lines.append(f"Where: {c['global_items']} items cover the whole globe.")
    if c["areas"]:
        lines.append(
            f"Where: {len(c['areas'])} separate area(s); their footprint "
            f"bounding boxes touch {len(c['countries'])} countries "
            "(Natural Earth borders):"
        )
        for a in c["areas"][:limit]:
            names = ", ".join(a["countries"]) or "no country (open water)"
            w, s, e, n = (round(v, 2) for v in a["bbox"])
            lines.append(
                f"- {names}: {a['items']} items on {a['dates']} dates, "
                f"{a['first']} to {a['last']} (bbox {w}, {s}, {e}, {n})"
            )
        if len(c["areas"]) > limit:
            lines.append(f"- … and {len(c['areas']) - limit} smaller areas.")
    return lines
