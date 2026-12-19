import { FormEvent, useState } from "react";

type View = {
  mode: string;
  summary?: { at?: string; data: Record<string, unknown> };
};

const columns = [
  ["disk_free_bytes", "可用容量"],
  ["disk_total_bytes", "总容量"],
  ["raw_bytes", "原始文件"],
  ["sqlite_wal_bytes", "数据库/WAL"],
  ["time_index_bytes", "时间索引"],
  ["buffered_bytes", "待写缓冲"],
  ["raw_bytes_per_hour_estimate", "原始数据/小时（估计）"],
  ["raw_bytes_per_day_estimate", "原始数据/日（估计）"],
] as const;

const present = (value: unknown, unit = "") =>
  typeof value === "number"
    ? value.toLocaleString() + unit
    : typeof value === "string"
      ? value
      : "UNKNOWN";

export function EdgeStorageSummary() {
  const [node, setNode] = useState("");
  const [reported, setReported] = useState("");
  const [collectors, setCollectors] = useState<Record<string, View>>({});
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function fetchStorage(event: FormEvent) {
    event.preventDefault();
    setCollectors({});
    setReported("");
    setError("");
    setLoading(true);
    try {
      const reply = await fetch(
        "/api/v1/telemetry-observation/live?node_id=" +
          encodeURIComponent(node),
      );
      if (!reply.ok) throw Error("读取边缘摘要失败 " + reply.status);
      const body = (await reply.json()) as {
        node_id: string;
        collectors: Record<string, View>;
      };
      setReported(body.node_id);
      setCollectors(body.collectors);
    } catch (issue) {
      setError(String(issue));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section aria-label="边缘存储状态">
      <h3>边缘存储状态</h3>
      <form className="protocol-form" onSubmit={fetchStorage}>
        <label>
          边缘节点{" "}
          <input
            required
            pattern="[a-z0-9][a-z0-9-]{0,62}"
            value={node}
            onChange={(e) => setNode(e.target.value)}
          />
        </label>
        <button disabled={loading}>读取存储摘要</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {reported && <p>{reported} · 采集节点上报的存储摘要</p>}
      {Object.entries(collectors).map(([protocol, view]) => {
        const data = view.summary?.data ?? {};
        const ratio =
          typeof data.raw_bytes === "number" &&
          data.raw_bytes > 0 &&
          typeof data.sqlite_wal_bytes === "number" &&
          typeof data.time_index_bytes === "number"
            ? (
                (data.sqlite_wal_bytes + data.time_index_bytes) /
                data.raw_bytes
              ).toFixed(2)
            : "UNKNOWN";
        return (
          <details key={protocol}>
            <summary>
              {protocol.toUpperCase()} · {view.mode} ·{" "}
              {view.summary?.at ?? "UNKNOWN"}
            </summary>
            <dl>
              {columns.map(([key, label]) => (
                <div key={key}>
                  <dt>{label}</dt>
                  <dd>{present(data[key], " B")}</dd>
                </div>
              ))}
              <div>
                <dt>索引/原始容量比</dt>
                <dd>{ratio}</dd>
              </div>
              <div>
                <dt>按原始数据速率估计剩余</dt>
                <dd>{present(data.remaining_s_raw_only, " s")}</dd>
              </div>
              <div>
                <dt>原始同步峰值</dt>
                <dd>{present(data.max_read_to_sync_ms, " ms")}</dd>
              </div>
              <div>
                <dt>超过 5 秒次数</dt>
                <dd>{present(data.durability_over_5000_ms)}</dd>
              </div>
              <div>
                <dt>保留策略状态</dt>
                <dd>{present(data.retention_state)}</dd>
              </div>
              <div>
                <dt>可用历史区间</dt>
                <dd>
                  {present(data.oldest_session_start)} —{" "}
                  {present(data.newest_session_end)}
                </dd>
              </div>
            </dl>
          </details>
        );
      })}
    </section>
  );
}
