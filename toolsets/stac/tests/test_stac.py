from stac.tools import render_params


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
