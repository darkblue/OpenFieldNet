import { LocalObservationReview } from "./TelemetryObservation";
import { useEffect, useState } from "react";
import { ExperimentArchive } from "./ExperimentArchive";
import { age, type Device, type Snapshot } from "./feed";

export function NetworkPanel({
  snapshot,
  now,
}: {
  snapshot: Snapshot;
  now: number;
}) {
  const [metrics, setMetrics] = useState("");
  const [node, selectNode] = useState("");
  const [trend, setTrend] = useState<{
    time_since_reception_s: number | null;
    windows: {
      start_at: string;
      stored_message_rate_hz: number;
      complete: boolean;
    }[];
  } | null>(null);
  useEffect(() => {
    if (!node) return;
    const abort = new AbortController();
    const read = async () => {
      try {
        const r = await fetch("/api/v1/network/" + encodeURIComponent(node), {
          signal: abort.signal,
        });
        if (r.ok) setTrend(await r.json());
      } catch {}
    };
    void read();
    const t = setInterval(read, 5000);
    return () => {
      abort.abort();
      clearInterval(t);
    };
  }, [node]);
  useEffect(() => {
    let valid = true;
    const read = async () => {
      try {
        const r = await fetch("/metrics");
        if (valid && r.ok) setMetrics(await r.text());
      } catch {
        if (valid) setMetrics("");
      }
    };
    void read();
    const id = setInterval(read, 3000);
    return () => {
      valid = false;
      clearInterval(id);
    };
  }, []);
  const counters = Object.fromEntries(
    [
      ...metrics.matchAll(/^ofn_samples_total\{outcome="([^"]+)"\} (\S+)/gm),
    ].map((x) => [x[1], Number(x[2])]),
  );
  return (
    <section className="panel research">
      <h2>网络监控</h2>
      <p>
        模拟节点 → MQTT Broker → 中心 → Dashboard · Broker{" "}
        {snapshot.broker_connected ? "已连接" : "已断开"}
      </p>
      <p>
        中心累计入库 {counters.committed ?? "—"} · 重复{" "}
        {counters.duplicate ?? "—"} · 队列丢弃 {counters.queue_full ?? "—"}
      </p>
      <table>
        <thead>
          <tr>
            <th>节点</th>
            <th>模拟路径</th>
            <th>遥测龄</th>
            <th>发送至接收时差（时钟未验证）</th>
          </tr>
        </thead>
        <tbody>
          {snapshot.devices.map((d) => (
            <tr key={d.device_id}>
              <td>{d.node_id ?? d.device_id}</td>
              <td>{d.link_path}</td>
              <td>{age(d, now)?.toFixed(1) ?? "未知"}</td>
              <td>
                {d.sent_at
                  ? Math.round(
                      Date.parse(d.received_at) - Date.parse(d.sent_at),
                    ) + " ms"
                  : "未知"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <label>
        查看节点入库速率{" "}
        <select
          value={node}
          onChange={(e) => {
            setTrend(null);
            selectNode(e.target.value);
          }}
        >
          <option value="">请选择节点</option>
          {snapshot.devices.map((d) => (
            <option key={d.device_id}>{d.device_id}</option>
          ))}
        </select>
      </label>
      {trend && (
        <ul>
          {trend.windows.map((w) => (
            <li key={w.start_at}>
              {w.start_at.slice(11, 19)} UTC ·{" "}
              {w.stored_message_rate_hz.toFixed(1)} 条/s
              {w.complete ? "" : " · 窗口覆盖不完整"}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

type TerrainReport = {
  state: string;
  contains_nodata: boolean;
  reasons?: string[];
  minimum_clearance_m: number;
  terrain: {
    source: string;
    version: string;
    resolution_m: number;
    vertical_datum: string;
  };
  profile: {
    x_m: number;
    y_m: number;
    elevation_m: number | null;
    altitude_m: number;
  }[];
};
export function TerrainPanel() {
  const [route, select] = useState("patrol"),
    [result, setResult] = useState<TerrainReport | null>(null),
    [error, setError] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    setResult(null);
    setError(false);
    void fetch("/api/v1/terrain/" + route, { signal: abort.signal })
      .then(async (r) => {
        if (!r.ok) throw Error();
        setResult(await r.json());
      })
      .catch(() => {
        if (!abort.signal.aborted) setError(true);
      });
    return () => abort.abort();
  }, [route]);
  return (
    <section className="panel research">
      <h2>合成地形与路线剖面</h2>
      <label>
        模拟路线{" "}
        <select value={route} onChange={(e) => select(e.target.value)}>
          <option value="patrol">巡视路线</option>
          <option value="return_candidate">返航候选</option>
        </select>
      </label>
      {error && <p role="alert">地形服务不可用</p>}
      {result && (
        <>
          <p>
            {
              (
                {
                  CONFLICT: "地形净空不足",
                  UNKNOWN: "数据缺失，无法评估",
                  CLEARANCE_MET: "所采样点满足模拟净空阈值",
                } as Record<string, string>
              )[result.state]
            }{" "}
            · {result.minimum_clearance_m} m
          </p>
          <p>
            {result.terrain.source} / v{result.terrain.version} ·{" "}
            {result.terrain.resolution_m} m · {result.terrain.vertical_datum}
            {result.contains_nodata ? " · 含缺失栅格" : ""}
            {result.reasons?.length ? " · " + result.reasons.join(" / ") : ""}
          </p>
          <p>
            合成高程与模拟路线使用同一基准。建筑、电线和临时障碍物需要独立数据。
          </p>
          <svg
            className="profile-chart"
            viewBox="0 0 670 210"
            role="img"
            aria-label="合成地形高程与路线剖面"
          >
            <path
              d="M30 175 H640 M30 18 V175"
              stroke="currentColor"
              fill="none"
            />
            {result.profile.map((p, i) => {
              const x = 30 + (i * 610) / Math.max(1, result.profile.length - 1);
              return (
                <g key={i}>
                  {p.elevation_m === null ? (
                    <line x1={x} x2={x} y1={25} y2={175} stroke="#d7ba8d" />
                  ) : (
                    <line
                      x1={x}
                      x2={x}
                      y1={175}
                      y2={175 - p.elevation_m * 0.85}
                      stroke="#658d58"
                      strokeWidth={3}
                    />
                  )}
                  <circle
                    cx={x}
                    cy={175 - p.altitude_m * 0.85}
                    r={1.4}
                    fill="#283e74"
                  />
                </g>
              );
            })}
            <text x="34" y="200" fontSize="13">
              取样方向 →　绿色：高程　蓝色：路线　浅棕：缺失
            </text>
          </svg>
        </>
      )}
    </section>
  );
}

type LabState = {
  state: string;
  experiment_id: string;
  recorded_at: string;
  simulation_time_s: number;
  config: {
    name: string;
    duration_s: number;
    nodes: { node_id: string; hz: number }[];
  };
  nodes: Record<string, { pending: number; counters: Record<string, number> }>;
};
export function LabPanel({ operator }: { operator: boolean }) {
  const [result, setResult] = useState<LabState | null>(null),
    [draft, setDraft] = useState(""),
    [message, setMessage] = useState("");
  const [fixtures, setFixtures] = useState<
    ({ scenario_id: string; name: string } & Record<string, unknown>)[]
  >([]);
  useEffect(() => {
    const abort = new AbortController();
    void fetch("/api/v1/lab/fixtures", { signal: abort.signal })
      .then(async (r) => {
        if (r.ok) setFixtures((await r.json()).fixtures);
      })
      .catch(() => {});
    return () => abort.abort();
  }, []);
  async function request(action?: string, payload: unknown = {}) {
    try {
      const r = await fetch(
        action ? "/api/v1/lab/" + action : "/api/v1/lab",
        action
          ? {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(payload),
            }
          : {},
      );
      if (!r.ok)
        throw Error(r.status === 422 ? "场景配置或状态转换无效" : "请求未完成");
      const data = await r.json();
      setResult(data);
      setMessage("");
      if (!action || action === "load" || action === "duplicate")
        setDraft(JSON.stringify(data.config, null, 2));
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "场景服务不可用");
    }
  }
  useEffect(() => {
    void request();
  }, []);
  function save() {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(result, null, 2)], { type: "application/json" }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "openfieldnet-scenario.json";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return (
    <>
      <section className="panel research">
        <h2>仿真实验室</h2>
        <p>
          独立的合成数据包实验 · {result?.state ?? "等待控制器"} · 模拟时间{" "}
          {result?.simulation_time_s ?? 0} s
        </p>
        {message && <p role="alert">{message}</p>}
        {operator && fixtures.length > 0 && (
          <label>
            标准场景{" "}
            <select
              defaultValue=""
              onChange={(e) => {
                const selected = fixtures.find(
                  (f) => f.scenario_id === e.target.value,
                );
                if (selected) setDraft(JSON.stringify(selected, null, 2));
              }}
            >
              <option value="">选择后确认加载</option>
              {fixtures.map((f) => (
                <option key={f.scenario_id} value={f.scenario_id}>
                  {f.scenario_id} · {f.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {operator && result && (
          <div className="research-actions">
            {Object.entries({
              start: "启动 / 恢复",
              pause: "暂停",
              reset: "重置",
              end: "结束",
            }).map(([action, label]) => (
              <button key={action} onClick={() => void request(action)}>
                {label}
              </button>
            ))}
            <button
              disabled={result.state !== "running"}
              onClick={() =>
                void request("advance", {
                  target_s: Math.min(
                    result.simulation_time_s + 1,
                    result.config.duration_s,
                  ),
                })
              }
            >
              推进 1 秒
            </button>
            <button
              disabled={result.state !== "running"}
              onClick={() =>
                void request("advance", { target_s: result.config.duration_s })
              }
            >
              推进至结束
            </button>
          </div>
        )}
        {result && (
          <>
            <button onClick={save}>导出实验结果</button>
            <details>
              <summary>场景配置与节点</summary>
              <textarea
                aria-label="场景 JSON"
                rows={11}
                value={draft}
                readOnly={!operator}
                onChange={(e) => setDraft(e.target.value)}
              />
              {operator && (
                <button
                  onClick={() => {
                    try {
                      void request("load", JSON.parse(draft));
                    } catch {
                      setMessage("JSON 格式无效");
                    }
                  }}
                >
                  加载场景
                </button>
              )}
            </details>
            <pre>{JSON.stringify(result.nodes, null, 2)}</pre>
          </>
        )}
      </section>
      <details><summary>关联本地观测会话</summary><LocalObservationReview /></details>
      <ExperimentArchive
        revision={result?.recorded_at ?? ""}
        operator={operator}
        onDuplicate={(id) => void request("duplicate", { experiment_id: id })}
      />
    </>
  );
}
type Risk = {
  id: number;
  device_id: string;
  recorded_at: string;
  assessment: { state: string; findings: { code: string }[] };
};
type Observation = {
  observation_id: string;
  station_id: string;
  observed_device_id: string;
  observed_at: string;
  position_uncertainty_m: number;
  source: string;
  quality: string;
};
export function ReplayPanel() {
  const [risks, setRisks] = useState<Risk[]>([]);
  const [events, setEvents] = useState<Device[]>([]),
    [observations, setObservations] = useState<Observation[]>([]),
    [error, setError] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    async function load() {
      try {
        const options = { signal: abort.signal };
        const responses = await Promise.all([
          fetch("/api/v1/events", options),
          fetch("/api/v1/observations", options),
          fetch("/api/v1/navigation/events", options),
        ]);
        if (responses.some((r) => !r.ok)) throw Error();
        const [history, records, riskEvents] = await Promise.all(
          responses.map((r) => r.json()),
        );
        setEvents(history);
        setObservations(records);
        setRisks(riskEvents);
      } catch {
        if (!abort.signal.aborted) setError(true);
      }
    }
    void load();
    return () => abort.abort();
  }, []);
  return (
    <section className="panel research">
      <h2>事件回放</h2>
      {error && <p role="alert">历史服务不可用</p>}
      <h3>导航状态变化</h3>
      <ul>
        {risks.slice(0, 12).map((r) => (
          <li key={r.id}>
            {r.recorded_at} · {r.device_id} · {r.assessment.state} ·{" "}
            {r.assessment.findings.map((f) => f.code).join(", ")}
          </li>
        ))}
      </ul>
      <h3>近期原始遥测</h3>
      <ul>
        {events.slice(0, 25).map((d) => (
          <li key={d.device_id + "/" + d.generation + "/" + d.sequence}>
            {d.captured_at} · {d.device_id} · 序号 {d.sequence} ·{" "}
            {d.position_valid ? "明确有效" : "位置缺失或无效"}
          </li>
        ))}
      </ul>
      <h3>独立站点观测</h3>
      <ul>
        {observations.slice(0, 25).map((o) => (
          <li key={o.observation_id}>
            {o.observed_at} · {o.station_id} → {o.observed_device_id} · ±
            {o.position_uncertainty_m} m（站点自身） · {o.source}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function VideoPanel({
  device,
  now,
  operator,
}: {
  device: Device;
  now: number;
  operator: boolean;
}) {
  const [seconds, setSeconds] = useState(0);
  const [note, setNote] = useState("");
  const [status, setStatus] = useState<"loading" | "ready" | "interrupted">(
    "loading",
  );
  const [marks, setMarks] = useState<
    { annotation_id: string; frame_at: string; note: string }[]
  >([]);
  async function markFrame() {
    const r = await fetch("/api/v1/video/landmarks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        device_id: device.device_id,
        source_id: "synthetic-test-pattern",
        frame_at: new Date(frameAt).toISOString(),
        seconds_in_clip: seconds,
        note,
      }),
    }).catch(() => null);
    if (!r?.ok) {
      setError("地标记录未保存");
      return;
    }
    const mark = await r.json();
    setMarks((old) => [mark, ...old]);
    setNote("");
    setError("");
  }
  useEffect(() => {
    const abort = new AbortController();
    void fetch(
      "/api/v1/video/landmarks?device_id=" +
        encodeURIComponent(device.device_id),
      { signal: abort.signal },
    )
      .then(async (r) => {
        if (r.ok) setMarks(await r.json());
      })
      .catch(() => {});
    return () => abort.abort();
  }, [device.device_id]);
  const [clips, setClips] = useState<Device[]>([]);
  const [playback, setPlayback] = useState(0);
  const [error, setError] = useState("");
  const [anchor, setAnchor] = useState(() => Date.parse(device.captured_at));
  const frameAt = anchor + seconds * 1000;
  const nearest = clips.reduce<Device | null>(
    (best, row) =>
      !best ||
      Math.abs(Date.parse(row.captured_at) - frameAt) <
        Math.abs(Date.parse(best.captured_at) - frameAt)
        ? row
        : best,
    null,
  );
  const reference = nearest ?? device;
  const skew = (frameAt - Date.parse(reference.captured_at)) / 1000;
  async function loadHistory() {
    try {
      const r = await fetch(
        "/api/v1/events?device_id=" + encodeURIComponent(device.device_id),
      );
      if (!r.ok) throw Error();
      const history = ((await r.json()) as Device[]).filter(
        (row) =>
          row.clock_quality !== "unknown" &&
          row.generation === device.generation,
      );
      const beginning = history.at(-1);
      if (!beginning) throw Error();
      setClips(history);
      setAnchor(Date.parse(beginning.captured_at));
      setSeconds(0);
      setPlayback((value) => value + 1);
      setError("");
    } catch {
      setError("该设备暂无可对齐的遥测记录。");
    }
  }
  return (
    <section className="panel research">
      <h2>合成视频观察</h2>
      <video
        key={playback}
        controls
        preload="metadata"
        onCanPlay={() => setStatus("ready")}
        onWaiting={() => setStatus("interrupted")}
        onError={() => setStatus("interrupted")}
        src="/fixtures/synthetic-video.webm"
        onTimeUpdate={(e) => setSeconds(e.currentTarget.currentTime)}
      />
      <button onClick={() => void loadHistory()}>与近期遥测回放对齐</button>
      {error && <p role="alert">{error}</p>}
      <p>
        测试图样 · 帧时间 {new Date(frameAt).toISOString()} ·{" "}
        {now - frameAt > 5000
          ? "帧数据陈旧"
          : "帧龄 " + Math.max(0, (now - frameAt) / 1000).toFixed(1) + " s"}
      </p>
      <p>
        遥测源 {reference.device_id} · 序号 {reference.sequence} ·{" "}
        {reference.clock_quality === "unknown"
          ? "对齐未知"
          : Math.abs(skew) > 1
            ? "时间不一致"
            : "采样时间相近"}{" "}
        · 偏差 {skew.toFixed(2)} s
      </p>
      <p>
        视频通道 HTTP · SIMULATION ·{" "}
        {status === "ready"
          ? "可播放"
          : status === "loading"
            ? "等待媒体"
            : "视频中断或缓冲"}
      </p>
      {reference.heading_deg !== undefined && (
        <p>
          遥测姿态 · 航向 {reference.heading_deg.toFixed(1)}° · 俯仰{" "}
          {reference.pitch_deg?.toFixed(1)}° · 横滚{" "}
          {reference.roll_deg?.toFixed(1)}°
        </p>
      )}
      {operator && (
        <div className="research-actions">
          <input
            value={note}
            aria-label="画面地标备注"
            maxLength={240}
            onChange={(ev) => setNote(ev.target.value)}
          />
          <button
            onClick={() => void markFrame()}
            disabled={!note.trim() || status !== "ready"}
          >
            标注当前画面
          </button>
        </div>
      )}
      {marks.length > 0 && (
        <details>
          <summary>人工视频观察</summary>
          <ul>
            {marks.map((mark) => (
              <li key={mark.annotation_id}>
                {mark.frame_at} · {mark.note}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
