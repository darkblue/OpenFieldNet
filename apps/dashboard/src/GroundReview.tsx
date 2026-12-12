import { useState, useRef, useEffect, useMemo } from "react";
import maplibregl from "maplibre-gl";
import { Meta, useArchive } from "./OfflineReview";
import {
  ClockHistory,
  ClockSample,
  TimeReference,
  Reference,
} from "./ClockEvidence";
import { ReplayMap } from "./ReplayMap";

const api = "/api/v1/review/ground";
type Sample = {
  t: number;
  i: number;
  segment: number;
  flags: string[];
  valid?: boolean;
  clock?: ClockSample;
  quality?: string;
  reference?: Reference;
  lon?: number;
  lat?: number;
  heading_deg?: number;
  note?: string;
  [metric: string]: unknown;
};
export type GroundMeta = {
  session: string;
  series_id?: string;
  part: number;
  epoch: number;
  topic?: string;
  firmware?: string;
  mounting?: string;
  converter?: string;
  log_sha256?: string;
  config_sha256?: string;
  experiment: string;
  environment: string;
  source: string;
  hardware: string;
  basis: string;
  kind: string;
  evidence_scope?: string;
  altitude_reference: string;
  vertical_datum: string;
  network_unit: string;
  receiver_unit: string;
  clock_quality: string;
  gap_s: number;
  band?: string;
  gnss_id?: string;
  receiver_id?: string;
  observation_height_m?: number;
};
type Stats = Record<string, number>;
type Detail = {
  meta: GroundMeta;
  points: Sample[];
  stats: Record<string, Stats>;
  samples: number;
  anomalies: number;
  distance_m: number;
  duration_s: number | null;
  stopped_s: number;
  valid_positions: number;
  sha256: string;
  plan?: {
    format: string;
    sha256: string;
    references: {
      index: number;
      position: {
        lon: number;
        lat: number;
        alt_m: number;
        altitude_datum: string;
      } | null;
    }[];
  };
};
const fmt = (n: unknown) => (typeof n === "number" ? +n.toFixed(3) : "—");
const palette = [
  "#094f54",
  "#785ca9",
  "#aa532f",
  "#2478ba",
  "#b65b91",
  "#747a26",
];
const empty: [number, number][] = [];
const layers = ["轨迹", "事件", "方向", "时间", "计划参考"];
function at(points: Sample[], time: number) {
  let low = 0,
    high = points.length;
  while (low < high) {
    const mid = (low + high) >>> 1;
    if (points[mid].t <= time) low = mid + 1;
    else high = mid;
  }
  return points[low - 1];
}
const point = (p: Sample): [number, number] => [p.lon!, p.lat!];
const colorModes: Record<string, string> = {
  ground_mps: "地面速度 · m/s",
  altitude_m: "高度 · m",
  heading_deg: "航向 · °",
  fix: "GNSS 定位",
  network_status: "网络记录",
  flags: "异常与停留",
};
const grey = "#859592",
  red = "#bb3e35",
  green = "#087765";
export function color(p: Sample, mode: string, stats: Stats) {
  const v = p[mode];
  if (mode === "flags")
    return p.flags.includes("STOP") ? "#996311" : p.flags.length ? red : green;
  if (mode === "fix") {
    if (p.quality === "DEGRADED") return "#b77921";
    if (["NO_FIX", "INVALID"].includes(p.quality ?? "")) return red;
    return p.quality === "FIX_RECORDED" ? green : grey;
  }
  if (v == null || v === "UNKNOWN") return grey;
  if (mode === "network_status") return v === "CONNECTED" ? green : red;

  const f =
    typeof v === "number"
      ? (v - stats.minimum) / (stats.maximum - stats.minimum || 1)
      : 0;
  return (
    "rgb(" +
    [27 + 210 * f, 98 + 15 * f, 177 - 142 * f].map(Math.round).join(",") +
    ")"
  );
}
async function post(path: string, file?: File) {
  const r = await fetch(api + path, { method: "POST", body: file });
  if (!r.ok) throw Error((await r.json()).detail ?? r.status);
  return r.json();
}
export function GroundImport({
  select,
  logs,
}: {
  select: (id: string) => void;
  logs: Meta[];
}) {
  const [status, set] = useState("");
  const [topics, showTopics] = useState<
    { topic: string; epoch: number; count: number }[]
  >([]);
  const [fileId, chooseFile] = useState("");
  async function listTopics(key: string) {
    chooseFile(key);
    showTopics([]);
    if (!key) return;
    try {
      const response = await fetch(api + "/logs/" + key + "/topics");
      if (!response.ok) throw Error();
      const items = await response.json();
      showTopics(items);
      set(items.length ? "" : "没有支持的历史主题");
    } catch {
      set("无法读取主题");
    }
  }
  async function upload(batch: File[]) {
    if (!batch.length) return;
    if (batch.length > 256) {
      set("最多 256 个分卷");
      return;
    }
    let first = "",
      count = 0,
      duplicates = 0;
    try {
      for (const file of batch) {
        if (file.size > 8388608) throw Error("超过 8 MiB");
        const result = await post("", file);
        if (!first) first = result.session;
        if (result.duplicate) duplicates++;
        set("已处理 " + ++count + " / " + batch.length);
      }
      set("已读取 " + count + " 份，已有 " + duplicates + " 份");
    } catch (err) {
      set("第 " + (count + 1) + " 份失败 · " + String(err));
    }
    if (first) select(first);
  }
  async function load(path: string, file?: File) {
    set("正在读取…");
    try {
      const result = await post(path, file);
      select((Array.isArray(result) ? result[0] : result).session);
      set(result.duplicate ? "重复原件 · 已打开既有会话" : "已载入离线记录");
    } catch (e) {
      set("无法归档 · " + String(e));
    }
  }
  return (
    <details className="ground-import">
      <summary>Ground Test Review · 导入地面试验</summary>
      <div className="research-actions">
        <button onClick={() => load("/examples")}>载入两组合成轨迹</button>
        <label>
          地面记录 JSON{" "}
          <input
            type="file"
            accept=".json"
            multiple
            onChange={(e) => {
              upload(
                Array.from(e.target.files ?? []).filter(
                  (f) => f.name !== "index.json",
                ),
              );
              e.target.value = "";
            }}
          />
        </label>
        {logs.length > 0 && (
          <select
            aria-label="选择归档日志"
            value={fileId}
            onChange={(e) => listTopics(e.target.value)}
          >
            <option disabled value="">
              选择归档日志
            </option>
            {logs.map((l) => (
              <option key={l.log_id} value={l.log_id}>
                {l.vehicle_id} · {l.format} · {l.source_id}
              </option>
            ))}
          </select>
        )}
        {topics.length > 0 && (
          <select
            aria-label="提取独立主题"
            value=""
            onChange={(e) => {
              const item = topics[Number(e.target.value)];
              load(
                "/logs/" +
                  fileId +
                  "?topic=" +
                  encodeURIComponent(item.topic) +
                  "&epoch=" +
                  item.epoch,
              );
            }}
          >
            <option value="" disabled>
              提取独立主题
            </option>
            {topics.map((item, i) => (
              <option key={i} value={i}>
                {item.topic} · 时段 {item.epoch + 1} · {item.count} 条
              </option>
            ))}
          </select>
        )}
        <span role="status">{status}</span>
      </div>
    </details>
  );
}

function GroundMap({
  runs,
  mode,
  visible,
  cursor,
  seek,
}: {
  runs: Detail[];
  mode: string;
  visible: string[];
  cursor: number;
  seek: (t: number) => void;
}) {
  const [map, ready] = useState<maplibregl.Map>();
  const run = runs[0],
    click = useRef(seek);
  click.current = seek;
  useEffect(() => {
    if (!map) return;
    const coordinates = runs.flatMap((d) =>
      d.points.filter((p) => p.valid).map(point),
    );
    if (coordinates.length) {
      const bounds = new maplibregl.LngLatBounds(
        coordinates[0],
        coordinates[0],
      );
      coordinates.forEach((c) => bounds.extend(c));
      map.fitBounds(bounds, { duration: 0, maxZoom: 17, padding: 48 });
    }
  }, [map, runs]);
  useEffect(() => {
    if (!map) return;
    const lines: GeoJSON.Feature<GeoJSON.LineString>[] = [],
      dots: GeoJSON.Feature<GeoJSON.Point>[] = [];
    const tags: maplibregl.Marker[] = [];
    const show = (name: string) => visible.includes(name);
    runs.forEach((d, n) =>
      d.points.forEach((p, i, a) => {
        if (!p.valid) return;
        const prev = a[i - 1],
          xy = point(p),
          tone = n ? palette[n] : color(p, mode, d.stats[mode]);
        if (show("轨迹") && prev?.valid && p.segment === prev.segment)
          lines.push({
            type: "Feature",
            properties: { color: tone },
            geometry: { type: "LineString", coordinates: [point(prev), xy] },
          });
        if (n) return;
        const flagged = show("事件") && p.flags.length > 0;
        dots.push({
          type: "Feature",
          geometry: { type: "Point", coordinates: xy },
          properties: {
            t: p.t,
            r: flagged ? 6 : 3,
            color: flagged ? red : tone,
          },
        });
        const interval = Math.max(1, Math.ceil(a.length / 9));
        if ((flagged || i % interval === 0) && tags.length < 48) {
          const el = document.createElement("div");
          el.className = "ground-tag";
          el.dataset.seconds = String(p.t);
          el.dataset.tone = tone;
          if (flagged) el.textContent = p.flags.join(" · ");
          if (show("时间") && i % interval === 0)
            el.append(" " + fmt(p.t) + "s");
          if (show("方向") && p.heading_deg != null && i % interval === 0) {
            const arrow = document.createElement("b");
            arrow.textContent = "↑";
            arrow.style.transform = "rotate(" + p.heading_deg + "deg)";
            el.append(arrow);
          }
          if (el.textContent)
            tags.push(
              new maplibregl.Marker({ element: el, offset: [0, -17] })
                .setLngLat(xy)
                .addTo(map),
            );
        }
      }),
    );
    if (show("计划参考"))
      run.plan?.references.forEach(({ position: p }, i, a) => {
        const prev = a[i - 1]?.position;
        if (p && prev)
          lines.push({
            type: "Feature",
            properties: { color: "#80598a" },
            geometry: {
              type: "LineString",
              coordinates: [
                [prev.lon, prev.lat],
                [p.lon, p.lat],
              ],
            },
          });
      });
    for (const [id, features] of [
      ["history-lines", lines],
      ["history-events", dots],
    ] as const) {
      map.addSource(id, {
        type: "geojson",
        data: { type: "FeatureCollection", features },
      });
    }
    map.addLayer(
      {
        id: "history-lines",
        source: "history-lines",
        type: "line",
        paint: { "line-color": ["get", "color"], "line-width": 4 },
      },
      "aircraft",
    );
    map.addLayer(
      {
        id: "history-events",
        source: "history-events",
        type: "circle",
        paint: {
          "circle-color": ["get", "color"],
          "circle-radius": ["get", "r"],
          "circle-stroke-width": 1,
          "circle-stroke-color": "#fff",
        },
      },
      "aircraft",
    );
    const choose = (e: maplibregl.MapLayerMouseEvent) => {
      const t = e.features?.[0].properties?.t;
      if (typeof t === "number") click.current(t);
    };
    map.on("click", "history-events", choose);
    return () => {
      tags.forEach((m) => m.remove());
      map.off("click", "history-events", choose);
      for (const name of ["history-lines", "history-events"])
        if (map.getLayer(name)) {
          map.removeLayer(name);
          map.removeSource(name);
        }
    };
  }, [map, runs, visible, mode, run]);
  const p = at(run.points, cursor);
  const next = p && run.points.find((s) => s.t > cursor);
  const located = p?.valid && (p.t === cursor || next?.segment === p.segment);
  return (
    <ReplayMap
      path={empty}
      onReady={ready}
      label="地面历史轨迹"
      current={
        located
          ? {
              lon: p.lon!,
              lat: p.lat!,
              alt_m: null,
              altitude_datum: null,
              crs: "EPSG:4326",
            }
          : null
      }
    />
  );
}

function Curve({
  run,
  name,
  label,
  cursor,
  seek,
}: {
  run: Detail;
  name: string;
  label: string;
  cursor: number;
  seek: (t: number) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null),
    start = run.points[0].t,
    span = run.points.at(-1)!.t - start || 1;
  const { minimum: lo, maximum: hi } = run.stats[name];
  useEffect(() => {
    const c = canvas.current?.getContext("2d");
    if (!c) return;
    c.fillStyle = "#f2f6f4";
    c.fillRect(0, 0, 1000, 92);
    c.fillStyle = "#214944";
    c.font = "15px sans-serif";
    c.fillText(
      (run.meta.basis === "unknown" ? "原件序号 · " : "") +
        label +
        "   " +
        fmt(lo) +
        " – " +
        fmt(hi),
      10,
      17,
    );
    c.strokeStyle = "#0d8071";
    c.lineWidth = 2;
    c.beginPath();
    let prior: Sample | undefined;
    for (const p of run.points) {
      const v = p[name];
      if (typeof v !== "number") {
        prior = undefined;
        continue;
      }
      const x = (1000 * (p.t - start)) / span,
        y = 82 - (54 * (v - lo)) / (hi - lo || 1);
      if (prior?.time_segment === p.time_segment && prior !== undefined)
        c.lineTo(x, y);
      else c.moveTo(x, y);
      c.fillRect(x, y, 2, 2);
      prior = p;
    }
    c.stroke();
    c.fillStyle = red;
    c.fillRect((1000 * (cursor - start)) / span, 0, 2, 92);
  }, [run, name, cursor, start, span, lo, hi, label]);
  return (
    <canvas
      width="1000"
      height="92"
      aria-label={label}
      ref={canvas}
      onClick={(e) =>
        seek(
          start + (span * e.nativeEvent.offsetX) / e.currentTarget.clientWidth,
        )
      }
    />
  );
}

function snapshot(group: Detail[], metric: string, mode: string) {
  const canvases = document.querySelectorAll<HTMLCanvasElement>(
    ".ground-review canvas",
  );
  const output = document.createElement("canvas");
  output.width = 1000;
  output.height = Array.from(canvases).reduce(
    (h, c) => h + Math.round((1000 * c.height) / c.width),
    120 + group.length * 36,
  );
  const ctx = output.getContext("2d")!;
  ctx.fillStyle = "#f8fbfa";
  ctx.fillRect(0, 0, output.width, output.height);
  ctx.fillStyle = "#174741";
  ctx.font = "bold 18px sans-serif";
  ctx.fillText(
    "OpenFieldNet  /  REPLAY   ·   " +
      group[0].meta.kind +
      "   ·   " +
      colorModes[mode],
    16,
    26,
    960,
  );
  ctx.font = "14px monospace";
  ctx.fillText(
    "WGS 84   " +
      group[0].meta.session +
      "   " +
      group[0].meta.basis +
      "   " +
      unit(group[0].meta, mode),
    16,
    49,
    960,
  );
  let y = 62;
  canvases.forEach((c) => {
    const h = Math.round((1000 * c.height) / c.width);
    ctx.drawImage(c, 0, y, 1000, h);
    y += h;
  });
  ctx.font = "bold 15px sans-serif";
  ctx.fillText(metric + "   /   per-session statistics", 16, y + 25);
  ctx.font = "14px monospace";
  group.forEach(({ meta, stats }, i) => {
    const s = stats[metric];
    ctx.fillStyle = palette[i];
    ctx.fillText(
      [
        meta.hardware,
        meta.session.slice(-6),
        unit(meta, metric),
        "n=" + s.count,
        "mean=" + fmt(s.mean),
        "p5=" + fmt(s.p5),
        "p95=" + fmt(s.p95),
        "missing=" + fmt(100 * s.missing_ratio) + "%",
      ].join("  "),
      16,
      y + 54 + 36 * i,
      954,
    );
  });
  const link = document.createElement("a");
  link.download = "historical-review.png";
  link.href = output.toDataURL();
  link.click();
}

function unit(m: GroundMeta, key: string) {
  if (key === "network_rssi") return m.network_unit;
  if (key === "receiver_rssi") return m.receiver_unit;
  if (key === "altitude_m")
    return "m " + m.altitude_reference + " / " + m.vertical_datum;
  return (
    (
      {
        ground_mps: "m/s",
        air_mps: "m/s",
        cn0_dbhz: "dB-Hz",
        snr_db: "dB",
        lq_pct: "%",
        rtt_ms: "ms",
        aoi_ms: "ms",
        cpu_pct: "%",
        temperature_c: "°C",
      } as Record<string, string>
    )[key] ?? ""
  );
}
const files = [
  "evidence.zip",
  "trajectory.geojson",
  "trajectory.kml",
  "trajectory.kmz",
  "trajectory.gpx",
  "motion.csv",
  "gnss-diagnostics.csv",
  "receiver-diagnostics.csv",
  "communication-statistics.csv",
  "resource-statistics.csv",
  "navigation-summary.csv",
  "experiment.json",
  "statistics.json",
  "source-index.json",
  "clock-evidence.json",
  "events.json",
  "time-anchors.json",
  "video-index.json",
];
const columns = [
  "count",
  "mean",
  "median",
  "minimum",
  "maximum",
  "p5",
  "p95",
  "stddev",
  "valid_ratio",
  "missing_ratio",
];
export function GroundReview({
  id,
  runs,
  operator,
  seek,
  cursor,
  select,
}: {
  id: string;
  runs: GroundMeta[];
  operator: boolean;
  cursor: number;
  seek: (t: number) => void;
  select: (id: string) => void;
}) {
  const url = api + "/" + id;
  const { data: d, error, reload } = useArchive<Detail>(url);
  const [mode, setMode] = useState("ground_mps"),
    [visible, setVisible] = useState(layers);
  const [filter, search] = useState(""),
    [others, compare] = useState<Detail[]>([]);
  const [message, setMessage] = useState(""),
    [metric, measure] = useState("ground_mps");
  const [curves, plot] = useState([
    "ground_mps",
    "altitude_m",
    "cn0_dbhz",
    "receiver_rssi",
    "network_rssi",
  ]);
  const [lo, start] = useState(""),
    [hi, end] = useState("");
  const [index, page] = useState(0);
  const [manual, pick] = useState<number>();
  const [intervalData, setIntervalData] = useState<Detail[]>();
  const [quality, chooseQuality] = useState("");
  const group = useMemo(() => (d ? [d, ...others] : []), [d, others]);
  useEffect(() => setIntervalData(undefined), [group, lo, hi]);
  const statistics = intervalData ?? group;
  const events = useMemo(
    () => d?.points.filter((p) => p.flags.length) ?? [],
    [d],
  );
  if (error || !d)
    return <p>{error ? "地面档案不可用" : "正在读取地面档案…"}</p>;
  const m = d.meta,
    stat = d.stats[mode],
    sync = m.basis !== "unknown";
  const change = (t: number) => {
    if (sync) seek(t);
    else pick(t);
  };
  const time = sync ? cursor : (manual ?? d.points[0].t);
  const current = at(d.points, time);
  const gap =
    current &&
    sync &&
    time > current.t &&
    d.points.find((p) => p.t > time)?.time_segment !== current.time_segment;
  const matches = runs.filter(
    (r) =>
      (!m.series_id ||
        m.series_id !== r.series_id ||
        m.session === r.session) &&
      (!quality || r.clock_quality === quality) &&
      filter
        .toLowerCase()
        .split(/\s+/)
        .every((q) => Object.values(r).join(" ").toLowerCase().includes(q)),
  );
  const toggle = (items: string[], item: string) =>
    items.includes(item) ? items.filter((k) => k !== item) : [...items, item];
  async function other(key: string) {
    if (others.some((r) => r.meta.session === key)) {
      compare((rows) => rows.filter((r) => r.meta.session !== key));
      return;
    }
    try {
      const res = await fetch(api + "/" + key);
      if (!res.ok) throw Error();
      const run: Detail = await res.json();
      compare((rows) =>
        rows.length >= 5 ||
        rows.some(
          (r) =>
            r.meta.session === key ||
            (run.meta.series_id && r.meta.series_id === run.meta.series_id),
        )
          ? rows
          : [...rows, run],
      );
    } catch {
      setMessage("无法读取对照记录");
    }
  }
  const range = new URLSearchParams();
  if (lo) range.set("start", lo);
  if (hi) range.set("end", hi);
  const keys = Object.keys(d.stats);
  const shared = others.some((x) =>
    group.some(
      (y) =>
        x !== y && x.meta.log_sha256 && x.meta.log_sha256 === y.meta.log_sha256,
    ),
  );
  const conditions = new Set(
    group.map(({ meta: r }) =>
      [
        r.hardware,
        r.gnss_id,
        r.receiver_id,
        r.band,
        r.observation_height_m,
        r.mounting,
        unit(r, metric),
      ].join("|"),
    ),
  );
  const series = m.series_id
    ? runs
        .filter((r) => r.series_id === m.series_id)
        .sort((a, b) => a.part - b.part)
    : [];
  async function intervalStats() {
    const rows = [];
    try {
      for (const entry of group) {
        const res = await fetch(api + "/" + entry.meta.session + "?" + range);
        if (!res.ok) throw Error();
        rows.push(await res.json());
      }
      setIntervalData(rows);
      setMessage("");
    } catch {
      setMessage("统计区间无有效记录，请检查各会话的原始秒数");
    }
  }
  return (
    <section className="panel ground-review" aria-label="Ground Test Review">
      <div className="section-title">
        <h2>Trajectory Analysis</h2>
        <span className="chip">
          {m.kind} · {m.evidence_scope && m.evidence_scope + " · "}REPLAY
        </span>
      </div>
      <p>
        {m.hardware}　{m.source}　{m.environment}　{m.basis} / {m.clock_quality}{" "}
        · {sync ? "会话内时间" : "未同步 · 仅手动浏览"}　{d.points.length} /{" "}
        {d.samples} 条概览
      </p>
      <p>
        {m.topic ?? "历史记录"} · 时段 {(m.epoch ?? 0) + 1} · 异常记录{" "}
        {d.anomalies} · {m.converter ?? "原始格式"}
      </p>
      {series.length > 1 && (
        <label>
          历史分卷{" "}
          <select value={id} onChange={(e) => select(e.target.value)}>
            {series.map((r) => (
              <option key={r.session} value={r.session}>
                卷 {r.part + 1} · {r.session.slice(-6)}
              </option>
            ))}
          </select>
          　下方统计与导出仅限本卷，完整区间请选 Series
        </label>
      )}
      <div className="ground-summary">
        {[
          [fmt(d.duration_s), "记录时长 s"],
          [fmt(d.distance_m), "分段距离 m"],
          [fmt(d.stopped_s), "连续停车 s"],
          [fmt((100 * d.valid_positions) / d.samples), "有效位置 %"],
          [fmt(d.stats.ground_mps.mean), "平均地速 m/s"],
          [fmt(d.stats.ground_mps.maximum), "最大地速 m/s"],
        ].map(([value, key]) => (
          <div key={key}>
            <strong>{value}</strong>
            {key}
          </div>
        ))}
      </div>
      <div className="ground-work">
        <aside>
          <h3>历史记录</h3>
          <select
            aria-label="时钟质量筛选"
            value={quality}
            onChange={(e) => chooseQuality(e.target.value)}
          >
            <option value="">全部时钟质量</option>
            {Array.from(new Set(runs.map((r) => r.clock_quality))).map((q) => (
              <option key={q}>{q}</option>
            ))}
          </select>
          <input
            aria-label="筛选试验"
            placeholder="来源、设备、时间、协议…"
            value={filter}
            onChange={(e) => search(e.target.value)}
          />
          <div className="ground-list">
            {matches.map((r) => (
              <div key={r.session}>
                <input
                  type="checkbox"
                  aria-label={"对照 " + r.hardware}
                  checked={group.some((g) => g.meta.session === r.session)}
                  disabled={
                    r.session === id ||
                    (group.length >= 6 &&
                      !others.some((g) => g.meta.session === r.session))
                  }
                  onChange={() => other(r.session)}
                />
                <button title={r.experiment} onClick={() => select(r.session)}>
                  {r.hardware} · {r.topic} · {r.session.slice(-6)}
                </button>
              </div>
            ))}
          </div>
          <h3>图层</h3>
          {layers.map((layer) => (
            <label key={layer}>
              <input
                type="checkbox"
                checked={visible.includes(layer)}
                onChange={() => setVisible(toggle(visible, layer))}
              />
              {layer}{" "}
            </label>
          ))}
          <h3>事件 · {events.length}</h3>
          <div className="ground-list">
            {events.slice(index, index + 40).map((p) => (
              <button key={p.i} onClick={() => change(p.t)}>
                {fmt(p.t)} {sync ? "s" : "原件序号"} · {p.flags.join(" / ")}{" "}
                {p.note}
              </button>
            ))}
          </div>
          {events.length > 40 && (
            <>
              <button disabled={!index} onClick={() => page(index - 40)}>
                上一页
              </button>
              <button
                disabled={index + 40 >= events.length}
                onClick={() => page(index + 40)}
              >
                下一页
              </button>
            </>
          )}
        </aside>
        <div>
          <label>
            着色{" "}
            <select
              aria-label="轨迹着色"
              value={mode}
              onChange={(e) => setMode(e.target.value)}
            >
              {Object.entries(colorModes).map(([key, title]) => (
                <option key={key} value={key}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <p className="ground-key">
            {stat?.minimum != null ? (
              <>
                {fmt(stat.minimum)} <i /> {fmt(stat.maximum)} {unit(m, mode)}
              </>
            ) : mode === "flags" ? (
              "红色事件 · 棕色停车"
            ) : mode === "fix" ? (
              "绿色有定位记录 · 橙色降级 · 红色无解 · 灰色质量未知"
            ) : (
              "绿色已连接 · 红色异常"
            )}
            　灰色缺测 · 断线无有效位置或记录中断
          </p>
          <GroundMap
            runs={group}
            mode={mode}
            visible={visible}
            cursor={time}
            seek={change}
          />
          <p>
            WGS 84 ·
            红点为事件，点选轨迹定位。无坐标事件仅列在时间轴。紫色计划仅供历史参考。
          </p>
          {operator && (
            <label>
              只读计划对照{" "}
              <input
                type="file"
                accept=".plan,.waypoints,.wpl,.txt"
                onChange={async (e) => {
                  const file = e.target.files?.[0];
                  if (!file) return;
                  try {
                    await post("/" + id + "/plan", file);
                    reload();
                    setMessage("");
                  } catch (e) {
                    setMessage(String(e));
                  }
                }}
              />
            </label>
          )}
          {message && <p role="alert">{message}</p>}
          {d.plan && (
            <details>
              <summary>
                {d.plan.format} · {d.plan.references.length} 项
              </summary>
              <pre>{JSON.stringify(d.plan, null, 1)}</pre>
            </details>
          )}
        </div>
        <aside>
          <h3>
            原始观测 · {fmt(time)} {sync ? "s" : "原件序号"}
          </h3>
          <TimeReference value={gap ? undefined : current?.reference} />
          <p>
            {gap
              ? "缺口"
              : current?.valid === false
                ? "位置无效"
                : current?.valid
                  ? "位置有效"
                  : "位置未知"}{" "}
            · 定位类型 {current?.fix?.toString() ?? "未记录"} ·{" "}
            {current?.quality ?? "质量未知"}
          </p>
          <pre aria-label="地面观测详情">
            {gap ? "GAP · UNKNOWN" : JSON.stringify(current, null, 1)}
          </pre>
          <details>
            <summary>来源、录像与时间依据</summary>
            <pre>
              {JSON.stringify(m, null, 1)}
              {"\nSHA-256 " + d.sha256}
            </pre>
          </details>
        </aside>
      </div>
      <details className="clocks">
        <summary>Clock Quality · 历史时钟证据</summary>
        <p>时钟分辨率与同步精度分别记录。只有明确有效的锚点才提供 UTC 关联。</p>
        {group.map(({ meta, points }) => (
          <ClockHistory
            key={meta.session}
            name={meta.hardware + " / " + meta.session.slice(-6)}
            basis={meta.basis}
            clocks={points.flatMap((p) => (p.clock ? [p.clock] : []))}
          />
        ))}
      </details>
      <h3>历史指标 · 独立纵轴</h3>
      <details>
        <summary>选择曲线</summary>
        {keys
          .filter((k) => d.stats[k].minimum != null)
          .map((k) => (
            <label key={k}>
              <input
                type="checkbox"
                checked={curves.includes(k)}
                onChange={() => plot(toggle(curves, k))}
              />
              {k}{" "}
            </label>
          ))}
      </details>
      {curves.map((k) =>
        d.stats[k].count > 0 ? (
          <Curve
            key={k}
            name={k}
            run={d}
            label={k + " · " + unit(m, k)}
            cursor={time}
            seek={change}
          />
        ) : null,
      )}
      <h3>Multi-Run Analysis</h3>
      {shared && (
        <p role="alert">存在同一原件的分卷或派生版本，不能视为独立试验。</p>
      )}
      <p>
        {conditions.size > 1
          ? "设备、单位或安装条件不同 · 保持分组"
          : "逐会话统计"}{" "}
        · {intervalData ? "已选区间" : "完整分卷"}
      </p>
      <label>
        比较指标{" "}
        <select
          value={metric}
          aria-label="比较指标"
          onChange={(e) => measure(e.target.value)}
        >
          {keys.map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
      </label>
      　勾选最多六组 · 独立统计，仅位置叠加
      <div className="mavlink-scroll">
        <table>
          <thead>
            <tr>
              <th>来源 / 会话</th>
              <th>观测条件</th>
              <th>单位</th>
              {columns.map((c) => (
                <th key={c}>{c}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {statistics.map(({ meta: r, stats }, i) => (
              <tr key={r.session}>
                <td title={r.session} style={{ color: palette[i] }}>
                  {r.hardware} · {r.topic} · {r.session.slice(-6)}
                </td>
                <td>
                  {r.environment} / {r.gnss_id ?? "—"} / {r.receiver_id ?? "—"}{" "}
                  / {r.band ?? "—"} / {r.observation_height_m ?? "—"} m
                </td>
                <td>
                  {unit(r, metric)}
                  {stats[metric].categories &&
                    JSON.stringify(stats[metric].categories)}
                </td>
                {columns.map((c) => (
                  <td key={c}>{fmt(stats[metric][c])}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="ground-distributions">
        {statistics.map(({ meta, stats, points }, i) => {
          const stat = stats[metric],
            bins = stat.bins as unknown as number[] | undefined;
          if (!bins) return null;
          const max = Math.max(...bins, 1);
          const path = points
            .map((p, j) =>
              typeof p[metric] === "number"
                ? (j &&
                  points[j - 1].time_segment === p.time_segment &&
                  typeof points[j - 1][metric] === "number"
                    ? "L"
                    : "M") +
                  (points.length === 1
                    ? 0
                    : (290 * (p.t - points[0].t)) /
                      (points.at(-1)!.t - points[0].t || 1)) +
                  "," +
                  (61 -
                    (56 * ((p[metric] as number) - stat.minimum)) /
                      (stat.maximum - stat.minimum || 1))
                : "",
            )
            .map((point) => (point.startsWith("M") ? point + "h0.5" : point))
            .join(" ");
          return (
            <div key={meta.session}>
              <b>
                {meta.source} · {meta.session.slice(-6)}
              </b>
              　{fmt(stat.minimum)} – {fmt(stat.maximum)} {unit(meta, metric)}
              <svg
                viewBox="0 0 500 66"
                role="img"
                aria-label={metric + " 独立趋势与分布"}
              >
                <path
                  stroke={palette[i]}
                  fill="none"
                  strokeWidth="2"
                  d={path}
                />
                {bins.map((n, j) => (
                  <rect
                    key={j}
                    x={308 + j * 19}
                    y={64 - (60 * n) / max}
                    width="16"
                    height={(60 * n) / max}
                    fill={palette[i]}
                  >
                    <title>{n} 条</title>
                  </rect>
                ))}
              </svg>
              <small>本卷独立时序 · 十等宽区间 · {stat.count} 条</small>
            </div>
          );
        })}
      </div>
      <h3>Export Center</h3>
      <div className="research-actions">
        <label>
          主记录起始秒{" "}
          <input
            type="number"
            min="0"
            value={lo}
            onChange={(e) => start(e.target.value)}
          />
        </label>
        <label>
          结束秒{" "}
          <input
            type="number"
            min="0"
            value={hi}
            onChange={(e) => end(e.target.value)}
          />
        </label>
        <button onClick={intervalStats}>按各卷原始秒数统计</button>
        <button onClick={() => snapshot(statistics, metric, mode)}>
          轨迹、曲线及统计 PNG
        </button>
        <a
          href={
            api +
            "/summary.csv?" +
            group.map((r) => "ids=" + r.meta.session).join("&")
          }
        >
          多次试验完整统计 CSV
        </a>
      </div>
      <div className="ground-files">
        {files.map((f) => (
          <a key={f} download href={url + "/export/" + f + "?" + range}>
            {f}
          </a>
        ))}
      </div>
    </section>
  );
}
