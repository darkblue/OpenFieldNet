import { FormEvent, useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";

type Observation = {
  alias: string;
  observed_utc: string;
  latitude_deg: number;
  longitude_deg: number;
  altitude_hae_m?: number;
  speed_m_s?: number;
  horizontal_accuracy_code?: number;
};
type Status = {
  as_of: string;
  collector: {
    mode: string;
    age_s?: number;
    summary?: { data: { state?: string; valid_frames?: number; software?: string; build_id?: string } };
  };
  observations: Observation[];
};
type Advisory = {
  result: string;
  horizontal_m?: number;
  vertical_m?: number;
  at_offset_s?: number;
  horizon_s: number;
  horizontal_threshold_m: number;
  vertical_threshold_m: number;
};
const labels: Record<string, string> = {
  approach: "相互接近", parallel: "平行运动", layers: "不同高度层", crossing: "交叉运动",
  interrupted: "数据中断", invalid_position: "位置异常", height_unknown: "高程基准未知",
  stale: "数据过期", quality_lost: "质量不可用",
};

function TrafficMap({ rows }: { rows: Observation[] }) {
  const element = useRef<HTMLDivElement>(null);
  const map = useRef<maplibregl.Map | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (!element.current) return;
    try {
      const local = new maplibregl.Map({
        container: element.current,
        attributionControl: false,
        style: { version: 8, sources: {}, layers: [{ id: "background", type: "background", paint: { "background-color": "#e8eddf" } }] },
      });
      map.current = local;
      local.addControl(new maplibregl.NavigationControl(), "top-right");
      local.addControl(new maplibregl.ScaleControl({ unit: "metric" }));
      return () => { map.current = null; local.remove(); };
    } catch {
      setFailed(true);
    }
  }, []);
  useEffect(() => {
    const local = map.current;
    if (!local || !rows.length) return;
    const markers = rows.map((row) => {
      const el = document.createElement("span");
      el.className = "pin aircraft";
      el.textContent = row.alias;
      return new maplibregl.Marker({ element: el }).setLngLat([row.longitude_deg, row.latitude_deg]).addTo(local);
    });
    const first = rows[0];
    local.jumpTo({ center: [first.longitude_deg, first.latitude_deg], zoom: 13 });
    return () => { for (const marker of markers) marker.remove(); };
  }, [rows]);
  return failed ? <p>地图不可用。观测坐标列在下方。</p> : <div ref={element} aria-label="授权观测位置图" style={{ height: 360 }} />;
}

async function get<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal, cache: "no-store" });
  if (!response.ok) throw Error(response.status === 403 || response.status === 401 ? "需要观测授权" : "观测服务不可用");
  return response.json();
}

export function TrafficObservation({ lab = false }: { lab?: boolean }) {
  const [node, setNode] = useState("");
  const [selected, select] = useState("");
  const [status, setStatus] = useState<(Status & { received: number }) | null>(null);
  const [clock, setClock] = useState(() => performance.now());
  const [scenarios, setScenarios] = useState<Record<string, Advisory> | null>(null);
  const [scenario, setScenario] = useState("approach");
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    if (!lab && !selected) return;
    const refresh = async () => {
      try {
        const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]);
        if (lab) setScenarios(await get("/api/v1/traffic/risk-lab", signal));
        else {
          const view = await get<Status>("/api/v1/traffic?node_id=" + encodeURIComponent(selected), signal);
          if (controller.signal.aborted) return;
          const received = performance.now();
          setStatus({ ...view, received });
          setClock(received);
        }
        setError("");
      } catch (err) {
        if (controller.signal.aborted) return;
        setStatus(null);
        setError(err instanceof Error ? err.message : "数据不可用");
      }
    };
    void refresh();
    const timer = lab ? null : window.setInterval(refresh, 5000);
    const ageTimer = lab ? null : window.setInterval(() => setClock(performance.now()), 1000);
    return () => {
      controller.abort();
      if (timer !== null) clearInterval(timer);
      if (ageTimer !== null) clearInterval(ageTimer);
    };
  }, [lab, selected]);
  if (lab) {
    const result = scenarios?.[scenario];
    return <section className="research-panel">
      <h2>Risk Advisory Lab</h2>
      <p>SYNTHETIC · 相对运动实验 · 本地平面坐标</p>
      <label>实验场景 <select value={scenario} onChange={(e) => setScenario(e.target.value)}>
        {Object.entries(labels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <p role="status">{result?.result ?? "UNKNOWN"}</p>
      {result && <dl>
        <dt>实验窗口</dt><dd>{result.horizon_s} 秒</dd>
        <dt>基础水平、垂直阈值</dt><dd>{result.horizontal_threshold_m} m、{result.vertical_threshold_m} m</dd>
        <dt>窗口内相对距离</dt><dd>{result.horizontal_m ?? "未知"} m / {result.vertical_m ?? "未知"} m</dd>
      </dl>}
      {error && <p role="alert">{error}</p>}
    </section>;
  }
  function submit(e: FormEvent) {
    e.preventDefault();
    if (selected === node) return;
    setStatus(null);
    select(node);
  }
  const elapsed = status ? Math.max(0, clock - status.received) : 0;
  const stale = status?.collector.mode === "LIVE" && (status.collector.age_s ?? 30) + elapsed / 1000 > 30;
  const current = stale ? [] : status?.observations ?? [];
  const valid = current.filter((row) => Date.parse(status!.as_of) - Date.parse(row.observed_utc) + elapsed <= 15000);
  const rows = valid.length === current.length ? current : valid;
  const source = status?.collector.summary?.data;
  return <section className="research-panel">
    <h2>Traffic Observation</h2>
    <form onSubmit={submit}>
      <label>授权观测节点 <input required pattern="[a-z0-9][a-z0-9\-]{0,62}" value={node} onChange={(e) => setNode(e.target.value)} /></label>
      <button>查询节点</button>
    </form>
    <p role="status">{stale ? "STALE" : status?.collector.mode ?? "UNKNOWN"} · {stale ? "UNKNOWN" : source?.state ?? "UNKNOWN"} · {source?.software ?? "版本未知"} {source?.build_id ?? ""}</p>
    {error && <p role="alert">{error}</p>}
    <p>位置仅来自授权台架的主动共享。当前无有效观测时，周边交通状态未知。</p>
    {rows.length > 0 && <TrafficMap rows={rows} />}
    {rows.length > 0 && <table>
      <caption>短期广播观测 · 广播身份未经认证</caption>
      <thead><tr><th>观测标识</th><th>接收时间 UTC</th><th>经纬度</th><th>WGS84 椭球高 m</th><th>水平速度 m/s</th><th>水平精度代码</th></tr></thead>
      <tbody>{rows.map((row) => <tr key={row.alias}><td>{row.alias}</td><td>{row.observed_utc}</td>
        <td>{row.latitude_deg}, {row.longitude_deg}</td><td>{row.altitude_hae_m ?? "未知"}</td><td>{row.speed_m_s ?? "未知"}</td>
        <td>{row.horizontal_accuracy_code ?? "未知"}</td></tr>)}</tbody>
    </table>}
  </section>;
}
