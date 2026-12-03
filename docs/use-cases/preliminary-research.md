---
# Read by toolsets/stac/tests/test_use_cases.py (run with ./scripts/test -m live).
id: turkey-syria-earthquake
catalog: veda-disasters
# The worst-hit region, Hatay to Malatya, around the Kahramanmaraş epicentre.
bbox: [35.5, 35.8, 39.0, 38.5]
dates: 2023-01-01/2023-03-31
event: 2023-02-06
expect:
  # Each must have at least one date before the event and one on or after
  # it, inside the bbox and the dates.
  collections:
    - sentinel2-naturalcolor-daily
    - landsat-naturalcolor-daily
    - sentinel1-sar-rgb-daily
  # Each collection must have real pixels (a rendered tile, not just a bbox)
  # at each place, on a date before the event and one on or after it. Each
  # item is one satellite pass with its own footprint, so this is what "the
  # same area, before and after" needs.
  places:
    Kahramanmaraş: [36.94, 37.58]
    Gaziantep: [37.38, 37.07]
    Malatya: [38.31, 38.35]
---

# Turkey/Syria earthquake, before and after

**Persona:** a scientist who writes Python but not JavaScript, and needs to
show the result to people who do not code.

## Question

> Using VEDA disasters, show the Turkey/Syria earthquake area before and after
> 6 February 2023: Sentinel-2 and Landsat imagery side by side, and Sentinel-1
> radar for the days after.

## Output

A report with a before/after map and a radar view, ready to share, plus a
notebook that reproduces it.

## The bar

The scientist gets both in about 10 minutes, compared with an afternoon by
hand.

## Why not NDVI

The first draft asked how vegetation changed. No NDVI collection in VEDA
disasters covers Turkey/Syria in early 2023 (`landsat-ndvi-daily` is US-only,
2025–2026). The collections that do are pre-rendered colour and radar views,
not the bands NDVI needs. For an earthquake, before/after imagery and radar
change are also closer to what responders look at.

## Feasibility

Checked on 2026-11-20 against the live catalog. Each item is one satellite
pass, so a "before" and an "after" item often cover different ground; what
matters is the dates with real pixels at a given place (a rendered tile there,
at least half filled).

| Place | Sentinel-2 before / after | Landsat before / after | Sentinel-1 before / after |
| ----- | ------------------------- | ---------------------- | ------------------------- |
| Kahramanmaraş | 10 Jan / 9, 19 Feb | 21, 29 Jan / 14, 22 Feb | 4 Feb / 9, 10 Feb |
| Gaziantep | 10 Jan / 9, 19 Feb | 21, 29 Jan / 7, 14, 22 Feb | 4 Feb / 9, 10 Feb |
| Malatya | 10 Jan / 9, 19 Feb | 21, 22, 29 Jan / 7, 23 Feb | 4, 5 Feb / 10, 17 Feb |
| Antakya | none / 9, 19 Feb | 20, 21, 29 Jan / 13, 14, 21, 22 Feb | none / 9, 10 Feb |

So the question is answerable for Kahramanmaraş, Gaziantep and Malatya with
all three collections. Antakya, the worst-hit city, has a before/after pair
only in Landsat: the report should say so rather than show Sentinel-2 or
Sentinel-1 there. Sentinel-2 has one clear "before" date (10 Jan), four weeks
before the event; any change seen there may not all be the earthquake.

What the tools cannot do yet: pick the pair of dates for a place (today it
takes a `list_items` call and the model reading bboxes, which does not see
empty pixels), and show two dates side by side.

## Checks

| Level | What | How |
| ----- | ---- | --- |
| Data | The catalog has each expected collection, with pixels at each place on a date before the event and one after. | `./scripts/test -m live` |
| Tools | The report and notebook hold the expected maps and code. | To come, with the report. |
| Model | Claude, given the question, calls the right tools and states the right facts. | To come: an evaluation through the Claude API, as a pass rate over several runs. |
| Human | It feels useful, and the report can be shared. | By hand in Claude Desktop, below. |

By hand:

- [ ] Claude finds the three collections without being told their ids.
- [ ] The report shows before and after for the same area.
- [ ] The notebook runs and reproduces the figures.
- [ ] It took about 10 minutes.
