import { useState } from "react";
import { Plot } from "./OfflineReview";

type Frame = {
  host_monotonic_ns?: string;
  monotonic_timestamp_ns?: string;
  sequence_number: number;
  checksum_status: string;
  channels_raw?: number[];
  uplink_rssi1_raw?: number;
  uplink_rssi2_raw?: number;
  downlink_rssi_raw?: number;
  uplink_lq_percent?: number;
  downlink_lq_percent?: number;
  uplink_snr_db?: number;
  downlink_snr_db?: number;
  active_antenna?: number;
  rf_mode_raw?: number;
  reported_tx_power_raw?: number;
  host_utc?: string;
  data_quality?: string;
};
type Archive = {
  protocol?: string;
  node_id: string;
  receiver_id: string;
  boot_id: string;
  session_id: string;
  source_mode?: string;
  build?: { build_id?: string; git_commit?: string; version?: string };
  next_start?: number | null;
  records: Frame[];
  summary?: {
    state?: string;
    bytes_received?: number;
    bytes_durable?: number;
    checksum_failures?: number;
    crc_error_frames?: number;
    crc_ok_frames?: number;
    valid_frames?: number;
    dropped_bytes?: number;
    messages?: Record<string, number>;
    host_clock_steps?: number;
  };
  events?: { event: string; host_utc?: string }[];
  segments?: { file: string; sha256: string }[];
};
const safe = (x: unknown) => typeof x === "number" && Number.isFinite(x);
const ns = (frame: Frame) => {
  const stamp = frame.host_monotonic_ns ?? frame.monotonic_timestamp_ns;
  return typeof stamp === "string" && /^\d{1,20}$/.test(stamp)
    ? BigInt(stamp)
    : null;
};

async function archive(
  file: File,
  protocol: "crsf" | "gnss",
): Promise<Archive> {
  if (file.size > 16 * 1024 * 1024)
    throw Error("文件超过 16 MiB，缩小 CLI 导出分页");
  const input = JSON.parse(await file.text());
  if (
    typeof input !== "object" ||
    !input ||
    (input.protocol ?? "gnss") !== protocol ||
    !Array.isArray(input.records) ||
    input.records.length > 5000 ||
    !["node_id", "receiver_id", "session_id", "boot_id"].every(
      (k) => typeof input[k] === "string",
    ) ||
    !input.records.every(
      (frame: Frame) => frame && Number.isSafeInteger(frame.sequence_number),
    )
  ) {
    throw Error("请选择对应协议的本地 JSON 导出页");
  }
  return input;
}

export function CrsfObservation() {
  const [crsf, setCrsf] = useState<Archive>();
  const [gnss, setGnss] = useState<Archive>();
  const [index, setIndex] = useState(0);
  const [channel, setChannel] = useState(0);
  const [fault, setFault] = useState("");
  async function load(file: File | undefined, protocol: "crsf" | "gnss") {
    if (!file) return;
    try {
      const result = await archive(file, protocol);
      if (protocol === "crsf") {
        setCrsf(result);
        setIndex(0);
      } else setGnss(result);
      setFault("");
    } catch (error) {
      setFault(error instanceof Error ? error.message : "无法读取导出文件");
    }
  }
  const rows = crsf?.records ?? [];
  const slices = rows
    .map(ns)
    .filter((value): value is bigint => value !== null);
  const start = slices[0];
  const end = slices[slices.length - 1];
  const frame = rows[index];
  const sameBoot = Boolean(
    gnss &&
    crsf &&
    crsf.boot_id &&
    crsf.boot_id === gnss.boot_id &&
    crsf.node_id === gnss.node_id,
  );
  const anchors = sameBoot
    ? gnss!.records
        .map(ns)
        .filter(
          (value): value is bigint =>
            value !== null &&
            start !== undefined &&
            value >= start &&
            value <= end,
        )
    : [];
  const seconds = (value: bigint) =>
    start === undefined ? 0 : Number(value - start) / 1e9;
  const stamp = frame ? ns(frame) : null;
  const cursor = stamp === null ? undefined : seconds(stamp);
  const tracks = [
    {
      label: `通道 ${channel + 1} · 原始 11 位值`,
      value: (row: Frame) =>
        Array.isArray(row.channels_raw) ? row.channels_raw[channel] : undefined,
    },
    {
      label: "上行 RSSI1 · 设备原始值 (−dBm)",
      value: (row: Frame) => row.uplink_rssi1_raw,
    },
    {
      label: "上行 RSSI2 · 设备原始值 (−dBm)",
      value: (row: Frame) => row.uplink_rssi2_raw,
    },
    {
      label: "下行 RSSI · 设备原始值 (−dBm)",
      value: (row: Frame) => row.downlink_rssi_raw,
    },
    { label: "上行 LQ · %", value: (row: Frame) => row.uplink_lq_percent },
    { label: "下行 LQ · %", value: (row: Frame) => row.downlink_lq_percent },
    { label: "上行 SNR · dB", value: (row: Frame) => row.uplink_snr_db },
    { label: "下行 SNR · dB", value: (row: Frame) => row.downlink_snr_db },
  ];
  return (
    <section className="panel research">
      <h2>CRSF Observation</h2>
      <p>本机历史文件。导出与校验使用 ofn-crsf，页面显示随导出提供的摘要。</p>
      <div className="research-actions">
        <label>
          导入 CRSF 历史{" "}
          <input
            type="file"
            accept=".json"
            onChange={(e) => void load(e.target.files?.[0], "crsf")}
          />
        </label>
        <label>
          关联 GNSS 历史{" "}
          <input
            type="file"
            accept=".json"
            onChange={(e) => void load(e.target.files?.[0], "gnss")}
          />
        </label>
      </div>
      {fault && <p role="alert">{fault}</p>}
      {crsf && (
        <>
          <p>
            {crsf.source_mode === "SYNTHETIC" ? "SYNTHETIC" : "RECORDED"} ·{" "}
            {crsf.node_id} / {crsf.receiver_id} ·{" "}
            {crsf.build?.version ?? "UNKNOWN"} /{" "}
            {crsf.build?.build_id ?? "UNKNOWN"}
          </p>
          <p>
            {crsf.session_id} · {crsf.summary?.state ?? "UNKNOWN"} ·{" "}
            {crsf.summary?.bytes_durable ?? "UNKNOWN"} 字节已同步 · CRC 正确{" "}
            {crsf.summary?.crc_ok_frames ?? "UNKNOWN"} · CRC 错误{" "}
            {crsf.summary?.crc_error_frames ?? "UNKNOWN"} · 未知帧{" "}
            {crsf.summary?.messages?.UNKNOWN ?? "UNKNOWN"}
          </p>
          <p>
            时间对齐{" "}
            {anchors.length
              ? `同机同次启动 · 单调时钟 ${anchors.length} 个 GNSS 读取点 · 时间不确定性未知`
              : "UNKNOWN"}{" "}
            · 主机时钟跳变 {crsf.summary?.host_clock_steps ?? "UNKNOWN"}
          </p>
          {rows.length > 0 && (
            <>
              <label>
                CRSF 帧{" "}
                <input
                  type="range"
                  min={0}
                  max={rows.length - 1}
                  value={index}
                  onChange={(e) => setIndex(Number(e.target.value))}
                />
              </label>
              <p>
                {frame?.host_utc ?? "UNKNOWN"} ·{" "}
                {frame?.checksum_status ?? "UNKNOWN"} · 天线{" "}
                {frame?.active_antenna ?? "UNKNOWN"} · RF mode{" "}
                {frame?.rf_mode_raw ?? "UNKNOWN"} · TX power 枚举{" "}
                {frame?.reported_tx_power_raw ?? "UNKNOWN"}
              </p>
              <label>
                通道{" "}
                <select
                  value={channel}
                  onChange={(e) => setChannel(Number(e.target.value))}
                >
                  {Array.from({ length: 16 }, (_, i) => (
                    <option key={i} value={i}>
                      {i + 1}
                    </option>
                  ))}
                </select>
              </label>
              {tracks.map((track) => {
                const points = rows.flatMap((row): [number, number][] => {
                  const time = ns(row),
                    value = track.value(row);
                  return time !== null &&
                    safe(value) &&
                    row.checksum_status === "OK"
                    ? [[seconds(time), value!]]
                    : [];
                });
                const stride = Math.max(1, Math.ceil(points.length / 750));
                return points.length ? (
                  <Plot
                    key={track.label}
                    label={track.label}
                    points={points.filter(
                      (_, i) => i % stride === 0 || i === points.length - 1,
                    )}
                    cursor={cursor}
                  />
                ) : null;
              })}
              {anchors.length > 0 && (
                <Plot
                  label="GNSS 读取证据 · 同一时间轴"
                  points={anchors.slice(0, 1000).map((t) => [seconds(t), 1])}
                  cursor={cursor}
                />
              )}
            </>
          )}
          <p>
            本页 {rows.length} 条
            {crsf.next_start != null
              ? ` · 下一页 --start ${crsf.next_start}`
              : ""}
          </p>
          <details>
            <summary>状态事件与分卷摘要</summary>
            <ul>
              {(Array.isArray(crsf.events) ? crsf.events : [])
                .slice(0, 1000)
                .map((e, i) => (
                  <li key={i}>
                    {e?.host_utc ?? "UNKNOWN"} · {e?.event ?? "UNKNOWN"}
                  </li>
                ))}
            </ul>
            <ul>
              {(Array.isArray(crsf.segments) ? crsf.segments : [])
                .slice(0, 1000)
                .map((s, i) => (
                  <li key={i}>
                    {s?.file} · {s?.sha256}
                  </li>
                ))}
            </ul>
          </details>
        </>
      )}
    </section>
  );
}
