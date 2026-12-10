import { useEffect, useState } from "react";
import type { Snapshot } from "./feed";

type Quantiles = { p50: number | null; p95: number | null; p99: number | null };
type Run = {
  mode: string;
  parameter_profile: { fixed_delay_ms: number; seed: number };
  sample_count: number;
  offered_payload_bytes: number;
  application_framing_or_udp_header_bytes: number | null;
  cpu_pct_harness: number;
  sampled_peak_rss_kib_harness: number;
  aoi_ms: Quantiles;
  metrics: {
    received_unique: number;
    offered_original: number;
    message_rate_hz: number;
    not_received_fraction: number;
    goodput_bytes_per_s: number;
    delay_ms: Quantiles;
  };
};
type Report = {
  platform: string;
  source: string;
  offered_seconds: number;
  offered_hz: number;
  results: Run[];
};
type MediaEvidence = {
  media: {
    frames_per_second: number;
    bitrate_bps: number;
    rtp_packets_lost: number | null;
    receiver_frames_dropped: number | null;
  };
  telemetry_only: { observationAgeMs: number }[];
  telemetry_with_video: { observationAgeMs: number }[];
};

type Formats = {
  results: {
    format: string;
    samples: number;
    bytes: number;
    encode_us: Quantiles;
    decode_us: Quantiles;
  }[];
};

function number(value: number | null | undefined, digits = 2) {
  return value === null || value === undefined ? "未知" : value.toFixed(digits);
}

export function ProtocolLab() {
  const [reports, setReports] = useState<Record<string, Report>>({});
  const [media, setMedia] = useState<MediaEvidence>();
  const [formats, setFormats] = useState<Formats>();
  const [workload, setWorkload] = useState("loopback");
  const [impaired, setImpaired] = useState(false);
  const [error, setError] = useState(false);
  useEffect(() => {
    const abort = new AbortController();
    fetch("/api/v1/protocol-lab/reports", { signal: abort.signal })
      .then(async (response) => {
        if (!response.ok) throw Error();
        const { reports } = await response.json();
        setMedia(reports["media-competition"]);
        setFormats(reports.formats);
        delete reports["media-competition"];
        delete reports.formats;
        setReports(reports);
      })
      .catch(() => {
        if (!abort.signal.aborted) setError(true);
      });
    return () => abort.abort();
  }, []);

  const report = reports[workload];
  const rows = report?.results.filter(
    (row) => !!row.parameter_profile.fixed_delay_ms === impaired,
  );
  return (
    <section className="panel research" aria-label="Protocol Lab">
      <div className="section-title">
        <h2>Protocol Lab</h2>
        <span>已归档实测</span>
      </div>
      {error && <p role="alert">无法读取实验报告。</p>}
      {report && (
        <>
          <div className="research-actions">
            <label>
              输入记录{" "}
              <select
                value={workload}
                onChange={(event) => setWorkload(event.target.value)}
              >
                <option value="loopback">合成姿态</option>
                {reports.historical && (
                  <option value="historical">SITL 历史录制</option>
                )}
              </select>
            </label>
            <label>
              网络条件{" "}
              <select
                value={impaired ? "impaired" : "baseline"}
                onChange={(event) =>
                  setImpaired(event.target.value === "impaired")
                }
              >
                <option value="baseline">回环正常</option>
                <option value="impaired">种子化软件故障</option>
              </select>
            </label>
          </div>
          <p>
            {report.platform} · {report.offered_seconds} s · {report.offered_hz}{" "}
            Hz · 种子 {rows?.[0]?.parameter_profile.seed}
          </p>
          <div className="mavlink-scroll">
            <table>
              <thead>
                <tr>
                  <th>传输与格式</th>
                  <th>唯一帧 / 注入</th>
                  <th>延迟样本</th>
                  <th>接收/s</th>
                  <th>P50 / P95 / P99 (ms)</th>
                  <th>AoI P95 (ms)</th>
                  <th>载荷字节</th>
                  <th>端点 CPU</th>
                  <th>RSS (MiB)</th>
                </tr>
              </thead>
              <tbody>
                {rows?.map((row) => (
                  <tr key={row.mode}>
                    <td>{row.mode}</td>
                    <td>
                      {row.metrics.received_unique} /{" "}
                      {row.metrics.offered_original}
                    </td>
                    <td>{row.sample_count}</td>
                    <td>{number(row.metrics.message_rate_hz, 1)}</td>
                    <td>
                      {[
                        row.metrics.delay_ms.p50,
                        row.metrics.delay_ms.p95,
                        row.metrics.delay_ms.p99,
                      ]
                        .map((n) => number(n, 3))
                        .join(" / ")}
                    </td>
                    <td>{number(row.aoi_ms.p95)}</td>
                    <td>{row.offered_payload_bytes}</td>
                    <td>{number(row.cpu_pct_harness)}%</td>
                    <td>
                      {number(row.sampled_peak_rss_kib_harness / 1024, 1)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>同一主机时钟；CPU 与内存覆盖测试端点。实验在命令行运行并归档。</p>
        </>
      )}
      {formats && (
        <section aria-label="数据格式实测">
          <h3>同一组姿态的编码开销</h3>
          <table>
            <thead>
              <tr>
                <th>格式</th>
                <th>样本</th>
                <th>字节 / 帧</th>
                <th>编码 P95 (µs)</th>
                <th>解码 P95 (µs)</th>
              </tr>
            </thead>
            <tbody>
              {formats.results.map((row) => (
                <tr key={row.format}>
                  <td>{row.format}</td>
                  <td>{row.samples}</td>
                  <td>{number(row.bytes / row.samples, 1)}</td>
                  <td>{number(row.encode_us.p95, 3)}</td>
                  <td>{number(row.decode_us.p95, 3)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {media && (
        <section aria-label="遥测与视频并发实验">
          <h3>遥测与视频并发实验</h3>
          <p>
            浏览器视频 {number(media.media.frames_per_second, 1)} fps ·{" "}
            {number(media.media.bitrate_bps / 1000, 1)} kbps · RTP 丢包{" "}
            {media.media.rtp_packets_lost ?? "未知"} · 解码后丢帧{" "}
            {media.media.receiver_frames_dropped ?? "未知"}
          </p>
          <p>
            遥测采样 {media.telemetry_only.length} 次（仅遥测） /{" "}
            {media.telemetry_with_video.length} 次（同时播放视频）
          </p>
        </section>
      )}
      {!error && !report && <p>等待已归档实验报告。</p>}
    </section>
  );
}

export function NetworkTopology({
  snapshot,
  now,
}: {
  snapshot: Snapshot;
  now: number;
}) {
  const [optional, setOptional] = useState({ sitl: "未知", media: "未知" });
  useEffect(() => {
    const abort = new AbortController();
    const read = (path: string) =>
      fetch("/api/v1/" + path, { signal: abort.signal })
        .then((response) => (response.ok ? response.json() : undefined))
        .catch(() => undefined);
    let timer = 0;
    async function update() {
      const [sitl, media] = await Promise.all([
        read("mavlink/live"),
        read("media/source"),
      ]);
      if (abort.signal.aborted) return;
      setOptional({
        sitl: !sitl
          ? "未知"
          : sitl.enabled
            ? sitl.online
              ? "近期收到 SITL 遥测"
              : "采集陈旧"
            : "未启用",
        media: !media
          ? "未知"
          : ({
              ready: "来源可用",
              unavailable: "来源不可用",
              disabled: "未启用",
            }[String(media.stream_status)] ?? "未知"),
      });
      timer = window.setTimeout(update, 5000);
    }
    void update();
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, []);
  return (
    <section className="panel research" aria-label="网络拓扑">
      <div className="section-title">
        <h2>网络拓扑</h2>
        <span>当前 MQTT 观测</span>
      </div>
      <p>
        中心 → MQTT 5 TLS ·{" "}
        {snapshot.broker_connected ? "订阅已确认" : "订阅断开"}
      </p>
      <table>
        <thead>
          <tr>
            <th>身份</th>
            <th>节点类型</th>
            <th>最近中心收件</th>
            <th>观测</th>
          </tr>
        </thead>
        <tbody>
          {snapshot.devices.map((node) => {
            const age = (now - Date.parse(node.received_at)) / 1000;
            return (
              <tr key={node.device_id}>
                <td>{node.device_id}</td>
                <td>
                  {
                    {
                      aircraft: "Robot",
                      fixed_station: "Fixed Station",
                      mobile_station: "Mobile Station",
                    }[node.kind]
                  }
                </td>
                <td>{node.received_at}</td>
                <td>
                  {age <= snapshot.stale_after_s ? "近期收件" : "陈旧"} ·{" "}
                  {node.link_path}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <p>
        SITL · {optional.sitl}　媒体 · {optional.media}
      </p>
      <p>
        Zenoh 使用独立实验网络。已验证的 Zenoh 链路和负载见 Protocol Lab 归档。
      </p>
    </section>
  );
}
