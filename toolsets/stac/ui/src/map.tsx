import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { onData } from "@developmentseed/mcp-view";

import "./styles.css";

// Mirror ShowItemResult in tools.py. The host injects structuredContent.
interface ShowItemResult {
  message: string;
  collection_title?: string;
  item_id?: string;
  item_datetime?: string;
  render_title?: string;
  bbox?: number[];
  tile_url?: string;
  tilejson_url?: string;
  item_url?: string;
}

type TileStatus =
  | { kind: "loading" }
  | { kind: "loaded"; failed: number }
  | { kind: "failed" };

function statusText(status: TileStatus): string {
  if (status.kind === "loading") return "Loading tiles…";
  if (status.kind === "failed") return "No tiles could be loaded.";
  return status.failed ? `Loaded, ${status.failed} tile(s) failed.` : "Tiles loaded.";
}

// Web Mercator stops short of the poles; a [-90, 90] bbox would not fit.
const MAX_LAT = 85.05;
const clampLat = (lat: number) => Math.max(-MAX_LAT, Math.min(MAX_LAT, lat));

// CARTO Positron when a key was set at build time, else OpenFreeMap (open
// data and styles, no key). CARTO wants the key on every request under
// basemaps.cartocdn.com: style, tiles, glyphs and sprites.
const CARTO_KEY = import.meta.env.VITE_CARTO_API_KEY;

function basemap(): Pick<maplibregl.MapOptions, "style" | "transformRequest"> {
  if (!CARTO_KEY) return { style: "https://tiles.openfreemap.org/styles/positron" };
  return {
    style: "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json",
    transformRequest: (url) => {
      if (!new URL(url).hostname.endsWith("basemaps.cartocdn.com")) return { url };
      const withKey = new URL(url);
      withKey.searchParams.set("key", CARTO_KEY);
      return { url: withKey.toString() };
    },
  };
}

function MapView({ data }: { data: ShowItemResult }) {
  const ref = useRef<HTMLDivElement>(null);
  const [status, setStatus] = useState<TileStatus>({ kind: "loading" });
  const [basemapError, setBasemapError] = useState<string | null>(null);

  useEffect(() => {
    if (!ref.current || !data.tile_url) return;
    const tileUrl = data.tile_url;
    const map = new maplibregl.Map({
      container: ref.current,
      ...basemap(),
      center: [0, 20],
      zoom: 1,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }));

    map.on("load", () => {
      map.addSource("item", {
        type: "raster",
        tiles: [tileUrl],
        tileSize: 256,
        ...(data.bbox ? { bounds: data.bbox as [number, number, number, number] } : {}),
      });
      // Under the first label layer, so place names stay readable.
      const firstLabel = map.getStyle().layers.find((l) => l.type === "symbol")?.id;
      map.addLayer(
        { id: "item", type: "raster", source: "item", paint: { "raster-opacity": 0.85 } },
        firstLabel,
      );
    });

    // Count the item layer's tiles between idles, so the status says whether
    // data is still coming, arrived, or never will.
    let ok = 0;
    let failed = 0;
    map.on("dataloading", (e) => {
      if ("sourceId" in e && e.sourceId === "item") setStatus({ kind: "loading" });
    });
    map.on("data", (e) => {
      if ("sourceId" in e && e.sourceId === "item" && "tile" in e && e.tile) ok++;
    });
    map.on("error", (e) => {
      if ("sourceId" in e && e.sourceId === "item") failed++;
      // Anything else (style, basemap tiles, glyphs) is shown, not swallowed:
      // a basemap that never loads would otherwise read as "Loading…" forever.
      else setBasemapError(e.error?.message || "unknown error");
    });
    map.on("idle", () => {
      setStatus(ok === 0 && failed > 0 ? { kind: "failed" } : { kind: "loaded", failed });
      ok = 0;
      failed = 0;
    });

    if (data.bbox) {
      const [w, s, e, n] = data.bbox;
      map.fitBounds([w, clampLat(s), e, clampLat(n)], { padding: 20, duration: 0 });
    }
    return () => map.remove();
  }, [data]);

  return (
    <>
      <div id="map" ref={ref} />
      <div className="caption">
        <strong>{data.collection_title}</strong>
        <div className="muted">
          {data.item_id} · {data.item_datetime || "no date"}
          {data.render_title ? ` · ${data.render_title}` : ""}
        </div>
        <div className={`status ${status.kind}`} role="status">
          {statusText(status)}
        </div>
        {basemapError && (
          <div className="status failed" role="alert">
            Basemap problem: {basemapError}
          </div>
        )}
        <details>
          <summary>Use in GIS</summary>
          <label>
            XYZ tiles <input readOnly value={data.tile_url} onFocus={(e) => e.target.select()} />
          </label>
          <label>
            TileJSON <input readOnly value={data.tilejson_url} onFocus={(e) => e.target.select()} />
          </label>
          <label>
            STAC item <input readOnly value={data.item_url} onFocus={(e) => e.target.select()} />
          </label>
        </details>
      </div>
    </>
  );
}

function App() {
  const [data, setData] = useState<ShowItemResult | null>(null);
  useEffect(() => {
    onData<ShowItemResult>(setData);
  }, []);

  if (!data) return <div className="caption">Waiting for the tool result…</div>;
  if (!data.tile_url) return <div className="caption">{data.message}</div>;
  return <MapView data={data} />;
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
