import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import "@eox/stacinfo";
import { sendMessage } from "@developmentseed/mcp-view";

import { basemap, firstLabelLayer } from "./basemap";
import "./styles.css";

// Mirror DescribeResult / Coverage in tools.py and coverage.py.
interface Gap {
  after: string;
  before: string;
  days: number;
}

interface Area {
  bbox: [number, number, number, number];
  items: number;
  dates: number;
  first: string;
  last: string;
  countries: string[];
  per_day: Record<string, number>;
}

interface Coverage {
  items: number;
  dates: number;
  first: string;
  last: string;
  cadence: string;
  gaps: Gap[];
  per_day: Record<string, number>;
  global_items: number;
  areas: Area[];
  countries: string[];
  capped?: boolean;
}

interface AssetFacts {
  key: string;
  shape?: number[];
  resolution?: number;
  crs?: string;
  data_type?: string;
  unit?: string;
}

export interface DescribeResult {
  message: string;
  catalog?: string;
  collection_id?: string;
  title?: string;
  stac_url?: string;
  collection?: Record<string, unknown>;
  coverage?: Coverage;
  sampled_item?: string;
  data_assets?: AssetFacts[];
  size?: string;
}

// ---- When -----------------------------------------------------------------

interface Bar {
  key: string;
  label: string;
  count: number;
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Items per year, per month of one year, or per day of one month, from the
 *  per-day counts. Every slot in the span is a bar, so an empty one shows as
 *  a gap rather than as nothing. */
function bars(perDay: Record<string, number>, year?: string, month?: string): Bar[] {
  const sum = (prefix: string) =>
    Object.entries(perDay).reduce((n, [day, count]) => (day.startsWith(prefix) ? n + count : n), 0);
  if (year && month) {
    const days = new Date(Date.UTC(Number(year), Number(month), 0)).getUTCDate();
    return Array.from({ length: days }, (_, i) => {
      const key = `${year}-${month}-${String(i + 1).padStart(2, "0")}`;
      return { key, label: String(i + 1), count: perDay[key] ?? 0 };
    });
  }
  if (year) {
    return MONTHS.map((label, i) => {
      const key = `${year}-${String(i + 1).padStart(2, "0")}`;
      return { key, label, count: sum(key) };
    });
  }
  const years = Object.keys(perDay).map((d) => Number(d.slice(0, 4)));
  const first = Math.min(...years);
  return Array.from({ length: Math.max(...years) - first + 1 }, (_, i) => {
    const key = String(first + i);
    return { key, label: key, count: sum(key) };
  });
}

/** One series of columns, so no legend; hover or focus gives the exact count.
 *  A bar with items and an `onPick` is a button that drills into it. */
function BarChart({
  data,
  label,
  onPick,
}: {
  data: Bar[];
  label: string;
  onPick?: (bar: Bar) => void;
}) {
  const [hover, setHover] = useState<Bar | null>(null);
  const max = Math.max(1, ...data.map((b) => b.count));
  const height = 72;
  const slot = Math.max(8, Math.min(32, 560 / data.length));
  const bar = Math.min(24, slot - 2);
  const labelEvery = Math.ceil(data.length / 12);

  return (
    <figure className="year-chart">
      <svg width={data.length * slot} height={height + 18} role="img" aria-label={label}>
        <line className="baseline" x1={0} x2={data.length * slot} y1={height} y2={height} />
        {data.map((b, i) => {
          const h = b.count ? Math.max(2, (b.count / max) * (height - 4)) : 0;
          const x = i * slot + (slot - bar) / 2;
          const r = Math.min(4, h, bar / 2);
          const pickable = Boolean(onPick && b.count);
          return (
            <g
              key={b.key}
              className={pickable ? "pickable" : undefined}
              role={pickable ? "button" : undefined}
              tabIndex={pickable ? 0 : undefined}
              aria-label={`${b.key}: ${b.count} items`}
              onMouseEnter={() => setHover(b)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(b)}
              onBlur={() => setHover(null)}
              onClick={pickable ? () => onPick!(b) : undefined}
              onKeyDown={
                pickable
                  ? (e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        onPick!(b);
                      }
                    }
                  : undefined
              }
            >
              {/* Hit target: the whole slot, taller than the bar. */}
              <rect x={i * slot} y={0} width={slot} height={height} fill="transparent" />
              {h > 0 && (
                <path
                  className="bar"
                  d={`M${x},${height} v${-(h - r)} q0,${-r} ${r},${-r} h${bar - 2 * r} q${r},0 ${r},${r} v${h - r} z`}
                />
              )}
              {i % labelEvery === 0 && (
                <text className="tick" x={i * slot + slot / 2} y={height + 13} textAnchor="middle">
                  {b.label}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      <figcaption className="muted" aria-live="polite">
        {hover
          ? `${hover.key}: ${hover.count} items${onPick && hover.count ? " · click to open" : ""}`
          : onPick
            ? "Hover a bar for its count; click one to open it."
            : "Hover a bar for its count."}
      </figcaption>
    </figure>
  );
}

/** One step of the chart's path: a link back up, or the current level. */
function Crumb({ text, onClick }: { text: string; onClick?: () => void }) {
  return onClick ? (
    <button type="button" className="link" onClick={onClick}>
      {text}
    </button>
  ) : (
    <span aria-current="true">{text}</span>
  );
}

/** Items per year → per month of a picked year → per day of a picked month.
 *  A collection within one year (or month) starts at months (or days). */
function DateChart({ perDay }: { perDay: Record<string, number> }) {
  const days = Object.keys(perDay);
  const years = new Set(days.map((d) => d.slice(0, 4)));
  const months = new Set(days.map((d) => d.slice(0, 7)));
  const onlyYear = years.size === 1 ? [...years][0] : undefined;
  const onlyMonth = months.size === 1 ? [...months][0].slice(5) : undefined;
  const [year, setYear] = useState<string | undefined>(onlyYear);
  const [month, setMonth] = useState<string | undefined>(onlyMonth);

  const level = year && month ? "day" : year ? "month" : "year";
  const data = bars(perDay, year, month);
  const label =
    level === "day"
      ? `Items per day, ${MONTHS[Number(month) - 1]} ${year}`
      : level === "month"
        ? `Items per month, ${year}`
        : `Items per year, ${data[0].key} to ${data[data.length - 1].key}`;
  const pick =
    level === "year"
      ? (b: Bar) => setYear(b.key)
      : level === "month"
        ? (b: Bar) => setMonth(b.key.slice(5))
        : undefined;

  return (
    <>
      <nav className="crumbs" aria-label="Chart level">
        {years.size > 1 && (
          <Crumb
            text="All years"
            onClick={level !== "year" ? () => {
              setYear(undefined);
              setMonth(undefined);
            } : undefined}
          />
        )}
        {year && (
          <Crumb
            text={year}
            onClick={level === "day" && months.size > 1 ? () => setMonth(undefined) : undefined}
          />
        )}
        {month && <Crumb text={MONTHS[Number(month) - 1]} />}
      </nav>
      <BarChart data={data} label={label} onPick={pick} />
    </>
  );
}

/** Whether items per year differ (including empty years in the span); a flat
 *  series is just the cadence, which the sentence above already says. */
function varies(perDay: Record<string, number>): boolean {
  const perYear = bars(perDay);
  if (perYear.length < 2) return Object.keys(perDay).length > 1;
  return new Set(perYear.map((b) => b.count)).size > 1;
}

const span = (first: string, last: string) => (first === last ? first : `${first} → ${last}`);
const placeName = (area: Area) => area.countries.join(", ") || "Open water";

/** Keeps its first (unfiltered) height as a minimum, so filtering the When
 *  section to an area never moves the map up under the cursor. */
function HoldHeight({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const [min, setMin] = useState<number>();
  useEffect(() => {
    if (ref.current) setMin(ref.current.offsetHeight);
  }, []);
  return (
    <div ref={ref} style={{ minHeight: min, display: "flow-root" }}>
      {children}
    </div>
  );
}

/** The collection's dates, or one area's when an area is selected on the map. */
function When({ c, area, onClear }: { c: Coverage; area: Area | null; onClear: () => void }) {
  if (area) {
    return (
      <section className="facts">
        <h3>When</h3>
        <p>
          In <strong>{placeName(area)}</strong>: <strong>{area.dates}</strong>{" "}
          {area.dates === 1 ? "date" : "dates"} ({area.items} items), {span(area.first, area.last)}.{" "}
          <button type="button" className="link" onClick={onClear}>
            Show all areas
          </button>
        </p>
        {/* Keyed by area, so each selection starts at its own top level. */}
        {area.dates > 1 && <DateChart key={area.bbox.join()} perDay={area.per_day} />}
      </section>
    );
  }
  return (
    <section className="facts">
      <h3>When</h3>
      <p>
        <strong>{c.dates}</strong> {c.dates === 1 ? "date" : "dates"} ({c.items} items),{" "}
        {span(c.first, c.last)}, {c.cadence}
        {c.capped && " — scan stopped at the first 10,000 items"}.
      </p>
      {varies(c.per_day) && <DateChart perDay={c.per_day} />}
      {c.gaps.length > 0 && (
        <p className="muted">
          Largest gaps:{" "}
          {c.gaps
            .slice(0, 3)
            .map((g) => `${g.after} → ${g.before} (${g.days} days)`)
            .join("; ")}
        </p>
      )}
    </section>
  );
}

// ---- Where ----------------------------------------------------------------

const MAX_LAT = 85.05;

function areaFeatures(c: Coverage): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: c.areas.map(({ bbox: [w, s, e, n], items }, i) => ({
      type: "Feature",
      properties: { i, items },
      geometry: {
        type: "Polygon",
        coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]],
      },
    })),
  };
}

/** Only the selected area (-1: none), for the highlight layers. */
const isSelected = (selected: number | null) => ["==", ["get", "i"], selected ?? -1] as maplibregl.FilterSpecification;

function AreaMap({
  c,
  selected,
  onSelect,
}: {
  c: Coverage;
  selected: number | null;
  onSelect: (i: number | null) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  // The latest selection and handler, for map callbacks set up once.
  const selectedRef = useRef(selected);
  selectedRef.current = selected;
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const [hover, setHover] = useState<number | null>(null);

  useEffect(() => {
    if (!ref.current) return;
    const map = new maplibregl.Map({ container: ref.current, ...basemap(), center: [0, 20], zoom: 0.5 });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }));
    map.on("load", () => {
      map.addSource("areas", { type: "geojson", data: areaFeatures(c) });
      const below = firstLabelLayer(map);
      map.addLayer(
        { id: "areas-fill", type: "fill", source: "areas", paint: { "fill-color": "#2a78d6", "fill-opacity": 0.18 } },
        below,
      );
      map.addLayer(
        { id: "areas-line", type: "line", source: "areas", paint: { "line-color": "#2a78d6", "line-width": 2 } },
        below,
      );
      map.addLayer(
        {
          id: "selected-fill",
          type: "fill",
          source: "areas",
          filter: isSelected(selectedRef.current),
          paint: { "fill-color": "#2a78d6", "fill-opacity": 0.45 },
        },
        below,
      );
      map.addLayer(
        {
          id: "selected-line",
          type: "line",
          source: "areas",
          filter: isSelected(selectedRef.current),
          paint: { "line-color": "#1c5aa3", "line-width": 3.5 },
        },
        below,
      );
      mapRef.current = map;
    });
    map.on("mousemove", "areas-fill", (e) => {
      map.getCanvas().style.cursor = "pointer";
      setHover(Number(e.features?.[0]?.properties?.i));
    });
    map.on("mouseleave", "areas-fill", () => {
      map.getCanvas().style.cursor = "";
      setHover(null);
    });
    // A click filters the When section to the area. It only ever selects, so
    // a double-click (MapLibre's zoom) leaves the area selected; "Clear
    // selection" undoes it.
    map.on("click", "areas-fill", (e) => {
      const i = Number(e.features?.[0]?.properties?.i);
      if (c.areas[i]) onSelectRef.current(i);
    });

    const boxes = c.areas.map((a) => a.bbox);
    map.fitBounds(
      [
        Math.min(...boxes.map((b) => b[0])),
        Math.max(-MAX_LAT, Math.min(...boxes.map((b) => b[1]))),
        Math.max(...boxes.map((b) => b[2])),
        Math.min(MAX_LAT, Math.max(...boxes.map((b) => b[3]))),
      ],
      { padding: 24, duration: 0, maxZoom: 9 },
    );
    return () => {
      mapRef.current = null;
      map.remove();
    };
  }, [c]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;
    map.setFilter("selected-fill", isSelected(selected));
    map.setFilter("selected-line", isSelected(selected));
  }, [selected]);

  const area = hover !== null ? c.areas[hover] : null;
  return (
    <>
      <div className="area-map" ref={ref} />
      <div className="muted" aria-live="polite">
        {area
          ? `${placeName(area)}: ${area.items} items on ${area.dates} dates, ${span(area.first, area.last)}. ` +
            (hover === selected ? "Selected." : "Click to filter the dates to it.")
          : "Hover an area for its countries and dates; click one to filter the dates to it."}
      </div>
    </>
  );
}

function Where({
  data,
  c,
  selected,
  onSelect,
}: {
  data: DescribeResult;
  c: Coverage;
  selected: number | null;
  onSelect: (i: number | null) => void;
}) {
  const area = selected !== null ? c.areas[selected] : null;
  // Listing items is the model's next step, so it goes through the chat.
  const listItems = (a: Area) =>
    sendMessage(
      `List the items of ${data.collection_id} (catalog: ${data.catalog}) in ${a.countries.join(", ") || "this area"}, ` +
        `bbox [${a.bbox.map((v) => v.toFixed(2)).join(", ")}].`,
    );
  return (
    <section className="facts">
      <h3>Where</h3>
      <p>
        {c.global_items > 0 && <>{c.global_items} items cover the whole globe. </>}
        {c.areas.length > 0 && (
          <>
            <strong>{c.areas.length}</strong> {c.areas.length === 1 ? "area" : "areas"} touching{" "}
            {c.countries.length} {c.countries.length === 1 ? "country" : "countries"}:{" "}
            {c.countries.slice(0, 12).join(", ")}
            {c.countries.length > 12 && `, and ${c.countries.length - 12} more`}.
          </>
        )}
      </p>
      {c.areas.length > 0 && <AreaMap c={c} selected={selected} onSelect={onSelect} />}
      {area && (
        <p>
          Selected: <strong>{placeName(area)}</strong>.{" "}
          <button type="button" onClick={() => listItems(area)}>
            List these items in the chat
          </button>{" "}
          <button type="button" onClick={() => onSelect(null)}>
            Clear selection
          </button>
        </p>
      )}
    </section>
  );
}

// ---- Files and the STAC record --------------------------------------------

function Files({ data }: { data: DescribeResult }) {
  const assets = data.data_assets ?? [];
  if (!assets.length) return null;
  return (
    <details className="facts">
      <summary>Files</summary>
      <table>
        <caption className="muted">Data assets on {data.sampled_item}</caption>
        <thead>
          <tr>
            <th>Asset</th>
            <th>Grid</th>
            <th>Pixel</th>
            <th>Type</th>
            <th>Unit</th>
          </tr>
        </thead>
        <tbody>
          {assets.map((a) => (
            <tr key={a.key}>
              <td>{a.key}</td>
              <td>{a.shape?.join(" × ") ?? "—"}</td>
              <td>{a.resolution != null ? `${a.resolution.toPrecision(3)} ${a.crs ?? ""}` : "—"}</td>
              <td>{a.data_type ?? "—"}</td>
              <td>{a.unit ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted">{data.size}</p>
    </details>
  );
}

// Which STAC fields eox-stacinfo shows, per section. Its defaults are empty.
const SECTIONS = {
  header: [],
  tags: ["keywords"],
  body: ["license", "providers"],
  featured: ["description", "item_assets", "renders"],
  footer: ["sci:citation"],
};

/** A local URL for the record that the view's sandbox lets it fetch: a
 *  blob: URL, else a data: URL. Says which were blocked, so a host that
 *  allows neither is visible on the page rather than an empty card. */
async function localUrl(record: Record<string, unknown>): Promise<{ url?: string; note?: string }> {
  const json = JSON.stringify(record);
  const blobUrl = URL.createObjectURL(new Blob([json], { type: "application/json" }));
  try {
    await (await fetch(blobUrl)).json();
    return { url: blobUrl };
  } catch {
    URL.revokeObjectURL(blobUrl);
  }
  const dataUrl = `data:application/json;charset=utf-8,${encodeURIComponent(json)}`;
  try {
    await (await fetch(dataUrl)).json();
    return { url: dataUrl, note: "blob: URLs are blocked here; the record was passed as a data: URL." };
  } catch {
    return { note: "This host blocks blob: and data: URLs, so the STAC record could not be shown." };
  }
}

/** eox-stacinfo, created imperatively: React 18 sets attributes, not the
 *  array properties the sections need. It reads the record the tool already
 *  fetched, through a local URL, so the view contacts no STAC host. */
function StacInfo({ record }: { record: Record<string, unknown> }) {
  const ref = useRef<HTMLDivElement>(null);
  const [note, setNote] = useState<string>();
  useEffect(() => {
    let cancelled = false;
    let made: string | undefined;
    localUrl(record).then(({ url, note }) => {
      if (url?.startsWith("blob:")) made = url;
      if (cancelled) {
        if (made) URL.revokeObjectURL(made);
        return;
      }
      setNote(note);
      if (!url || !ref.current) return;
      const element = document.createElement("eox-stacinfo");
      Object.assign(element, SECTIONS);
      element.setAttribute("for", url);
      ref.current.replaceChildren(element);
    });
    return () => {
      cancelled = true;
      if (made) URL.revokeObjectURL(made);
    };
  }, [record]);
  return (
    <>
      {note && (
        <p className="status failed facts" role="alert">
          {note}
        </p>
      )}
      <div ref={ref} className="stacinfo" />
    </>
  );
}

/** A describe result: When, Where, Files and the STAC record. Shared by the
 *  describe view and the picker, which opens it for a picked card. */
export function DescribePanel({ data }: { data: DescribeResult }) {
  // The map area the When section is filtered to, if any.
  const [selected, setSelected] = useState<number | null>(null);
  if (!data.stac_url) return <div className="caption">{data.message}</div>;
  const c = data.coverage;
  const area = c && selected !== null ? (c.areas[selected] ?? null) : null;
  return (
    <>
      <h2 className="title">{data.title}</h2>
      {c && c.items > 0 ? (
        <>
          <HoldHeight>
            <When c={c} area={area} onClear={() => setSelected(null)} />
          </HoldHeight>
          <Where data={data} c={c} selected={selected} onSelect={setSelected} />
        </>
      ) : (
        <p className="facts">No dated items found.</p>
      )}
      <Files data={data} />
      {data.collection && <StacInfo record={data.collection} />}
    </>
  );
}
