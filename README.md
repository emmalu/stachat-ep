# stachat

Explore STAC catalogs by asking Claude or ChatGPT, and get maps (and soon
charts and reports) inline in the chat. An [MCP App](https://github.com/modelcontextprotocol/ext-apps)
built on the [mcp-toolsets](https://github.com/developmentseed/mcp-toolsets)
template and its `mcp-toolsets-runtime`.

A third way to explore STAC metadata, next to
[STAC Browser](https://stac-browser.maap-project.org/) (metadata pages) and
[STAC Map](https://developmentseed.org/stac-map/) (map-first): start from a
question, end with an output you keep.

<!-- insert gif -->

![demo](./docs/use-cases/stachat-ep.gif)

**Status:** proof of concept. The host is the chat app people already use
(Claude Desktop, ChatGPT), so there is no agent to run.

## Catalogs

| id               | STAC API                                            | Raster API     |
| ---------------- | --------------------------------------------------- | -------------- |
| `veda-disasters` | `https://staging.disasters.openveda.cloud/api/stac` | `…/api/raster` |
| `eic-staging`    | `https://eic-staging.staging.earth.gov/api/stac`    | `…/api/raster` |

Items are drawn with each collection's own `renders` (the `dashboard` render
when there is one) through titiler-pgstac.

## Tools (`toolsets/stac`)

| Tool                 | What it does                                                                                                                   |
| -------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `find_collections`   | Looks up a dataset's catalog and id from its name. Shows nothing; Claude uses it for a named dataset.                          |
| `browse_collections` | Cards of the datasets matching a topic. Selecting a card opens its description in place, without a chat message.               |
| `describe`           | When and where a collection has data (dates, cadence, gaps, areas, countries), its files and its STAC record (`eox-stacinfo`). |
| `list_items`         | Items in a collection, newest first, filtered by `datetime` and `bbox`.                                                        |
| `show_item`          | One item on a MapLibre map, with tile-loading status and XYZ / TileJSON / STAC links for GIS tools.                            |

## Run it locally with Claude Desktop

Needs [uv](https://docs.astral.sh/uv/) and Node 22.

```sh
uv sync
cp .example.env .env          # optional: VITE_CARTO_API_KEY for a CARTO basemap
./scripts/build-views         # builds the map view (re-run after changing ui/ or .env)
uv run mcp-serve-local        # serves on http://localhost:8000
```

Add this under `mcpServers` in
`~/Library/Application Support/Claude/claude_desktop_config.json`, using the
absolute path to your `npx` (Claude Desktop does not load your shell's PATH):

```json
"stachat": {
  "command": "/absolute/path/to/npx",
  "args": ["-y", "mcp-remote", "http://localhost:8000/stac/mcp"],
  "env": { "PATH": "/absolute/path/to/node/bin:/usr/bin:/bin" }
}
```

Quit Claude Desktop completely (Cmd+Q) and reopen it, then ask:
_"Show the newest item of casagfed-carbonflux-monthgrid-v3 from eic-staging."_

Claude Desktop reads a view once per connection. After rebuilding a view or
changing its CSP, restart `mcp-serve-local` **and** quit and reopen Claude
Desktop.

## Basemap

With `VITE_CARTO_API_KEY` set at build time the map uses CARTO Positron;
without it, the keyless [OpenFreeMap](https://openfreemap.org) Positron. The
key is built into the view, so anyone who can open the view can read it: use a
key made for this app only.

## Develop

```sh
./scripts/test     # pytest, including the runtime contract sweep
./scripts/lint     # ruff + mypy
./scripts/format
```

Runtime, deployment and the template's conventions:
[docs/TEMPLATE.md](docs/TEMPLATE.md).
