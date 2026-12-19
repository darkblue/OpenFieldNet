import { useState, useEffect } from "react";
import { ReplayMap } from "./ReplayMap";
import { Plot } from "./OfflineReview";

type Sat = {
  satellite: number | string;
  constellation?: string;
  signal_id?: string;
  cn0_dbhz?: number;
  azimuth_deg?: number;
  elevation_deg?: number;
};
type Frame = {
  sequence_number: number;
  monotonic_timestamp_ns?: number;
  checksum_status: string;
  topic: string;
  valid?: boolean;
  lat?: number;
  lon?: number;
  host_utc?: string;
  connection?: number;
  satellites?: Sat[];
  cycle_satellites?: Sat[];
  [key: string]: unknown;
};
type Run = {
  source_mode: string;
  protocol?: string;
  session_id: string;
  receiver_id: string;
  node_id: string;
  baudrate: number;
  statistics?: unknown;
  records: Frame[];
  summary: Record<string, unknown>;
  segments: { bytes: number; sha256: string }[];
  events: unknown[];
  next_start?: number;
};
type XY = [number, number];
const key = (s: Sat) =>
  [s.constellation ?? "?", s.satellite, s.signal_id ?? "?"].join("/");
const display = (v: unknown) =>
  v == null ? "UNKNOWN" : typeof v === "object" ? JSON.stringify(v) : String(v);
const usable = (r: Frame) => r.checksum_status === "OK" && !r.invalid;
function position(r: Frame): XY | null {
  if (
    !usable(r) ||
    !r.valid ||
    typeof r.lat !== "number" ||
    typeof r.lon !== "number" ||
    Math.abs(r.lat) > 90 ||
    Math.abs(r.lon) > 180
  )
    return null;
  return [r.lon, r.lat];
}
function pathAt(rows: Frame[], index: number) {
  const track: XY[] = [];
  for (let i = index; i >= 0; i--) {
    const r = rows[i];
    if (
      !usable(r) ||
      r.connection !== rows[index].connection ||
      r.valid === false ||
      r.host_clock_event ||
      !r.monotonic_timestamp_ns
    )
      break;
    if (
      i < index &&
      (!rows[i + 1].monotonic_timestamp_ns ||
        rows[i + 1].monotonic_timestamp_ns! - r.monotonic_timestamp_ns >
          3000000000)
    )
      break;
    const pt = position(r);
    if (pt) track.push(pt);
  }
  return track.reverse();
}
function Scatter({ points }: { points: XY[] }) {
  if (!points.length) return <>UNKNOWN</>;
  const axes = [0, 1].map((i) => points.map((p) => p[i]));
  const mean = axes.map((a) => a.reduce((v, n) => v + n, 0) / a.length);
  const scale = Math.max(
    1e-10,
    ...points.flatMap((p) => p.map((v, i) => Math.abs(v - mean[i]))),
  );
  return (
    <svg viewBox="0 0 200 200" width="100%" aria-label="定位散点">
      {points.map(([x, y], i) => (
        <circle
          key={i}
          cx={100 + (94 * (x - mean[0])) / scale}
          cy={100 - (94 * (y - mean[1])) / scale}
          r="2"
          fill="#047563"
          opacity=".55"
        />
      ))}
    </svg>
  );
}
function download(blob: Blob, name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 30000);
}
async function raw(file: File, run: Run) {
  let offset = 0;
  for (const segment of run.segments) {
    if (
      !Number.isSafeInteger(segment.bytes) ||
      segment.bytes <= 0 ||
      segment.bytes > 128 * 1024 * 1024
    )
      throw Error();
    const data = await file.slice(offset, offset + segment.bytes).arrayBuffer();
    const hash = Array.from(
      new Uint8Array(await crypto.subtle.digest("SHA-256", data)),
      (v) => v.toString(16).padStart(2, "0"),
    ).join("");
    if (data.byteLength !== segment.bytes || hash !== segment.sha256)
      throw Error();
    offset += segment.bytes;
  }
  if (!offset || offset !== file.size) throw Error();
  download(file, "recorded.ubx");
}
function Review({ run }: { run: Run }) {
  const [index, set] = useState(0),
    [playing, play] = useState(false),
    [sat, choose] = useState(""),
    [error, fail] = useState("");
  const [lo, start] = useState(0),
    [hi, end] = useState(run.records.length - 1);
  const rows = run.records.slice(lo, hi + 1),
    current = run.records[index],
    pt = position(current);
  useEffect(() => {
    if (!playing) return;
    if (index >= hi) {
      play(false);
      return;
    }
    const id = setTimeout(() => set(index + 1), 180);
    return () => clearTimeout(id);
  }, [playing, index, hi]);
  const counts = new Map<string, Set<string>>();
  const names = new Set<string>();
  for (const r of rows)
    if (usable(r))
      for (const s of r.satellites ?? []) {
        names.add(key(s));
        const c = s.constellation ?? "UNKNOWN";
        if (!counts.has(c)) counts.set(c, new Set());
        counts.get(c)!.add(String(s.satellite));
      }
  const chosen = names.has(sat) ? sat : [...names][0];
  const sky = usable(current)
    ? (current.cycle_satellites ?? current.satellites ?? [])
    : [];
  const origin = rows.find(
    (r) => r.monotonic_timestamp_ns,
  )?.monotonic_timestamp_ns;
  return (
    <>
      <details>
        <summary>协议与接收机观测能力</summary>
        <pre style={{ overflow: "auto" }}>
          {JSON.stringify(run.summary.capabilities ?? "UNKNOWN", null, 2)}
        </pre>
      </details>
      <div className="ground-summary">
        {Object.entries({
          设备: run.node_id,
          接收机: run.receiver_id,
          波特率: run.baudrate,
          记录结束: run.summary.state,
          帧: current.topic,
          定位有效: current.valid,
          连接序号: current.connection,
          主机UTC: current.host_utc,
        }).map(([k, v]) => (
          <div key={k}>
            {k}
            <strong>{display(v)}</strong>
          </div>
        ))}
      </div>
      <div className="ground-work">
        <aside>
          <h3>星座 · 区间不同卫星数</h3>
          {[...counts].map(([c, s]) => (
            <p key={c}>
              {c} · {s.size}
            </p>
          ))}
          {!counts.size && "UNKNOWN"}
          <h3>天空图 · 当前帧</h3>
          <svg viewBox="-115 -115 230 230" width="100%">
            <circle r={98} fill="#edf3ef" stroke="#558273" />
            <text y="-100">N</text>
            {sky.map((s, i) => {
              const a = (Number(s.azimuth_deg) * Math.PI) / 180,
                r = (96 * (90 - Number(s.elevation_deg))) / 90;
              if (
                s.elevation_deg == null ||
                s.azimuth_deg == null ||
                !(r >= 0 && r <= 96 && Number.isFinite(a))
              )
                return null;
              return (
                <text
                  fontSize="10"
                  key={i}
                  x={r * Math.sin(a)}
                  y={-r * Math.cos(a)}
                  fill="#075244"
                >
                  <title>{key(s)}</title>
                  {String(s.satellite)}
                </text>
              );
            })}
          </svg>
          {!sky.length && "UNKNOWN"}
        </aside>
        <div>
          <ReplayMap
            path={pathAt(rows, index - lo)}
            current={
              pt
                ? {
                    lon: pt[0],
                    lat: pt[1],
                    alt_m: null,
                    altitude_datum: null,
                    crs: "WGS84",
                  }
                : null
            }
            label="连续历史轨迹 · 截至播放头"
          />
          <button
            onClick={() => {
              if (index === hi) set(lo);
              play(!playing);
            }}
          >
            {playing ? "暂停" : "播放帧"}
          </button>{" "}
          {index + 1} / {run.records.length}
          <input
            aria-label="GNSS 帧"
            type="range"
            style={{ width: "100%" }}
            min={lo}
            max={hi}
            value={index}
            onChange={(e) => set(+e.target.value)}
          />
          区间起点
          <input
            type="range"
            min={0}
            max={hi}
            value={lo}
            onChange={(e) => {
              start(+e.target.value);
              set(Math.max(index, +e.target.value));
            }}
          />{" "}
          终点
          <input
            type="range"
            min={lo}
            max={run.records.length - 1}
            value={hi}
            onChange={(e) => {
              end(+e.target.value);
              set(Math.min(index, +e.target.value));
            }}
          />
          <pre style={{ maxHeight: 220, overflow: "auto" }}>
            {JSON.stringify(current, null, 2)}
          </pre>
        </div>
        <aside>
          <h3>经纬度散点 · 度</h3>
          <Scatter points={rows.map(position).filter((p): p is XY => !!p)} />
          星座 / 卫星 / 信号
          <select
            aria-label="选择卫星"
            value={chosen ?? ""}
            onChange={(e) => choose(e.target.value)}
          >
            {[...names].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </aside>
      </div>
      <h3>独立历史曲线 · 主机单调时间 Δs · 缺测时不作时间关联</h3>
      <div className="comm-plots">
        {Object.entries({
          cn0_dbhz: "C/N₀ dB-Hz",
          elevation_deg: "仰角 °",
          azimuth_deg: "方位角 °",
          used: "参与解算",
          valid: "有效位置标记",
          msl_m: "MSL m",
          ellipsoid_m: "椭球高 m",
          hdop: "HDOP",
          vdop: "VDOP",
          pdop: "PDOP",
          itow_ms: "iTOW ms",
          bias_ns: "接收机时钟偏差 ns",
          drift_ns_s: "漂移 ns/s",
          time_accuracy_ns: "授时精度 ns",
          host: "主机 UTC − 单调时间变化 ms",
          jam_indicator: "接收机原始诊断值",
          sbas_service: "SBAS 服务位",
          dgnss: "差分标记",
        }).map(([k, label]) => {
          const points: XY[] = [];
          const base = rows.find((r) => r.host_ns && r.monotonic_timestamp_ns);
          for (const r of rows) {
            if (!usable(r) || !origin || !r.monotonic_timestamp_ns) continue;
            const v = [
              "cn0_dbhz",
              "azimuth_deg",
              "elevation_deg",
              "used",
            ].includes(k)
              ? r.satellites?.find((s) => key(s) === chosen)?.[k as keyof Sat]
              : k === "host" && base && r.host_ns
                ? (Number(r.host_ns) -
                    Number(base.host_ns) -
                    (r.monotonic_timestamp_ns - base.monotonic_timestamp_ns!)) /
                  1e6
                : r[k];
            if (
              typeof v === "boolean" ||
              (typeof v === "number" && Number.isFinite(v))
            )
              points.push([(r.monotonic_timestamp_ns - origin) / 1e9, +v]);
          }
          return points.length ? (
            <Plot
              key={k}
              label={label}
              points={points}
              cursor={
                origin && current.monotonic_timestamp_ns
                  ? (current.monotonic_timestamp_ns - origin) / 1e9
                  : undefined
              }
            />
          ) : (
            <p key={k}>{label} · UNKNOWN</p>
          );
        })}
      </div>
      <details>
        <summary>记录中断、异常与硬件状态</summary>
        <pre style={{ overflow: "auto", maxHeight: 320 }}>
          {JSON.stringify(
            [
              run.events,
              rows.filter(
                (r) =>
                  r.topic.includes("MON") ||
                  r.host_clock_event ||
                  r.clock_event ||
                  !usable(r),
              ),
            ],
            null,
            2,
          )}
        </pre>
      </details>
      <button
        onClick={() =>
          download(
            new Blob([
              JSON.stringify({
                ...run,
                records: rows,
                selection: [lo, hi],
                statistics: undefined,
              }),
            ]),
            "selection.json",
          )
        }
      >
        导出选区 JSON
      </button>
      原始流 · 选择配套 raw 文件校验并下载
      <input
        type="file"
        onChange={(e) => {
          const f = e.target.files?.[0];
          fail("");
          if (f)
            void raw(f, run).catch(() =>
              fail("无法校验原始文件，请核对分段、大小及 HTTPS 环境"),
            );
        }}
      />
      {error}
    </>
  );
}
export function GnssObservation() {
  const [generation, reset] = useState(0);
  const [runs, load] = useState<Run[]>([]),
    [which, select] = useState(0),
    [error, fail] = useState("");
  return (
    <section className="ground-review">
      <h2>GNSS Observation</h2>
      <p>
        仅本地历史 · 实时状态 UNKNOWN · 选择 ofn-gnss export 的 JSON 文件，最多
        4 份，每份 16 MiB。按会话比较，不自动同步。
      </p>
      <input
        type="file"
        multiple
        aria-label="导入 GNSS 历史"
        accept=".json"
        onChange={async (e) => {
          try {
            const files = Array.from(e.target.files ?? []);
            if (files.length > 4) throw Error();
            const next: Run[] = [];
            for (const f of files) {
              if (f.size > 16 * 1024 ** 2) throw Error();
              const r: Run = JSON.parse(await f.text());
              if (
                !["RECORDED", "SYNTHETIC"].includes(r.source_mode) ||
                (r.protocol != null && r.protocol !== "gnss") ||
                typeof r.session_id !== "string" ||
                !r.summary ||
                !Array.isArray(r.segments) ||
                !Array.isArray(r.records) ||
                !r.records.length ||
                r.records.length > 5000 ||
                !r.records.every(
                  (v) =>
                    typeof v.topic === "string" &&
                    [v.satellites, v.cycle_satellites].every(
                      (a) =>
                        a == null ||
                        (Array.isArray(a) &&
                          a.every((s) => s && typeof s === "object")),
                    ),
                )
              )
                throw Error();
              for (const row of r.records) {
                if (row.monotonic_timestamp_ns != null)
                  row.monotonic_timestamp_ns = Number(
                    row.monotonic_timestamp_ns,
                  );
                if (
                  row.host_ns != null &&
                  !Number.isFinite(Number(row.host_ns))
                )
                  throw Error();
              }
              next.push(r);
            }
            reset((v) => v + 1);
            select(0);
            load(next);
            fail("");
          } catch {
            fail("文件错误、空记录或超限。请按页导出历史 JSON。");
          }
        }}
      />
      <p role="alert">{error}</p>
      {runs.map((r, i) => (
        <p key={i}>
          <button onClick={() => select(i)}>
            {display(r.receiver_id)} · {r.session_id}
          </button>{" "}
          {r.source_mode} · {r.records.length} 帧 · 有效位置{" "}
          {r.records.filter(position).length} ·
          <br />
          统计 · 相对重复性 {display(r.statistics)}
          <br />
          报文 {display(r.summary.messages)} · 下一页 {display(r.next_start)}
        </p>
      ))}
      {runs[which] && (
        <Review
          key={generation + "-" + which + runs[which].session_id}
          run={runs[which]}
        />
      )}
    </section>
  );
}
