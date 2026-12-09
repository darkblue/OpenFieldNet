import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { age, Device, names } from "./feed";

function terrain() {
  const features: GeoJSON.Feature<GeoJSON.LineString>[] = [];
  for (const [x, y, angle] of [
    [-0.012, 0.002, 1.1],
    [0.012, 0.007, 2.2],
    [0.004, -0.011, 3.1],
  ]) {
    for (let n = 1; n <= 32; n++) {
      const ring = Array.from({ length: 121 }, (_, i) => {
        const a = (i * Math.PI) / 60,
          r =
            n *
            0.00037 *
            (1 +
              0.14 * Math.sin(3 * a + angle) +
              0.08 * Math.cos(2 * a - angle));
        return [x + r * Math.cos(a) * 1.21, y + r * Math.sin(a) * 0.85];
      });
      features.push({
        type: "Feature",
        properties: { index: n },
        geometry: { type: "LineString", coordinates: ring },
      });
    }
  }
  return { type: "FeatureCollection" as const, features };
}
export function FieldMap({
  devices,
  selected,
  onSelect,
  now,
  limit,
}: {
  devices: Device[];
  selected: string;
  onSelect: (id: string) => void;
  now: number;
  limit: number;
}) {
  const el = useRef<HTMLDivElement>(null),
    map = useRef<maplibregl.Map | null>(null);
  const markers = useRef(new Map<string, maplibregl.Marker>());
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!el.current) return;
    try {
      const m = new maplibregl.Map({
        container: el.current,
        attributionControl: false,
        center: [0, 0],
        zoom: 15.75,
        minZoom: 13,
        maxZoom: 19,
        style: {
          version: 8,
          sources: { contours: { type: "geojson", data: terrain() } },
          layers: [
            {
              id: "base",
              type: "background",
              paint: { "background-color": "#e8eddf" },
            },
            {
              id: "contours",
              type: "line",
              source: "contours",
              paint: {
                "line-color": "#9aa889",
                "line-opacity": 0.65,
                "line-width": [
                  "case",
                  ["==", ["%", ["get", "index"], 5], 0],
                  1.4,
                  0.65,
                ],
              },
            },
          ],
        },
      });
      map.current = m;
      m.addControl(
        new maplibregl.NavigationControl({ showCompass: false }),
        "top-right",
      );
      m.addControl(
        new maplibregl.ScaleControl({ unit: "metric" }),
        "bottom-left",
      );
      const observer = new ResizeObserver(() => m.resize());
      observer.observe(el.current);
      m.fitBounds(
        [
          [-0.0072, -0.0045],
          [0.0072, 0.0045],
        ],
        { padding: 44, duration: 0 },
      );
      return () => {
        observer.disconnect();
        markers.current.clear();
        map.current = null;
        m.remove();
      };
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    const active = new Set<string>();
    for (const d of devices) {
      if (!d.position_valid || !d.position) continue;
      active.add(d.device_id);
      let marker = markers.current.get(d.device_id);
      if (!marker) {
        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("aria-label", names[d.kind] + " " + d.device_id);
        button.addEventListener("click", () => onSelect(d.device_id));
        const symbol = document.createElement("i"),
          label = document.createElement("span");
        label.textContent = d.device_id;
        button.append(symbol, label);
        marker = new maplibregl.Marker({ element: button })
          .setLngLat([0, 0])
          .addTo(m);
        markers.current.set(d.device_id, marker);
      }
      const a = age(d, now);
      marker.getElement().className = [
        "pin",
        d.kind,
        d.device_id === selected ? "selected" : "",
        a === null || a > limit ? "expired" : "",
      ].join(" ");
      marker.setLngLat([d.position.longitude_deg, d.position.latitude_deg]);
    }
    for (const [id, marker] of markers.current)
      if (!active.has(id)) {
        marker.remove();
        markers.current.delete(id);
      }
  }, [devices, selected, onSelect, now, limit]);
  return (
    <div className="mapwrap">
      <div className="map" ref={el} />
      {failed && (
        <div className="maperror">WebGL 无法启动，请通过设备列表查看位置。</div>
      )}
      <div className="map-key">
        <span className="dot air" />
        无人机 <span className="dot fixed" />
        固定站 <span className="dot mobile" />
        移动站
      </div>
    </div>
  );
}
