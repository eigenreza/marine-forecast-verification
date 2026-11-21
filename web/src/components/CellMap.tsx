import {
  type GeoJSONSource,
  Map as MlMap,
  type MapLayerMouseEvent,
  type MapMouseEvent,
  NavigationControl,
  ScaleControl,
  setWorkerUrl,
} from "maplibre-gl";
// MapLibre finds its worker next to its own module at run time, which a bundle
// breaks; importing the worker as an asset URL makes Vite ship it as a file.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import "maplibre-gl/dist/maplibre-gl.css";
import { useEffect, useRef } from "react";
import { DATA } from "../lib/data";

// One data layer at a time on a pale, low-contrast basemap (OpenFreeMap vector
// tiles, OpenStreetMap data), zoom limited to the area.

setWorkerUrl(workerUrl);

const STYLE = "https://tiles.openfreemap.org/styles/positron";
// Wide in longitude: a wide window showing 56 to 71 N spans about 70 degrees of
// longitude, and the bounds must not force the map to zoom in.
const BOUNDS: [[number, number], [number, number]] = [
  [-35, 50],
  [55, 76],
];
const HALF = 0.125;
const AREA: [[number, number], [number, number]] = [
  [0, 56],
  [20, 71],
];

export interface CellFeature {
  index: number;
  lat: number;
  lon: number;
  color: string;
}

function cellsGeoJSON(cells: CellFeature[]) {
  return {
    type: "FeatureCollection" as const,
    features: cells.map((c) => ({
      type: "Feature" as const,
      id: c.index,
      properties: { index: c.index, color: c.color },
      geometry: {
        type: "Polygon" as const,
        coordinates: [
          [
            [c.lon - HALF, c.lat - HALF],
            [c.lon + HALF, c.lat - HALF],
            [c.lon + HALF, c.lat + HALF],
            [c.lon - HALF, c.lat + HALF],
            [c.lon - HALF, c.lat - HALF],
          ],
        ],
      },
    })),
  };
}

function paleBasemap(map: MlMap) {
  for (const layer of map.getStyle().layers ?? []) {
    if (layer.type === "background") map.setPaintProperty(layer.id, "background-color", "#EFEDEA");
    if (layer.id.startsWith("water") && layer.type === "fill") map.setPaintProperty(layer.id, "fill-color", "#F7FAFC");
    if (layer.type === "symbol" && /poi|housenum|transport/.test(layer.id)) map.setLayoutProperty(layer.id, "visibility", "none");
  }
}

export function CellMap({
  cells,
  label,
  onClick,
  onClickMap,
  outlines = true,
  height = 520,
  fitTo,
}: {
  cells: CellFeature[];
  label: string;
  onClick?: (index: number) => void;
  onClickMap?: (lat: number, lon: number) => void;
  outlines?: boolean;
  height?: number;
  fitTo?: [number, number] | null;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<MlMap | null>(null);
  const ready = useRef(false);
  const clickRef = useRef(onClick);
  clickRef.current = onClick;
  const mapClickRef = useRef(onClickMap);
  mapClickRef.current = onClickMap;
  const cellsRef = useRef(cells);
  cellsRef.current = cells;

  useEffect(() => {
    if (!box.current) return;
    const m = new MlMap({
      container: box.current,
      style: STYLE,
      bounds: AREA,
      maxBounds: BOUNDS,
      minZoom: 3,
      maxZoom: 9,
      attributionControl: { compact: true },
      dragRotate: false,
      pitchWithRotate: false,
    });
    m.touchZoomRotate.disableRotation();
    m.addControl(new ScaleControl({ unit: "metric" }), "bottom-left");
    m.addControl(new NavigationControl({ showCompass: false }), "top-right");
    // Keep the whole area in view while the page settles, until the visitor
    // moves the map themselves.
    let userMoved = false;
    const fit = () => !userMoved && m.fitBounds(AREA, { padding: 8, duration: 0 });
    m.on("dragstart", () => (userMoved = true));
    m.on("zoomstart", (e) => {
      if ((e as { originalEvent?: unknown }).originalEvent) userMoved = true;
    });
    m.on("resize", fit);
    m.on("load", () => {
      m.resize();
      fit();
      paleBasemap(m);
      m.addSource("cells", { type: "geojson", data: cellsGeoJSON(cellsRef.current) });
      m.addLayer({
        id: "cells",
        type: "fill",
        source: "cells",
        paint: { "fill-color": ["get", "color"], "fill-opacity": 0.9 },
      });
      if (outlines) {
        m.addSource("areas", { type: "geojson", data: `${DATA}/demo/named_areas.geojson` });
        m.addLayer({
          id: "fairways",
          type: "line",
          source: "areas",
          filter: ["==", ["get", "kind"], "main fairway"],
          paint: { "line-color": "#57534E", "line-width": 0.8, "line-dasharray": [3, 2] },
        });
        m.addLayer({
          id: "wind-areas",
          type: "line",
          source: "areas",
          filter: ["==", ["get", "kind"], "offshore wind area"],
          paint: { "line-color": "#1C1C1A", "line-width": 1.4 },
        });
        m.addLayer({
          id: "wind-labels",
          type: "symbol",
          source: "areas",
          filter: ["==", ["get", "kind"], "offshore wind area"],
          layout: { "text-field": ["get", "name"], "text-size": 12, "text-offset": [0, 1.2], "text-font": ["Noto Sans Regular"] },
          paint: { "text-color": "#1C1C1A", "text-halo-color": "#FAFAF9", "text-halo-width": 1.5 },
        });
      }
      m.on("click", "cells", (e: MapLayerMouseEvent) => {
        const f = e.features?.[0];
        if (f && clickRef.current) clickRef.current(Number(f.properties?.index));
      });
      m.on("click", (e: MapMouseEvent) => mapClickRef.current?.(e.lngLat.lat, e.lngLat.lng));
      m.on("mouseenter", "cells", () => (m.getCanvas().style.cursor = "pointer"));
      m.on("mouseleave", "cells", () => (m.getCanvas().style.cursor = ""));
      ready.current = true;
    });
    map.current = m;
    return () => {
      ready.current = false;
      m.remove();
    };
  }, [outlines]);

  useEffect(() => {
    const m = map.current;
    if (!m || !ready.current) return;
    (m.getSource("cells") as GeoJSONSource | undefined)?.setData(cellsGeoJSON(cells));
  }, [cells]);

  useEffect(() => {
    if (fitTo && map.current) map.current.flyTo({ center: fitTo, zoom: 6, duration: 0 });
  }, [fitTo]);

  return (
    <div className="map-wrap">
      <p className="sr-only">{label}</p>
      <div ref={box} className="map" style={{ height }} />
    </div>
  );
}
