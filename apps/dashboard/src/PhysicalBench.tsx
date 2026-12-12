import { FormEvent, useState } from "react";
import { useArchive } from "./OfflineReview";

const api = "/api/v1/review/physical-bench";
type Metrics = {
  offered: number | null;
  accepted_by_adapter: number | null;
  callback_received: number | null;
  queued: number | null;
  received: number | null;
  duplicate: number | null;
  reordered: number | null;
  invalid: number | null;
  queue_overflow: number | null;
  queue_remaining_at_stop: number | null;
  sqlite_integrity: boolean | null;
  sqlite_bytes: number | null;
  wal_bytes: number | null;
  cpu_seconds: number | null;
  peak_rss_kib: number | null;
  temperature_c_after: number[];
  disk_free_bytes: number | null;
  tcp_connect_ms: number[];
  interface_bytes_delta: { rx?: number; tx?: number } | null;
};
type BenchIndex = {
  entries: { experiment: string; source: string; transport: string }[];
};
type Bench = {
  experiment: string;
  correlation: {
    status: string;
    execution: string;
    acceptance: string;
    comparisons: {
      node: string;
      accepted_absent_from_ledger: number | null;
      persisted_outside_accepted: number | null;
    }[];
  };
  reports: {
    node: string;
    role: string;
    source: string;
    status: string;
    transport: string;
    device_model: string;
    node_session: string;
    source_session: string | null;
    system_version: string;
    seconds: number;
    started_at: string;
    ended_at: string;
    interface: string | null;
    sha256: string;
    build: {
      git_commit: string;
      build_id: string;
      software_version: string;
      signature: string;
    };
    metrics: Metrics;
  }[];
};

export function PhysicalBench({
  operator,
  openReplay,
}: {
  operator: boolean;
  openReplay: (key: string) => void;
}) {
  const catalogue = useArchive<BenchIndex>(api);
  const [transport, setTransport] = useState("");
  const [source, setSource] = useState("");
  const [experiment, setExperiment] = useState("");
  const [node, setNode] = useState("");
  const [message, setMessage] = useState("");
  const [uploading, setUploading] = useState(false);
  const detail = useArchive<Bench>(experiment ? api + "/" + experiment : api);
  const evidence =
    detail.data?.experiment === experiment ? detail.data : undefined;
  const report =
    evidence?.reports.find((item) => item.node === node) ??
    evidence?.reports[0];
  const counts = report?.metrics;
  const comparison = evidence?.correlation.comparisons.find(
    (item) => item.node === report?.node,
  );
  const experimentIds = Array.from(
    new Set(
      catalogue.data?.entries
        .filter(
          (entry) =>
            (!transport || entry.transport === transport) &&
            (!source || entry.source === source),
        )
        .map((entry) => entry.experiment),
    ),
  );

  function selectExperiment(id: string) {
    setExperiment(id);
    setNode("");
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file = new FormData(event.currentTarget).get("report");
    if (!(file instanceof File) || !file.size || file.size > 65536) {
      setMessage("请选择最多 64 KiB 的节点报告。");
      return;
    }
    setUploading(true);
    try {
      const response = await fetch(api, { method: "POST", body: file });
      if (!response.ok) {
        const reason =
          response.status === 409 ? "该节点已归档其他报告" : "请检查格式及权限";
        setMessage("导入失败 · " + reason);
        return;
      }
      const result = await response.json();
      setMessage(result.duplicate ? "此报告已归档。" : "报告已归档。");
      setTransport("");
      setSource("");
      selectExperiment(result.experiment);
      catalogue.reload();
      detail.reload();
    } catch {
      setMessage("无法连接报告服务。");
    } finally {
      setUploading(false);
    }
  }

  return (
    <div>
      <p>REPLAY · 台架证据 · 跨节点单向时延、协议 RTT 和实际网络丢失率未知</p>
      {catalogue.error && (
        <p role="alert">台架归档不可用。请启动 Review 配置。</p>
      )}
      {operator && (
        <form onSubmit={upload} className="research-actions">
          <label>
            台架报告{" "}
            <input
              type="file"
              name="report"
              accept=".json,application/json"
              required
            />
          </label>
          <button disabled={uploading}>导入报告</button>
        </form>
      )}
      <p role="status">{message}</p>
      <div className="research-actions">
        <label>
          台架协议{" "}
          <select
            value={transport}
            onChange={(event) => {
              setTransport(event.target.value);
              selectExperiment("");
            }}
          >
            <option value="">全部协议</option>
            <option value="mqtt">MQTT</option>
            <option value="zenoh">Zenoh</option>
          </select>
        </label>
        <label>
          证据来源{" "}
          <select
            value={source}
            onChange={(event) => {
              setSource(event.target.value);
              selectExperiment("");
            }}
          >
            <option value="">全部来源</option>
            <option value="SYNTHETIC_SOFTWARE_ONLY">合成软件实验</option>
            <option value="PHYSICAL_LAN_SYNTHETIC_PAYLOAD">
              实机局域网 · 合成消息
            </option>
            <option value="PHYSICAL_SENSOR_OBSERVATION">实机传感器观测</option>
            <option value="RECORDED_DATA">历史记录</option>
          </select>
        </label>
        <label>
          台架实验{" "}
          <select
            value={experiment}
            onChange={(event) => selectExperiment(event.target.value)}
          >
            <option value="">选择实验</option>
            {experimentIds.map((id) => (
              <option key={id}>{id}</option>
            ))}
          </select>
        </label>
        {evidence && (
          <>
            <label>
              观测节点{" "}
              <select
                value={report?.node ?? ""}
                onChange={(event) => setNode(event.target.value)}
              >
                {evidence.reports.map((item) => (
                  <option key={item.node} value={item.node}>
                    {item.role} · {item.node}
                  </option>
                ))}
              </select>
            </label>
            <button onClick={() => openReplay("bench:" + experiment)}>
              打开台架回放
            </button>
          </>
        )}
      </div>
      {experiment && detail.error && <p role="alert">无法读取该实验。</p>}
      {report && counts && (
        <>
          <p>
            {report.source} · {report.status} · {report.transport.toUpperCase()}{" "}
            · {report.device_model}
          </p>
          <p>
            {report.system_version} · {report.interface ?? "未知接口"} ·{" "}
            {report.seconds.toFixed(1)} s · 关联 {evidence?.correlation.status}{" "}
            · 账本验收 {evidence?.correlation.acceptance}
          </p>
          <p>
            <time>{report.started_at}</time> 至 <time>{report.ended_at}</time> ·
            节点会话 {report.node_session}
          </p>
          <dl>
            {Object.entries({
              发送尝试: counts.offered,
              适配器接受: counts.accepted_by_adapter,
              接收回调: counts.callback_received,
              接收入队: counts.queued,
              持久化接收记录: counts.received,
              唯一原始事件:
                counts.received === null || counts.duplicate === null
                  ? null
                  : counts.received - counts.duplicate,
              重复接收: counts.duplicate,
              乱序原始事件: counts.reordered,
              无效记录: counts.invalid,
              队列溢出: counts.queue_overflow,
              停止时积压: counts.queue_remaining_at_stop,
              已接受但账本未见: comparison?.accepted_absent_from_ledger,
              接收端额外事件: comparison?.persisted_outside_accepted,
              "SQLite 完整性":
                counts.sqlite_integrity === null
                  ? null
                  : counts.sqlite_integrity
                    ? "PASS"
                    : "FAIL",
              "SQLite / WAL 字节":
                counts.sqlite_bytes === null
                  ? null
                  : counts.sqlite_bytes + " / " + counts.wal_bytes,
              "剩余存储（字节）": counts.disk_free_bytes,
              "接口接收（字节）": counts.interface_bytes_delta?.rx,
              "接口发送（字节）": counts.interface_bytes_delta?.tx,
              "进程 CPU 秒": counts.cpu_seconds?.toFixed(2),
              "进程峰值 RSS（KiB）": counts.peak_rss_kib,
              "末次温度（°C）": counts.temperature_c_after.join(", ") || null,
              "TCP 连接诊断（ms）":
                counts.tcp_connect_ms
                  .map((value) => value.toFixed(2))
                  .join(", ") || null,
            }).map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value ?? "UNKNOWN"}</dd>
              </div>
            ))}
          </dl>
          <p>
            TCP 诊断包含地址解析与连接建立。接收端共享 Broker 时存在共同故障点。
          </p>
          <p>
            版本 {report.build.software_version} · 构建 {report.build.build_id}{" "}
            · {report.build.signature}
          </p>
          <p>
            Git <code>{report.build.git_commit}</code> · 报告 SHA-256{" "}
            <code>{report.sha256}</code>
          </p>
        </>
      )}
    </div>
  );
}
