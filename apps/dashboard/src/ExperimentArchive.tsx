import { useEffect, useState } from "react";

type Summary = {
  experiment_id: string;
  name: string;
  scenario_id: string;
  state: string;
  seed: number;
  recorded_at: string;
  summary: {
    offered: number;
    received_unique: number;
    detections: number;
    false_alarms: number;
  };
};

type Position = {
  latitude_deg: number;
  longitude_deg: number;
  accuracy_m?: number;
};
type Detail = {
  experiment_id: string;
  world: {
    backend: string;
    simulation_time_s: number;
    ground_truth: { node_id: string; device_id: string; pose: Position }[];
  };
  navigation: Record<
    string,
    {
      tp: number;
      fp: number;
      tn: number;
      fn: number;
      precision: number | null;
      recall: number | null;
      false_alarm_rate: number | null;
      events: {
        at_s: number;
        assessment: { state: string; findings: { code: string }[] };
      }[];
    }
  >;
  station_observations: Record<
    string,
    {
      station_id: string;
      observed_position: Position | null;
      source: string;
      observation_id: string;
    }[]
  >;
  communication: Record<
    string,
    {
      delay_ms: { p50: number | null; p95: number | null; p99: number | null };
      one_way_clock: string;
      duplicate_rate: number | null;
      out_of_order_rate: number | null;
      aoi_s: number | null;
      goodput_bytes_per_s: number | null;
      windows: {
        end_s: number;
        message_rate_hz: number;
        aoi_s: number | null;
      }[];
    }
  >;
  reported_positions?: Record<string, Position | null>;
  reported_at_s?: Record<string, number | null>;
};

export function ExperimentArchive({
  revision,
  operator,
  onDuplicate,
}: {
  revision: string;
  operator: boolean;
  onDuplicate: (id: string) => void;
}) {
  const [items, setItems] = useState<Summary[]>([]),
    [compare, setCompare] = useState<string[]>([]);
  const [selected, setSelected] = useState(""),
    [detail, setDetail] = useState<Detail | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    void fetch("/api/v1/lab/experiments", { signal: abort.signal })
      .then(async (r) => {
        if (!r.ok) throw Error();
        const values = (await r.json()).experiments as Summary[];
        setItems(values);
        setSelected((old) =>
          values.some((v) => v.experiment_id === old)
            ? old
            : (values[0]?.experiment_id ?? ""),
        );
      })
      .catch(() => {
        if (!abort.signal.aborted) setError("实验历史暂不可用");
      });
    return () => abort.abort();
  }, [revision]);
  useEffect(() => {
    if (!selected) return;
    const abort = new AbortController();
    setDetail(null);
    void fetch("/api/v1/lab/experiments/" + selected, { signal: abort.signal })
      .then(async (r) => {
        if (!r.ok) throw Error();
        setDetail(await r.json());
        setError("");
      })
      .catch(() => {
        if (!abort.signal.aborted) setError("无法读取实验评估");
      });
    return () => abort.abort();
  }, [selected, revision]);
  if (!items.length) return error ? <p role="alert">{error}</p> : null;
  const chosen = items.filter((row) => compare.includes(row.experiment_id));
  return (
    <section className="panel research">
      <h2>实验历史</h2>
      <label>
        实验{" "}
        <select value={selected} onChange={(e) => setSelected(e.target.value)}>
          {items.map((row) => (
            <option key={row.experiment_id} value={row.experiment_id}>
              {row.name} · {row.state} · {row.experiment_id.slice(0, 8)}
            </option>
          ))}
        </select>
      </label>
      {selected && (
        <div className="research-actions">
          {operator && (
            <button onClick={() => onDuplicate(selected)}>复制实验配置</button>
          )}
          <button
            onClick={() =>
              setCompare((rows) => [...new Set([...rows, selected])].slice(-2))
            }
          >
            加入对比
          </button>
          <a
            href={"/api/v1/lab/experiments/" + selected}
            download={selected + ".json"}
          >
            JSON
          </a>
          <a href={"/api/v1/lab/experiments/" + selected + "/csv"}>CSV</a>
        </div>
      )}
      {error && <p role="alert">{error}</p>}
      {chosen.length > 0 && (
        <table aria-label="实验对比">
          <thead>
            <tr>
              <th>实验</th>
              <th>种子</th>
              <th>原始包接收 / 投递</th>
              <th>检出</th>
              <th>误报</th>
            </tr>
          </thead>
          <tbody>
            {chosen.map((row) => (
              <tr key={row.experiment_id}>
                <td>
                  {row.scenario_id} · {row.experiment_id.slice(0, 8)}
                </td>
                <td>{row.seed}</td>
                <td>
                  {row.summary.received_unique} / {row.summary.offered}
                </td>
                <td>{row.summary.detections}</td>
                <td>{row.summary.false_alarms}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {detail && (
        <>
          <h3>Network Lab · SIMULATION</h3>
          <table>
            <thead>
              <tr>
                <th>节点</th>
                <th>单向 P50 / P95 / P99 ms</th>
                <th>AoI s</th>
                <th>重复 / 乱序</th>
                <th>有效字节/s</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(detail.communication).map(([node, q]) => (
                <tr key={node}>
                  <td>{node}</td>
                  <td>
                    {[q.delay_ms.p50, q.delay_ms.p95, q.delay_ms.p99]
                      .map((x) => x ?? "—")
                      .join(" / ")}
                  </td>
                  <td>{q.aoi_s ?? "—"}</td>
                  <td>
                    {q.duplicate_rate ?? "—"} / {q.out_of_order_rate ?? "—"}
                  </td>
                  <td>{q.goodput_bytes_per_s ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <details>
            <summary>AoI 和速率窗口</summary>
            {Object.entries(detail.communication).map(([node, q]) => (
              <div key={node}>
                <h3>{node}</h3>
                <ul>
                  {q.windows.map((w) => (
                    <li key={w.end_s}>
                      {w.end_s}s · AoI {w.aoi_s ?? "未知"} · {w.message_rate_hz}{" "}
                      条/s
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </details>
          <h3>Navigation Lab · SIMULATION</h3>
          <p>
            {detail.world.backend} · 虚拟时间 {detail.world.simulation_time_s} s
          </p>
          <table>
            <thead>
              <tr>
                <th>目标</th>
                <th>仿真真实位置</th>
                <th>设备上报位置</th>
                <th>TP / FP / TN / FN</th>
              </tr>
            </thead>
            <tbody>
              {detail.world.ground_truth.map((row) => {
                const n = detail.navigation[row.node_id];
                const reported = detail.reported_positions?.[row.node_id];
                return (
                  <tr key={row.node_id}>
                    <td>{row.device_id}</td>
                    <td>{coordinates(row.pose)}</td>
                    <td>
                      {reported
                        ? coordinates(reported) +
                          " @ " +
                          (detail.reported_at_s?.[row.node_id] ?? "—") +
                          " s"
                        : "未知"}
                    </td>
                    <td>{n ? [n.tp, n.fp, n.tn, n.fn].join(" / ") : "—"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <details>
            <summary>站点证据与异常时间线</summary>
            {Object.entries(detail.station_observations).map(
              ([node, observations]) => (
                <ul key={node}>
                  {observations.map((row) => (
                    <li key={row.observation_id}>
                      {row.station_id} → {node} · {row.source} ·{" "}
                      {row.observed_position
                        ? coordinates(row.observed_position) +
                          " ±" +
                          row.observed_position.accuracy_m +
                          " m"
                        : "未知"}
                    </li>
                  ))}
                </ul>
              ),
            )}
            {Object.entries(detail.navigation).map(([node, n]) => (
              <ul key={node}>
                {n.events.map((event, i) => (
                  <li key={i}>
                    {node} · {event.at_s}s · {event.assessment.state} ·{" "}
                    {event.assessment.findings.map((f) => f.code).join(", ")}
                  </li>
                ))}
              </ul>
            ))}
          </details>
        </>
      )}
    </section>
  );
}

function coordinates(p: Position) {
  return p.latitude_deg.toFixed(6) + "°, " + p.longitude_deg.toFixed(6) + "°";
}
