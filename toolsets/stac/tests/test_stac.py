from datetime import date

import pytest

from stac.catalogs import CATALOGS, load
from stac.coverage import cadence, coverage_text, gaps, item_record, summarise
from stac.describe import asset_facts, size_summary
from stac.tools import _card, _score, render_params


def test_render_params_encodes_a_veda_render():
    render = {
        "assets": ["total"],
        "bidx": [1],
        "nodata": 0,
        "rescale": [[0, 100], [5, 10]],
        "colormap": {"1": [255, 0, 0, 255]},
        "title": "ignored",
    }
    assert render_params(render) == [
        ("assets", "total"),
        ("bidx", "1"),
        ("nodata", "0"),
        ("colormap", '{"1": [255, 0, 0, 255]}'),
        ("rescale", "0,100"),
        ("rescale", "5,10"),
    ]


def test_shipped_catalogs_load():
    assert set(CATALOGS) == {
        "veda-disasters",
        "eic-staging",
        "earth-search",
    }
    assert {cid for cid, c in CATALOGS.items() if "raster" in c} == {
        "veda-disasters",
        "eic-staging",
    }


@pytest.mark.parametrize(
    "yaml_text, problem",
    [
        ("Bad_Id:\n  title: x\n  stac: https://a.example\n", "bad catalog id"),
        ("ok:\n  stac: https://a.example\n", "needs a title"),
        ("ok:\n  title: x\n  stac: http://a.example\n", "https://"),
        ("ok:\n  title: x\n  stac: https://a.example\n  raster: nope\n", "https://"),
    ],
)
def test_malformed_catalogs_fail_naming_the_problem(tmp_path, yaml_text, problem):
    path = tmp_path / "catalogs.yaml"
    path.write_text(yaml_text)
    with pytest.raises(RuntimeError, match=problem):
        load(path)


def test_raster_is_optional(tmp_path):
    path = tmp_path / "catalogs.yaml"
    path.write_text("plain:\n  title: Plain\n  stac: https://a.example/stac/\n")
    assert load(path) == {"plain": {"title": "Plain", "stac": "https://a.example/stac"}}


def test_score_counts_matching_terms_across_fields():
    raw = {"id": "burn-severity", "title": "Fire", "keywords": ["wildfire"]}
    assert _score(raw, ["wildfire", "burn", "flood"]) == 2
    assert _score(raw, ["flood"]) == 0


def test_card_reads_open_ended_extent_and_mappability():
    raw = {
        "id": "c1",
        "description": "  many\n  words  ",
        "extent": {"temporal": {"interval": [["2020-01-01T00:00:00Z", None]]}},
        "renders": {"dashboard": {}},
    }
    card = _card("eic-staging", raw)
    assert card["title"] == "c1"
    assert card["description"] == "many words"
    assert (card["start"], card["end"]) == ("2020-01-01T00:00:00Z", "")
    assert card["mappable"] is True
    assert _card("eic-staging", {"id": "c2"})["mappable"] is False


MICASA_ASSET = {
    "type": "image/tiff; application=geotiff",
    "roles": ["data", "layer"],
    "proj:shape": [1800, 3600],
    "proj:transform": [0.1, 0.0, -180.0, 0.0, -0.1, 90.0],
    "raster:bands": [{"data_type": "float32", "unit": "g m-2 day-1", "nodata": "nan"}],
}


def test_asset_facts_reads_stated_metadata_and_skips_previews():
    item = {
        "properties": {"proj:epsg": 4326},
        "assets": {
            "rh": MICASA_ASSET,
            "rendered_preview_rh": {"type": "image/png", "roles": ["overview"]},
        },
    }
    [fact] = asset_facts(item)
    assert fact == {
        "key": "rh",
        "media_type": "image/tiff; application=geotiff",
        "shape": [1800, 3600],
        "resolution": 0.1,
        "crs": "EPSG:4326",
        "bands": 1,
        "data_type": "float32",
        "unit": "g m-2 day-1",
        "nodata": "nan",
        "uncompressed_bytes": 1800 * 3600 * 4,
    }


def test_size_summary_labels_computed_sizes_and_prefers_file_size():
    facts = asset_facts({"assets": {k: MICASA_ASSET for k in ("a", "b")}})
    computed = size_summary(facts, 288)
    assert "51.8 MB" in computed and "uncompressed" in computed
    assert "14.9 GB" in computed

    stated = asset_facts({"assets": {"a": {**MICASA_ASSET, "file:size": 5_000_000}}})
    assert "5.0 MB (file:size" in size_summary(stated, None)


def test_size_summary_says_unknown_instead_of_guessing():
    facts = asset_facts({"assets": {"a": {"type": "image/tiff", "roles": ["data"]}}})
    assert size_summary(facts, 10).startswith("Size: unknown")


def _feature(day, bbox, key="datetime"):
    return {"id": day, "bbox": bbox, "properties": {key: f"{day}T00:00:00Z"}}


def test_item_record_reads_ranges_and_3d_bboxes_and_skips_undated():
    r = item_record(_feature("2024-05-01", [1, 2, 0, 3, 4, 9], key="start_datetime"))
    assert r == {"id": "2024-05-01", "day": date(2024, 5, 1), "bbox": [1, 2, 3, 4]}
    assert item_record({"id": "x", "bbox": [0, 0, 1, 1], "properties": {}}) is None


def test_cadence_names_regular_series_and_reports_irregular_ones():
    monthly = [date(2020, m, 1) for m in range(1, 13)]
    assert cadence(monthly) == "monthly"
    assert cadence([date(2020, 1, 1)]) == "a single date"
    assert cadence([date(2020, 1, 1), date(2020, 1, 11), date(2020, 1, 21)]).startswith(
        "irregular"
    )


def test_gaps_find_breaks_in_a_regular_series():
    days = [date(2020, 1, d) for d in range(1, 11)] + [date(2020, 3, 1)]
    assert gaps(days) == [{"after": "2020-01-10", "before": "2020-03-01", "days": 51}]


def test_summarise_groups_nearby_footprints_and_names_countries():
    records = [
        item_record(_feature("2023-02-07", [36.0, 36.0, 37.0, 37.0])),  # Turkey/Syria
        item_record(_feature("2023-02-08", [36.9, 36.5, 37.8, 37.5])),  # neighbours it
        item_record(_feature("2024-06-01", [-100.0, 40.0, -99.5, 40.5])),  # Kansas
        item_record(_feature("2024-06-02", [-180, -90, 180, 90])),  # global
    ]
    c = summarise([r for r in records if r])
    assert (c["items"], c["dates"], c["global_items"]) == (4, 4, 1)
    assert [a["items"] for a in c["areas"]] == [2, 1]
    assert "Turkey" in c["areas"][0]["countries"]
    assert c["areas"][1]["countries"] == ["United States of America"]
    assert c["areas"][0]["per_day"] == {"2023-02-07": 1, "2023-02-08": 1}
    assert c["per_day"] == {
        "2023-02-07": 1,
        "2023-02-08": 1,
        "2024-06-01": 1,
        "2024-06-02": 1,
    }
    assert c["countries"][0] in ("Syria", "Turkey")  # 2 items beats Kansas's 1
    text = "\n".join(coverage_text(c))
    assert "4 items on 4 distinct dates" in text and "whole globe" in text
