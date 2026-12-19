import { FormEvent, useEffect, useRef, useState } from "react";

const API = "/api/v1/review";

export function useArchive<T>(url: string) {
  const [data, setData] = useState<T>();
  const [error, setError] = useState(false);
  const [revision, reload] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    fetch(url, { signal: abort.signal })
      .then(async (r) => {
        if (!r.ok) throw Error();
        setData(await r.json());
        setError(false);
      })
      .catch(() => {
        if (!abort.signal.aborted) setError(true);
      });
    return () => abort.abort();
  }, [url, revision]);
  return { data, error, reload: () => reload((r) => r + 1) };
}

type GcsEvidence = {
  backend: string;
  gcs: string;
  gcs_vehicle_detected_from_heartbeat: boolean | null;
  shared_unique_frames: number | null;
  center_message_types: string[];
  ci_run: number;
};

type SitlConnection = { enabled: boolean; online: boolean; broker_connected: boolean };

function connectionLabel(state?: SitlConnection) {
  if (!state) return "未知";
  if (!state.enabled) return "未启用";
  if (!state.broker_connected) return "已断开";
  return state.online ? "实时" : "遥测陈旧";
}

export function GcsCompatibility() {
  const { data, error } = useArchive<{ evidence: GcsEvidence[] }>(API + "/gcs");
  const px4 = useArchive<SitlConnection>("/api/v1/mavlink/live?source=px4-sih");
  const arducopter = useArchive<SitlConnection>("/api/v1/mavlink/live?source=arducopter");
  return (
    <section className="panel research">
      <h2>GCS Compatibility</h2>
      <p>SITL · 中心接收状态</p>
      <ul>
        <li>PX4 SIH · {connectionLabel(px4.error ? undefined : px4.data)}</li>
        <li>ArduCopter · {connectionLabel(arducopter.error ? undefined : arducopter.data)}</li>
      </ul>
      <button onClick={() => { px4.reload(); arducopter.reload(); }}>刷新接收状态</button>
      <p>REPLAY · 已归档的 SITL 验收</p>
      {error && <p role="alert">无法读取地面站验收记录。</p>}
      <div className="mavlink-scroll">
        <table>
          <thead><tr><th>飞控</th><th>地面站</th><th>已验证</th><th>中心观测</th></tr></thead>
          <tbody>{data?.evidence.map((r) => (
            <tr key={r.backend + r.gcs}>
              <td>{r.backend}</td><td>{r.gcs}</td>
              <td>{r.gcs_vehicle_detected_from_heartbeat ? "心跳识别" : r.shared_unique_frames + " 条原始帧一致"}</td>
              <td>{r.center_message_types.join("、")} ·{" "}
              <a href={"https://github.com/darkblue/OpenFieldNet/actions/runs/" + r.ci_run}>CI</a></td>
            </tr>
          ))}
          <tr><td>PX4 / ArduCopter</td><td>Mission Planner</td><td>Windows 人工验收待执行</td><td>待验证</td></tr>
          </tbody>
        </table>
      </div>
      <p>单向网关无法获知第三方客户端的当前连接。参数、任务、控制与地面站日志回放另行验证。</p>
    </section>
  );
}

type Reception = {
  record_id: string;
  station: { station_id: string; kind: string; position_enu_m: number[] };
  station_session: string;
  observed_at: string;
  clock_quality: string;
  event: { event_id: string; message_type: string; source: string; source_sequence: number };
};

export function StationObservations() {
  const { data, error, reload } = useArchive<{
    enabled: boolean;
    station_counts: Record<string, number>;
    unique_events: number;
    records: Reception[];
  }>("/api/v1/sitl-stations");
  return (
    <section className="panel research">
      <h2>Station Observation</h2>
      <p>SITL · REPLAY · MQTT 接收证据</p>
      <button onClick={reload}>刷新接收记录</button>
      {error && <p role="alert">无法读取接收记录。</p>}
      {data && (
        <>
          <p>{data.enabled ? "独立观测站已启用" : "独立观测站未启用"} · {data.unique_events} 个唯一源事件</p>
          <ul>{Object.entries(data.station_counts).map(([name,n]) => <li key={name}>{name} · {n} 次接收</li>)}</ul>
          <div className="mavlink-scroll">
            <table>
              <thead><tr><th>观测站 / 类型</th><th>地面站位置 ENU</th><th>设备 / 消息</th><th>站点收件 UTC</th><th>站点会话 / 源事件</th></tr></thead>
              <tbody>{data.records.map((r) => (
                <tr key={r.record_id}>
                  <td>{r.station.station_id} · {r.station.kind}</td>
                  <td>{r.station.position_enu_m.map((n) => n.toFixed(1)).join(", ")}</td>
                  <td>{r.event.source} · {r.event.message_type} #{r.event.source_sequence}</td>
                  <td>{r.observed_at} · {r.clock_quality}</td>
                  <td>{r.station_session.slice(0, 8)} / {r.event.event_id}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          <p>站点位置描述站点自身。每次收件保留来源，位置可信度仍由设备观测及其证据决定。</p>
        </>
      )}
    </section>
  );
}

export type Meta = {
  log_id: string;
  experiment_id: string;
  vehicle_id: string;
  source_id: string;
  firmware_version: string | null;
  format: string;
  timestamp_basis: string;
  file_hash: string;
  data_provenance: string;
  coordinate_frame: string | null;
  parsing_status: string;
  issues: string[];
  topics: { name: string; fields: string[]; sample_count: number }[];
};
type Point = { seconds: number | null; topic: string; fields: Record<string, unknown> };

export function Plot({ points, label, cursor, valueRange, breakAfterSeconds }: {
  points: [number, number][]; label: string; cursor?: number; valueRange?: readonly [number, number]; breakAfterSeconds?: number;
}) {
  const trace = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = trace.current?.getContext("2d");
    if (!context) return;
    context.clearRect(0, 0, 640, 180);
    if (!points.length) return;
    const x = points.map(([value]) => value), y = points.map(([,value]) => value);
    const minX = Math.min(...x), maxX = Math.max(...x);
    const [minY, maxY] = valueRange ?? [Math.min(...y), Math.max(...y)];
    const toX = (n: number) => 24 + (n - minX) / (maxX - minX || 1) * 592;
    const toY = (n: number) => 148 - (n - minY) / (maxY - minY || 1) * 119;
    context.strokeStyle = "#97aaa6";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(24, 29);
    context.lineTo(24, 150);
    context.lineTo(616, 150);
    context.stroke();
    context.fillStyle = "#45605e";
    context.font = "13px sans-serif";
    context.fillText(maxY.toFixed(1), 29, 19);
    context.fillText(minY.toFixed(1), 29, 171);
    context.strokeStyle = "#24776d";
    context.lineWidth = 2.5;
    context.beginPath();
    points.forEach(([a,b], i) => i === 0 || (breakAfterSeconds !== undefined && a - points[i - 1][0] > breakAfterSeconds) ? context.moveTo(toX(a), toY(b)) : context.lineTo(toX(a), toY(b)));
    context.stroke();
    if (points.length === 1) {
      context.beginPath();
      context.arc(toX(x[0]), toY(y[0]), 3, 0, 2 * Math.PI);
      context.fillStyle = "#24776d";
      context.fill();
    }
    if (cursor !== undefined && cursor >= minX && cursor <= maxX) {
      context.strokeStyle = "#a74836";
      context.lineWidth = 1.5;
      context.beginPath();
      context.moveTo(toX(cursor), 25);
      context.lineTo(toX(cursor), 150);
      context.stroke();
    }
  }, [points, cursor, valueRange, breakAfterSeconds]);
  return <canvas ref={trace} width={640} height={180} aria-label={label} />;
}

function track(points: Point[]): [number, number][] {
  return points.flatMap(({ topic, fields }) => {
    const raw = topic === "GLOBAL_POSITION_INT";
    const pair = raw ? [Number(fields.lon) / 1e7, Number(fields.lat) / 1e7]
      : topic === "GPS" ? [Number(fields.Lng), Number(fields.Lat)]
      : topic.startsWith("vehicle_global_position/") ? [Number(fields.lon), Number(fields.lat)]
      : [];
    return pair.length === 2 && pair.every(Number.isFinite) ? [[pair[0], pair[1]]] : [];
  });
}

export function LogReview({ operator }: { operator: boolean }) {
  const { data, error, reload } = useArchive<{ enabled: boolean; logs: Meta[] }>(API + "/logs");
  const [selected, setSelected] = useState("");
  const [target, setTarget] = useState("");
  const [topic, setTopic] = useState("");
  const [field, setField] = useState("");
  const [cursor, setCursor] = useState(0);
  const [status, setStatus] = useState("");
  const [anchorStatus, setAnchorStatus] = useState("");
  const [matchedPoint, setMatchedPoint] = useState<Point>();
  const [points, setPoints] = useState<Point[]>([]);
  const log = data?.logs.find((r) => r.log_id === selected);
  useEffect(() => {
    if (!selected || !topic) return;
    const abort = new AbortController();
    fetch(API + "/logs/" + selected + "?topic=" + encodeURIComponent(topic), { signal: abort.signal })
      .then(async (res) => {
        if (!res.ok) throw Error();
        setPoints((await res.json()).points);
        setCursor(0);
      }).catch(() => { if (!abort.signal.aborted) setStatus("时间序列读取失败"); });
    return () => abort.abort();
  }, [selected, topic]);

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const input = new FormData(form);
    const body = input.get("file");
    if (!(body instanceof File) || !body.size) return;
    setStatus("正在解析");
    const params = new URLSearchParams();
    for (const key of ["experiment", "vehicle", "source"]) params.set(key,String(input.get(key)));
    const reply = await fetch(API + "/logs/" + input.get("format") + "?" + params, {
      method: "POST", headers: { "Content-Type": "application/octet-stream" }, body,
    }).catch(() => null);
    if (!reply?.ok) return setStatus("解析或导入失败。请检查格式、大小和权限。");
    const result: Meta = await reply.json();
    reload();
    setSelected(result.log_id);
    setTopic(result.topics[0]?.name ?? "");
    setField("");
    setStatus(result.parsing_status);
    form.reset();
  }

  function chooseLog(id: string) {
    setSelected(id);
    setField("");
    setPoints([]);
    setTopic(data?.logs.find((r) => r.log_id === id)?.topics[0]?.name ?? "");
  }

  async function correlate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const selectedTarget = data?.logs.find(r => r.log_id === target);
    const current = points[cursor]?.seconds;
    setMatchedPoint(undefined);
    if (!log || !selectedTarget || current == null) return setAnchorStatus("无法关联");
    const sourceSeconds = String(form.get("source_seconds") ?? "");
    const targetSeconds = String(form.get("target_seconds") ?? "");
    const uncertainty = String(form.get("uncertainty") ?? "");
    const provenance = String(form.get("provenance") ?? "");
    const anchor = sourceSeconds && targetSeconds && uncertainty && provenance ? {
      source_log_id: selected, target_log_id: target,
      source_basis: log.timestamp_basis, target_basis: selectedTarget.timestamp_basis,
      source_seconds: Number(sourceSeconds), target_seconds: Number(targetSeconds),
      uncertainty_seconds: Number(uncertainty), valid_radius_seconds: 10, provenance,
    } : null;
    const reply = await fetch(API + "/align", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source: selected, target, seconds: current, anchor }),
    }).catch(() => null);
    const result = reply?.ok ? await reply.json() : null;
    if (result?.status !== "anchored") return setAnchorStatus("无法关联");
    setAnchorStatus(result.seconds + " s ± " + result.uncertainty_seconds + " s");
    const match = await fetch(API + "/logs/" + target + "?limit=1&near=" + result.seconds).catch(() => null);
    if (match?.ok) {
      const sample: Point | undefined = (await match.json()).points[0];
      if (sample?.seconds != null && Math.abs(sample.seconds - result.seconds) <= result.uncertainty_seconds) {
        setMatchedPoint(sample);
      } else {
        setAnchorStatus(result.seconds + " s ± " + result.uncertainty_seconds + " s · 区间内无样本");
      }
    }
  }

  const values: [number, number][] = points.flatMap((r) => r.seconds !== null && typeof r.fields[field] === "number"
    ? [[r.seconds, r.fields[field] as number]] : []);
  const trajectory = track(points);
  return (
    <section className="panel research">
      <h2>Log Review / Replay</h2>
      <p>REPLAY · 离线日志</p>
      {error && <p role="alert">无法读取日志目录。</p>}
      {data && !data.enabled && <p>使用 make review 启用离线日志工作区。</p>}
      {data?.enabled && operator && (
        <form className="research-actions" onSubmit={upload}>
          <label>格式 <select name="format">{["ulog","dataflash","tlog","event","truth","video"].map(x => <option key={x}>{x}</option>)}</select></label>
          <label>仿真实验 <input name="experiment" maxLength={64} required /></label>
          <label>虚拟设备 <input name="vehicle" maxLength={64} required /></label>
          <label>日志来源 <input name="source" maxLength={64} required /></label>
          <label>日志文件 <input name="file" type="file" required /></label>
          <button>导入仿真日志</button>
        </form>
      )}
      {status && <p role="status">{status}</p>}
      {!!data?.logs.length && (
        <label>录制日志 <select value={selected} onChange={(e) => chooseLog(e.target.value)}>
          <option value="">选择</option>
          {data.logs.map((item) => <option key={item.log_id} value={item.log_id}>{item.experiment_id} · {item.vehicle_id} · {item.format}</option>)}
        </select></label>
      )}
      {log && (
        <>
          <p>{log.parsing_status} · {log.source_id} · {log.firmware_version ?? "固件未知"} · {log.timestamp_basis}</p>
          <p>{log.data_provenance} · {log.coordinate_frame ?? "坐标系按原始主题解释"} · SHA-256 {log.file_hash}</p>
          {log.issues.length > 0 && <p>{log.issues.join(" · ")}</p>}
          <div className="research-actions">
            <label>主题 <select value={topic} onChange={e => { setTopic(e.target.value); setField(""); }}>
              {log.topics.map(row => <option key={row.name} value={row.name}>{row.name}</option>)}
            </select></label>
            <label>数值字段 <select value={field} onChange={e => setField(e.target.value)}>
              <option value="">选择</option>
              {log.topics.find(row => row.name === topic)?.fields.map(key => <option key={key}>{key}</option>)}
            </select></label>
            {topic && <a href={API + "/logs/" + selected + "/csv?topic=" + encodeURIComponent(topic)}>导出 CSV</a>}
          </div>
          {values.length > 1 && <Plot points={values} label={field + " 时间序列"} />}
          {trajectory.length > 1 && <Plot points={trajectory} label="原始 WGS84 水平轨迹" />}
          {points.length > 0 && (
            <>
              <label>回放位置 <input type="range" min={0} max={points.length-1} value={cursor} onChange={e => { setCursor(Number(e.target.value)); setMatchedPoint(undefined); setAnchorStatus(""); }} /></label>
              <p>{points[cursor]?.seconds ?? "时间未知"} · {points[cursor]?.topic}</p>
              <pre>{JSON.stringify(points[cursor]?.fields, null, 2)}</pre>
            </>
          )}
          {data && data.logs.length > 1 && (
            <form className="research-actions" onSubmit={correlate}>
              <label>关联日志 <select required value={target} onChange={e => setTarget(e.target.value)}>
                <option value="">选择</option>
                {data.logs.filter(r => r.log_id !== selected).map(r => <option key={r.log_id} value={r.log_id}>{r.source_id} · {r.timestamp_basis}</option>)}
              </select></label>
              <label>源锚点 s <input type="number" step="any" name="source_seconds" /></label>
              <label>目标锚点 s <input type="number" step="any" name="target_seconds" /></label>
              <label>不确定度 s <input type="number" step="any" min="0" name="uncertainty" /></label>
              <label>同步依据 <input name="provenance" maxLength={200} /></label>
              <button>关联当前采样</button>
              {anchorStatus && <output>{anchorStatus}</output>}
            </form>
          )}
          {matchedPoint && <pre aria-label="关联日志样本">{JSON.stringify(matchedPoint, null, 2)}</pre>}
        </>
      )}
    </section>
  );
}

type Direction = [number, number, number];

function ModelOrientation({ axes }: { axes: Direction[] }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const context = canvas.current?.getContext("2d");
    if (!context) return;
    const project = ([east, north, up]: Direction) =>
      [150 + (east - north * 0.6) * 54, 100 - (up + north * 0.48) * 54];
    context.clearRect(0, 0, 300, 200);
    const draw = (vector: Direction, color: string, label: string) => {
      const [x, y] = project(vector);
      context.strokeStyle = color;
      context.fillStyle = color;
      context.beginPath();
      context.moveTo(150, 100);
      context.lineTo(x, y);
      context.stroke();
      context.fillText(label, x + 4, y - 4);
    };
    context.setLineDash([3, 4]);
    ([[1.45, 0, 0], [0, 1.45, 0], [0, 0, 1.45]] as Direction[]).forEach((v, i) =>
      draw(v, "#57696e", ["东", "北", "上"][i]));
    context.setLineDash([]);
    axes.forEach((v, i) => draw(v, ["#b24336", "#246f55", "#304f93"][i], ["前 +X", "左 +Y", "上 +Z"][i]));
  }, [axes]);
  return <canvas ref={canvas} width={300} height={200} aria-label="合成模型坐标轴预览" />;
}

export function SceneRegistration() {
  const { data } = useArchive<{ enabled: boolean; reference: {
    scene_id: string; longitude_deg: number; latitude_deg: number; elevation_m: number; vertical_datum: string;
  } }>(API + "/scene");
  const [result,setResult] = useState<{ status: string; reason?: string; coordinates?: number[]; model_axes_enu?: Direction[] }>();
  async function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = new FormData(event.currentTarget);
    const r = await fetch(API + "/scene", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        point: ["north","east","down"].map(key => Number(input.get(key))),
        source: "NED", target: String(input.get("target")), vertical_datum: String(input.get("datum")) || null,
        pose: [0,0,Number(input.get("yaw"))],
      }),
    }).catch(() => null);
    setResult(r?.ok ? await r.json() : { status: "unregistered", reason: "服务不可用" });
  }
  return (
    <section className="panel research">
      <h2>Scene Registration</h2>
      <p>REPLAY · 合成标定点</p>
      {data && <p>{data.reference.scene_id} · 原点 [{data.reference.longitude_deg}, {data.reference.latitude_deg}] · {data.reference.elevation_m} m · {data.reference.vertical_datum}</p>}
      <form className="research-actions" onSubmit={apply}>
        <label>北 m <input type="number" name="north" defaultValue={20} step="any" required /></label>
        <label>东 m <input type="number" name="east" defaultValue={10} step="any" required /></label>
        <label>下 m <input type="number" name="down" defaultValue={-5} step="any" required /></label>
        <label>朝向 ° <input type="number" name="yaw" defaultValue={90} step="any" required /></label>
        <label>高程基准 <select name="datum"><option>WGS84_ELLIPSOID</option><option value="">未知</option><option>ORTHOMETRIC</option></select></label>
        <label>目标坐标 <select name="target">{["ENU","WGS84","ECEF","EPSG:3857","GAZEBO_ENU"].map(x => <option key={x}>{x}</option>)}</select></label>
        <button disabled={!data?.enabled}>配准基准点</button>
      </form>
      {result && (
        <>
          <p role="status">{result.status === "registered" ? "已配准" : "无法配准"} {result.reason}</p>
          {result.coordinates && <p>{result.coordinates.map(x => x.toFixed(6)).join(", ")}</p>}
          {result.model_axes_enu && <>
            <p>模型 +X 指向（东、北、上）{result.model_axes_enu[0].map(x => x.toFixed(3)).join(", ")}</p>
            <ModelOrientation axes={result.model_axes_enu} />
          </>}
        </>
      )}
    </section>
  );
}
