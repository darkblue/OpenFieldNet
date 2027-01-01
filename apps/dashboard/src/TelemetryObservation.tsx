import { FormEvent, useEffect, useState } from "react";
import { CrsfObservation } from "./CrsfObservation";
import { GnssObservation } from "./GnssObservation";
import { MavlinkInspector } from "./MavlinkInspector";
import { Plot } from "./OfflineReview";

const protocols = ["gnss", "crsf", "mavlink", "remoteid"] as const;
type Protocol = (typeof protocols)[number];
type Segment = { file: string; bytes: number; sha256: string };
type Frame = {
  sequence_number: number;
  topic: string;
  checksum_status?: string;
  host_monotonic_ns?: string;
  monotonic_timestamp_ns?: string;
  host_utc?: string;
  raw_segment_id?: string;
  raw_offset?: number;
  raw_length?: number;
};
type Capture = {
  protocol: Protocol;
  node_id: string;
  boot_id: string;
  session_id: string;
  source_mode?: string;
  next_start?: number | null;
  records: Frame[];
  segments?: Segment[];
};
type Remote = {
  id: string;
  data: {
    protocol: Protocol;
    collector_session?: string;
    boot_id?: string;
    host_utc?: string;
    message_type?: string;
    state?: string;
    bytes_received?: number;
    measurements?: Record<string, number>;
    raw_ref?: object;
  };
};
type Summary = { mode: string; summary?: Remote; age_s?: number };
type LinkHealth = {
  source: string;
  session_id: string;
  at: string;
  time_basis: string;
  fault_domains: string;
  evidence: Array<{
    channel: string;
    state: string;
    source: string;
    mode: string;
    observed_at: string | null;
    samples: number;
    rtt_ms: number | null;
    heartbeat?: { observed_at: string; firmware: string; custom_mode: number; state: string };
    measurements: Record<string, number>;
    rat?: string[];
    radio_metrics?: Record<string, number>;
    reason?: string;
  }>;
};
type LinkEvent = { id: string; source: string; at: string; data: { evidence: Array<{ channel: string; state: string }> } };

function LinkHealthPanel({ report, history }: { report: LinkHealth | null; history: LinkEvent[] }) {
  return (
    <section aria-label="链路健康">
      <h3>链路健康（只读）</h3>
      {!report ? <p>UNKNOWN · 暂无节点证据</p> : <>
        <p>{report.source} · {report.at} · 会话 {report.session_id} · {report.time_basis} · 共享故障域 {report.fault_domains}</p>
        <dl>
          {report.evidence.map((row) => <div key={row.channel}>
            <dt>{row.channel} · {row.state}</dt>
            <dd>{row.source} · {row.mode} · {row.observed_at ?? "时间未知"} · 样本 {row.samples}
              {row.rtt_ms != null && ` · HTTPS 请求耗时 ${row.rtt_ms} ms`}
              {row.heartbeat && ` · 心跳 ${row.heartbeat.state} · ${row.heartbeat.firmware} · 原始模式 ${row.heartbeat.custom_mode}`}
              {row.rat?.length ? ` · RAT ${row.rat.join(", ")}` : ""}
              {row.reason && ` · ${row.reason}`}
              {Object.entries({ ...row.measurements, ...row.radio_metrics }).map(([key, value]) => ` · ${key}=${value}`)}
            </dd>
          </div>)}
        </dl>
        <details><summary>历史链路证据</summary>
          <ul>{history.map((event) => <li key={event.id}>
            RECORDED · {event.source} · {event.at} · {event.data.evidence.map((row) => `${row.channel}=${row.state}`).join(", ")}
          </li>)}</ul>
        </details>
      </>}
    </section>
  );
}
const stamp = (frame: Frame) => {
  const value = frame.host_monotonic_ns ?? frame.monotonic_timestamp_ns;
  return typeof value === "string" && /^\d{1,20}$/.test(value)
    ? BigInt(value)
    : null;
};

async function readCapture(file: File): Promise<Capture> {
  if (file.size > 16 << 20) throw Error("导出页超过 16 MiB");
  const data = JSON.parse(await file.text());
  const protocol = data?.protocol ?? "gnss";
  if (
    !data ||
    !protocols.includes(protocol) ||
    !Array.isArray(data.records) ||
    data.records.length > 5000 ||
    !["node_id", "boot_id", "session_id"].every(
      (key) => typeof data[key] === "string",
    ) ||
    !data.records.every(
      (f: Frame) =>
        f &&
        typeof f.topic === "string" &&
        Number.isSafeInteger(f.sequence_number),
    )
  ) {
    throw Error("请选择有效的协议历史 JSON 导出页");
  }
  return { ...data, protocol };
}

function saveJSON(value: unknown, name: string) {
  download(JSON.stringify(value, null, 2), name, "application/json");
}

function download(value: string, name: string, type: string) {
  const url = URL.createObjectURL(new Blob([value], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

function saveCSV(rows: unknown[][], name: string) {
  const cell = (value: unknown) => {
    const text = String(value ?? "");
    return (
      '"' +
      (/^[=+@-]/.test(text) && typeof value === "string" ? "'" : "") +
      text.replaceAll('"', '""') +
      '"'
    );
  };
  download(
    rows.map((row) => row.map(cell).join(",")).join("\r\n"),
    name,
    "text/csv",
  );
}

async function readRaw(file: File, frame: Frame, capture: Capture) {
  const segment = capture.segments?.find(
    (s) => s.file.replace(/\.[^.]+$/, "") === frame.raw_segment_id,
  );
  const offset = frame.raw_offset;
  const length = frame.raw_length;
  if (
    !segment ||
    segment.bytes !== file.size ||
    file.size > 64 * 1024 * 1024 ||
    typeof offset !== "number" ||
    typeof length !== "number" ||
    !Number.isSafeInteger(offset) ||
    !Number.isSafeInteger(length) ||
    offset < 0 ||
    length < 1 ||
    length > 8192 ||
    offset + length > file.size
  ) {
    throw Error(
      "请选择对应的原始分卷，跨分卷或超过容量的报文请使用台架 CLI 核验",
    );
  }
  const data = await file.arrayBuffer();
  const hex = (buffer: ArrayBuffer) =>
    Array.from(new Uint8Array(buffer), (x) =>
      x.toString(16).padStart(2, "0"),
    ).join("");
  if (!window.isSecureContext || !crypto.subtle)
    throw Error("SHA-256 校验需要安全浏览器上下文");
  if (hex(await crypto.subtle.digest("SHA-256", data)) !== segment.sha256)
    throw Error("原始分卷 SHA-256 不匹配");
  return hex(data.slice(offset, offset + length));
}

export function LocalObservationReview() {
  const [captures, setCaptures] = useState<Capture[]>([]);
  const [selected, setSelected] = useState(0);
  const [topic, setTopic] = useState("");
  const [index, setIndex] = useState(0);
  const [field, setField] = useState("");
  const [error, setError] = useState("");
  const [raw, setRaw] = useState("");
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const capture = captures[selected];
  const rows =
    capture?.records.filter((r) => !topic || r.topic === topic) ?? [];
  const frame = rows[index];
  const position = frame ? stamp(frame) : null;
  const numeric = (row?: Frame): Record<string, number> => {
    if (!row) return {};
    const candidate = row as unknown as Record<string, unknown>;
    const obs = candidate.observation as { values?: object } | undefined;
    return Object.fromEntries(
      Object.entries(obs?.values ?? candidate).filter(
        ([name, value]) =>
          ![
            "sequence_number",
            "raw_offset",
            "raw_length",
            "schema_version",
            "frame_type",
            "connection",
            "connection_generation",
          ].includes(name) &&
          typeof value === "number" &&
          Number.isFinite(value),
      ),
    ) as Record<string, number>;
  };
  const fields = [
    ...new Set(rows.flatMap((row) => Object.keys(numeric(row)))),
  ].slice(0, 60);
  const metric = fields.includes(field) ? field : fields[0];
  const start = rows.map(stamp).find((t) => t !== null);
  const points = rows.flatMap((row): [number, number][] => {
    const t = stamp(row),
      value = numeric(row)[metric];
    return start != null &&
      t != null &&
      Number.isFinite(value) &&
      row.checksum_status === "OK"
      ? [[Number(t - start) / 1e9, value]]
      : [];
  });
  const nearby = captures.map((other, i) => {
    if (
      i === selected ||
      !capture ||
      position === null ||
      !capture.boot_id ||
      other.node_id !== capture.node_id ||
      other.boot_id !== capture.boot_id
    )
      return null;
    const stamps = other.records
      .map(stamp)
      .filter((t): t is bigint => t != null);
    if (
      !stamps.length ||
      position < stamps[0] ||
      position > stamps[stamps.length - 1]
    )
      return null;
    let closest = 0;
    let delta: bigint | undefined;
    other.records.forEach((r, j) => {
      const t = stamp(r);
      if (t == null) return;
      const difference = t > position ? t - position : position - t;
      if (delta === undefined || difference < delta) {
        closest = j;
        delta = difference;
      }
    });
    return { other, delta, record: other.records[closest] };
  });
  const nextPosition = rows[index + 1] ? stamp(rows[index + 1]) : null;
  useEffect(() => {
    if (
      !playing ||
      position === null ||
      nextPosition === null ||
      index + 1 >= rows.length
    )
      return;
    const delay = Math.max(
      20,
      Math.min(30000, Number(nextPosition - position) / 1e6 / rate),
    );
    const timer = window.setTimeout(() => setIndex((i) => i + 1), delay);
    return () => clearTimeout(timer);
  }, [playing, position, nextPosition, rows.length, index, rate]);
  async function importFiles(files: FileList | null) {
    if (!files?.length) return;
    try {
      if (files.length > 6) throw Error("每次最多导入 6 页");
      setCaptures(await Promise.all(Array.from(files).map(readCapture)));
      setSelected(0);
      setTopic("");
      setIndex(0);
      setPlaying(false);
      setRaw("");
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "导入失败");
    }
  }
  return (
    <section className="panel research">
      <h3>本地多协议回放</h3>
      <label>
        导入协议历史{" "}
        <input
          type="file"
          accept=".json"
          multiple
          onChange={(e) => void importFiles(e.target.files)}
        />
      </label>
      {error && <p role="alert">{error}</p>}
      {capture && (
        <>
          <label>
            会话{" "}
            <select
              value={selected}
              onChange={(e) => {
                setSelected(+e.target.value);
                setTopic("");
                setIndex(0);
                setPlaying(false);
                setRaw("");
              }}
            >
              {captures.map((c, i) => (
                <option key={i} value={i}>
                  {c.protocol} · {c.node_id} · {c.session_id}
                </option>
              ))}
            </select>
          </label>
          <p>
            {capture.source_mode === "SYNTHETIC" ? "SYNTHETIC" : "RECORDED"} ·
            启动 {capture.boot_id} · 下一页 {capture.next_start ?? "—"}
          </p>
          <label>
            消息类别{" "}
            <select
              value={topic}
              onChange={(e) => {
                setTopic(e.target.value);
                setIndex(0);
                setPlaying(false);
                setRaw("");
              }}
            >
              <option value="">全部</option>
              {[...new Set(capture.records.map((f) => f.topic))]
                .sort()
                .map((t) => (
                  <option key={t}>{t}</option>
                ))}
            </select>
          </label>
          <button
            type="button"
            disabled={!frame}
            onClick={() => setPlaying((p) => !p)}
          >
            {playing ? "暂停" : "播放"}
          </button>
          <label>
            倍速{" "}
            <select value={rate} onChange={(e) => setRate(+e.target.value)}>
              {[0.5, 1, 2, 4].map((v) => (
                <option key={v}>{v}</option>
              ))}
            </select>
          </label>
          <label>
            观测时间轴{" "}
            <input
              type="range"
              min={0}
              max={Math.max(0, rows.length - 1)}
              value={index}
              onChange={(e) => {
                setIndex(+e.target.value);
                setRaw("");
              }}
            />
          </label>
          <p>
            {rows.length} 条 · {frame?.host_utc ?? "时间 UNKNOWN"} ·{" "}
            {frame?.checksum_status ?? "UNKNOWN"}
          </p>
          {metric && (
            <label>
              指标{" "}
              <select value={metric} onChange={(e) => setField(e.target.value)}>
                {fields.map((f) => (
                  <option key={f}>{f}</option>
                ))}
              </select>
            </label>
          )}
          {points.length > 0 && (
            <Plot
              label={metric}
              points={points.filter(
                (_, i) => i % Math.max(1, Math.ceil(points.length / 750)) === 0,
              )}
              cursor={
                position !== null && start != null
                  ? Number(position - start) / 1e9
                  : undefined
              }
            />
          )}
          <ul>
            {captures.map((c, i) =>
              i === selected ? null : (
                <li key={i}>
                  {c.protocol} · {c.session_id} ·{" "}
                  {nearby[i]
                    ? `同机同次启动 · 主机读取间隔 ${Number(nearby[i]?.delta) / 1e6} ms`
                    : "对齐 UNKNOWN"}
                </li>
              ),
            )}
          </ul>
          <details>
            <summary>结构化观测</summary>
            <pre>{JSON.stringify(frame ?? null, null, 2)}</pre>
          </details>
          {frame && (
            <label>
              核验并查看原始分卷{" "}
              <input
                type="file"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  if (file)
                    void readRaw(file, frame, capture)
                      .then((value) => {
                        setRaw(value);
                        setError("");
                      })
                      .catch((e) => {
                        setRaw("");
                        setError(e.message);
                      });
                }}
              />
            </label>
          )}
          {raw && <pre aria-label="已校验原始字节">{raw}</pre>}
          <button
            onClick={() =>
              saveJSON({ ...capture, records: rows }, "observation.json")
            }
          >
            导出筛选 JSON
          </button>
          <button
            onClick={() =>
              saveCSV(
                [
                  [
                    "protocol",
                    "node_id",
                    "session_id",
                    "host_utc",
                    "message_type",
                    "sequence",
                    "data_json",
                  ],
                  ...rows.map((row) => [
                    capture.protocol,
                    capture.node_id,
                    capture.session_id,
                    row.host_utc,
                    row.topic,
                    row.sequence_number,
                    JSON.stringify(row),
                  ]),
                ],
                "observation.csv",
              )
            }
          >
            导出筛选 CSV
          </button>
        </>
      )}
    </section>
  );
}

export function TelemetryObservation({ connected }: { connected: boolean }) {
  const [page, setPage] = useState(connected ? "Overview" : "Raw Inspector");
  const [node, setNode] = useState("pi4-fixed");
  const [watch, setWatch] = useState("");
  const [protocol, setProtocol] = useState("");
  const [session, setSession] = useState("");
  const [message, setMessage] = useState("");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [status, setStatus] = useState<Record<string, Summary>>({});
  const [links, setLinks] = useState<LinkHealth | null>(null);
  const [linkHistory, setLinkHistory] = useState<LinkEvent[]>([]);
  const [history, setHistory] = useState<Remote[]>([]);
  const [next, setNext] = useState<string>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (page !== "Overview" || !watch || !connected) return;
    let active = true;
    const abort = new AbortController();
    let timer = 0;
    async function refresh() {
      try {
        const filter = new URLSearchParams({ node_id: watch });
        const response = await fetch(
          "/api/v1/telemetry-observation/live?" + filter,
          { signal: abort.signal },
        );
        if (!response.ok)
          throw Error(
            response.status === 401
              ? "会话未认证"
              : response.status === 404
                ? "中心历史服务未启用"
                : "无法读取最新摘要",
          );
        const result = await response.json();
        if (active) {
          setStatus(result.collectors);
          setLinks(result.link_health ?? null);
          setLinkHistory(result.link_history ?? []);
          setError("");
        }
      } catch (error) {
        if (active) {
          setStatus({});
          setLinks(null);
          setLinkHistory([]);
          setError(error instanceof Error ? error.message : "无法连接中心服务");
        }
      }
      if (active) timer = window.setTimeout(refresh, 5000);
    }
    void refresh();
    return () => {
      active = false;
      abort.abort();
      clearTimeout(timer);
    };
  }, [page, watch, connected]);
  async function query(e?: FormEvent, before?: string) {
    e?.preventDefault();
    if (page === "Overview") {
      if (watch !== node) {
        setStatus({});
        setLinks(null);
        setLinkHistory([]);
      }
      setWatch(node);
      return;
    }
    setBusy(true);
    setError("");
    try {
      const filter = new URLSearchParams({ node_id: node });
      if (page === "Session Archive") {
        for (const [k, v] of Object.entries({
          protocol,
          session,
          message,
          start,
          end,
          before,
        }))
          if (v) filter.set(k, v);
      }
      const response = await fetch(
        `/api/v1/telemetry-observation/${"history"}?${filter}`,
      );
      if (!response.ok)
        throw Error(
          response.status === 401
            ? "会话未认证"
            : response.status === 404
              ? "中心历史服务未启用"
              : `查询失败 · HTTP ${response.status}`,
        );
      const result = await response.json();
      setHistory(result.records);
      setNext(result.next_before);
    } catch (err) {
      setStatus({});
      setHistory([]);
      setNext(undefined);
      setError(err instanceof Error ? err.message : "无法连接中心服务");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel research">
      <h2>Telemetry Observation</h2>
      <nav className="research-actions" aria-label="观测工作区">
        {[
          "Overview",
          "MAVLink",
          "GNSS",
          "CRSF",
          "Raw Inspector",
          "Session Archive",
        ].map((name) => (
          <button
            key={name}
            type="button"
            aria-pressed={page === name}
            disabled={
              !connected &&
              ["Overview", "MAVLink", "Session Archive"].includes(name)
            }
            onClick={() => {
              setPage(name);
              setError("");
              setStatus({});
              setHistory([]);
              setNext(undefined);
            }}
          >
            {name}
          </button>
        ))}
      </nav>
      {page === "GNSS" && <GnssObservation />}
      {page === "CRSF" && <CrsfObservation />}
      {page === "MAVLink" && connected && <MavlinkInspector />}
      {page === "Raw Inspector" && <LocalObservationReview />}
      {connected && (page === "Overview" || page === "Session Archive") && (
        <>
          <form className="research-actions" onSubmit={query}>
            <label>
              节点{" "}
              <input
                value={node}
                onChange={(e) => setNode(e.target.value)}
                required
              />
            </label>
            {page === "Session Archive" && (
              <>
                <label>
                  协议{" "}
                  <select
                    value={protocol}
                    onChange={(e) => setProtocol(e.target.value)}
                  >
                    <option value="">全部</option>
                    {watch && <li>当前查询节点 {watch}</li>}
                    {protocols.map((p) => (
                      <option key={p}>{p}</option>
                    ))}
                  </select>
                </label>
                <label>
                  会话 ID{" "}
                  <input
                    value={session}
                    onChange={(e) => setSession(e.target.value)}
                  />
                </label>
                <label>
                  消息类型{" "}
                  <input
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                  />
                </label>
                <label>
                  起始 UTC{" "}
                  <input
                    placeholder="2026-01-01T00:00:00Z"
                    value={start}
                    onChange={(e) => setStart(e.target.value)}
                  />
                </label>
                <label>
                  结束 UTC{" "}
                  <input
                    placeholder="2026-01-01T01:00:00Z"
                    value={end}
                    onChange={(e) => setEnd(e.target.value)}
                  />
                </label>
              </>
            )}
            <button disabled={busy}>
              {page === "Overview" ? "刷新状态" : "查询历史"}
            </button>
          </form>
          {error && <p role="alert">{error}</p>}
          {page === "Overview" && (
            <><LinkHealthPanel report={links} history={linkHistory} />
            <ul>
              {watch && <li>当前查询节点 {watch}</li>}
              {protocols.map((p) => (
                <li key={p}>
                  {p} · {status[p]?.mode ?? "UNKNOWN"} ·{" "}
                  {status[p]?.summary?.data.state ?? "UNKNOWN"} ·{" "}
                  {status[p]?.summary?.data.bytes_received ?? "—"} 字节 ·{" "}
                  {status[p]?.age_s == null ? "源时间未知" : `源时间估计 ${status[p].age_s!.toFixed(1)} s · 未校时`}
                </li>
              ))}
            </ul></>
          )}
          {page === "Session Archive" && (
            <>
              <p>RECORDED · {history.length} 条</p>
              {history.map((r) => (
                <details key={r.id}>
                  <summary>
                    {r.data.host_utc} · {r.data.protocol} ·{" "}
                    {r.data.message_type}
                  </summary>
                  <pre>{JSON.stringify(r.data, null, 2)}</pre>
                </details>
              ))}
              <button
                disabled={!next || busy}
                onClick={() => void query(undefined, next)}
              >
                下一页
              </button>
              <button
                disabled={!history.length}
                onClick={() => saveJSON(history, "center-observations.json")}
              >
                导出本页 JSON
              </button>
              <button
                disabled={!history.length}
                onClick={() =>
                  saveCSV(
                    [
                      [
                        "protocol",
                        "session_id",
                        "host_utc",
                        "message_type",
                        "measurements",
                      ],
                      ...history.map((r) => [
                        r.data.protocol,
                        r.data.collector_session,
                        r.data.host_utc,
                        r.data.message_type,
                        JSON.stringify(r.data.measurements),
                      ]),
                    ],
                    "center-observations.csv",
                  )
                }
              >
                导出本页 CSV
              </button>
            </>
          )}
        </>
      )}
    </section>
  );
}
