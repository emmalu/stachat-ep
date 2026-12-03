import type maplibregl from "maplibre-gl";

// CARTO Positron when a key was set at build time, else OpenFreeMap (open
// data and styles, no key). CARTO wants the key on every request under
// basemaps.cartocdn.com: style, tiles, glyphs and sprites.
const CARTO_KEY = import.meta.env.VITE_CARTO_API_KEY;

export function basemap(): Pick<maplibregl.MapOptions, "style" | "transformRequest"> {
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

/** The first label layer, so data layers can go under the place names. */
export function firstLabelLayer(map: maplibregl.Map): string | undefined {
  return map.getStyle().layers.find((l) => l.type === "symbol")?.id;
}
