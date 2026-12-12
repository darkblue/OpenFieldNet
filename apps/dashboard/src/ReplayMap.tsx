import { useRef, useState, useEffect } from "react";
import maplibregl from "maplibre-gl";
type Coordinate = [number, number];
type Geo = {
  lon: number;
  lat: number;
  alt_m: number | null;
  altitude_datum: string | null;
  crs: string;
};
export function ReplayMap({
  path,
  onReady,
  current,
  markers,
  label = "历史二维轨迹",
}: {
  path: Coordinate[];
  onReady?: (map: maplibregl.Map) => void;
  current?: Geo | null;
  markers?: { position: Coordinate; status: string }[];
  label?: string;
}) {
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map>(null);
  const [ready, setReady] = useState(false);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!container.current) return;
    try {
      const instance = new maplibregl.Map({
        container: container.current,
        center: [0, 0],
        zoom: 12,
        canvasContextAttributes: { preserveDrawingBuffer: !!onReady },
        attributionControl: false,
        style: {
          version: 8,
          sources: {
            route: {
              type: "geojson",
              data: { type: "FeatureCollection", features: [] },
            },
            evidence: {
              type: "geojson",
              data: { type: "FeatureCollection", features: [] },
            },
            aircraft: {
              type: "geojson",
              data: { type: "FeatureCollection", features: [] },
            },
          },
          layers: [
            {
              id: "ground",
              type: "background",
              paint: { "background-color": "#e5ece8" },
            },
            {
              id: "route",
              type: "line",
              source: "route",
              paint: { "line-color": "#36786f", "line-width": 3 },
            },
            {
              id: "evidence",
              type: "circle",
              source: "evidence",
              paint: {
                "circle-color": [
                  "match",
                  ["get", "status"],
                  "COVERED",
                  "#2c7565",
                  "DEGRADED",
                  "#b17b27",
                  "OUTAGE",
                  "#ab493b",
                  "#788782",
                ],
                "circle-radius": 8,
                "circle-stroke-width": 2,
                "circle-stroke-color": "#fff",
              },
            },
            {
              id: "aircraft",
              type: "circle",
              source: "aircraft",
              paint: {
                "circle-color": "#bf643e",
                "circle-radius": 7,
                "circle-stroke-width": 2,
                "circle-stroke-color": "#fff",
              },
            },
          ],
        },
      });
      instance.addControl(
        new maplibregl.NavigationControl({ showCompass: false }),
        "top-right",
      );
      instance.addControl(new maplibregl.ScaleControl(), "bottom-left");
      map.current = instance;
      instance.once("load", () => setReady(true));
      const observer = new ResizeObserver(() => instance.resize());
      observer.observe(container.current);
      return () => {
        observer.disconnect();
        map.current = null;
        instance.remove();
      };
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    if (!ready || !map.current) return;
    const instance = map.current;
    const visible = markers?.map((marker) => marker.position) ?? path;
    if (visible.length) {
      const bounds = new maplibregl.LngLatBounds(visible[0], visible[0]);
      visible.forEach((p) => bounds.extend(p));
      instance.fitBounds(bounds, { padding: 46, maxZoom: 16, duration: 0 });
    }
    (instance.getSource("route") as maplibregl.GeoJSONSource).setData({
      type: "FeatureCollection",
      features:
        path.length > 1
          ? [
              {
                type: "Feature",
                properties: {},
                geometry: { type: "LineString", coordinates: path },
              },
            ]
          : [],
    });
    (instance.getSource("evidence") as maplibregl.GeoJSONSource).setData({
      type: "FeatureCollection",
      features: (markers ?? []).map(({ position, status }) => ({
        type: "Feature",
        properties: { status },
        geometry: { type: "Point", coordinates: position },
      })),
    });
  }, [ready, path, markers]);
  useEffect(() => {
    if (!ready || !map.current) return;
    (map.current.getSource("aircraft") as maplibregl.GeoJSONSource).setData({
      type: "FeatureCollection",
      features: current
        ? [
            {
              type: "Feature",
              properties: {},
              geometry: {
                type: "Point",
                coordinates: [current.lon, current.lat],
              },
            },
          ]
        : [],
    });
  }, [ready, current]);
  useEffect(() => {
    if (ready && map.current) onReady?.(map.current);
  }, [ready, onReady]);
  return (
    <div className="flight-map" role="region" aria-label={label}>
      <div ref={container} className="flight-map-surface" />
      {failed && <p>地图渲染不可用，坐标和曲线仍可查看。</p>}
      {!onReady && !path.length && !markers?.length && !failed && (
        <p>当前轨道没有可绘制的 WGS 84 位置。</p>
      )}
    </div>
  );
}
