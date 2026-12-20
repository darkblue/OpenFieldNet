import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { LocalObservationReview } from "./TelemetryObservation";
import { Plot } from "./OfflineReview";
import { ReplayMap } from "./ReplayMap";

import { EdgeStorageSummary } from "./EdgeStorageSummary";

const api = "/api/v1/data-center";
const sections = [
  "History Catalogue",
  "Statistics",
  "Replay",
  "Import Center",
  "Export Center",
  "Storage Management",
  "Retention Policy",
  "Audit Log",
];
type Entry = {
  digest: string;
  session: string;
  node: string;
  device: string;
  protocol: string;
  experiment?: string;
  tag?: string;
  start: string;
  end: string;
  state: string;
  availability?: string;
  bytes: number;
  metadata: {
    rows: number;
    source: string;
    boot_id: string;
    version: string;
    raw_bytes: number;
    time_index_bytes: number;
  };
};
type Catalogue = {
  entries: Entry[];
  count: number;
  bytes: number;
  earliest?: string;
  latest?: string;
  next?: [string, string];
};
type Samples = {
  entries: {
    node_id: string;
    protocol: string;
    collector_session: string;
    samples: number;
  }[];
  next_offset?: number;
  retained_after?: string;
};
type Frame = {
  sequence_number: number;
  topic: string;
  host_utc?: string;
  host_monotonic_ns?: string;
  monotonic_timestamp_ns?: string;
  raw_segment_id?: string;
  raw_offset?: number;
  raw_length?: number;
  checksum_status?: string;
  host_clock_event?: string;
  connection?: number;
  [name: string]: unknown;
};
type Page = { rows: Frame[]; next_after?: number };
type Storage = {
  policy: Record<string, number>;
  states: Record<string, { bytes: number; count: number }>;
  retained_after: Record<string, string>;
  disk_free_bytes?: number;
  disk_total_bytes?: number;
};

async function get<T>(url: string, options?: RequestInit): Promise<T> {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(`${response.status} ${body.detail ?? "请求失败"}`);
  }
  return response.json() as Promise<T>;
}

function utc(value: string) {
  return value ? new Date(value + "Z").toISOString() : "";
}
function query(values: Record<string, string>) {
  return new URLSearchParams(
    Object.entries(values).filter(([, value]) => value),
  ).toString();
}
function observed(frame: Frame) {
  if (frame.timestamp_source === "RECORDED_UTC") {
    const value = frame.host_utc ? Date.parse(frame.host_utc) : NaN;
    return Number.isFinite(value) ? BigInt(value) * 1_000_000n : null;
  }
  const value = frame.host_monotonic_ns ?? frame.monotonic_timestamp_ns;
  if (frame.air_integrity === "NOT_PROVIDED" && value === "0") return null;
  return typeof value === "string" && /^\d{1,20}$/.test(value)
    ? BigInt(value)
    : null;
}
function validRemotePosition(frame: Frame) {
  return frame.topic === "LOCATION" && frame.air_integrity === "NOT_PROVIDED"
    && frame.parse_status === "OK" && frame.position_valid === true;
}
function measurements(frame: Frame | undefined) {
  if (!frame) return {};
  const observation = frame.observation as { values?: unknown } | undefined;
  return Object.fromEntries(
    Object.entries(observation?.values ?? frame).filter(
      ([key, value]) =>
        ![
          "sequence_number",
          "raw_offset",
          "raw_length",
          "schema_version",
          "connection",
          "connection_generation",
          "frame_type",
          "host_ns",
        ].includes(key) &&
        typeof value === "number" &&
        Number.isFinite(value),
    ),
  ) as Record<string, number>;
}

function HistoryReplay({ entry }: { entry: Entry }) {
  const [range, setRange] = useState({ start: "", end: "", topic: "" });
  const [active, setActive] = useState("");
  const [cursor, setCursor] = useState(-1);
  const [pages, setPages] = useState<number[]>([]);
  const [page, setPage] = useState<Page>();
  const [head, setHead] = useState(0);
  const [entryDelay, setEntryDelay] = useState(0);
  const boundary = useRef<bigint | null>(null);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const [field, setField] = useState("");
  const [raw, setRaw] = useState("");
  const [error, setError] = useState("");
  const rows = page?.rows ?? [];
  const first = rows.length ? observed(rows[0]) : null;
  const times = rows.map((frame) => {
    const stamp = observed(frame);
    return first !== null && stamp !== null
      ? Number(stamp - first) / 1e9
      : null;
  });
  const last = times.at(-1);
  const duration = last ?? 0;
  const index = times.reduce<number>(
    (lastIndex, value, i) => (value !== null && value <= head ? i : lastIndex),
    -1,
  );
  const frame = head < 0 ? undefined : rows[Math.max(0, index)];
  const fields = [
    ...new Set(rows.flatMap((item) => Object.keys(measurements(item)))),
  ].slice(0, 60);
  const base = `${api}/archives/${entry.digest}`;

  useEffect(() => {
    const controller = new AbortController();
    get<Page>(`${base}/rows?limit=200&after=${cursor}&${active}`, {
      signal: controller.signal,
    })
      .then((result) => {
        const start = result.rows.length ? observed(result.rows[0]) : null;
        const prior = boundary.current;
        const delay =
          prior !== null && start !== null && start >= prior
            ? Number(start - prior) / 1e9
            : 0;
        boundary.current = null;
        setPage(result);
        setHead(-delay);
        setEntryDelay(delay);
        setRaw("");
        setError("");
        if (prior !== null && (start === null || start < prior)) {
          setPlaying(false);
          setError("跨页时间证据不足");
        }
      })
      .catch((e) => {
        if (!controller.signal.aborted) {
          setPlaying(false);
          setError(String(e));
        }
      });
    return () => controller.abort();
  }, [base, cursor, active]);

  useEffect(() => {
    if (!playing || !page) return;
    const timer = window.setInterval(
      () => setHead((value) => value + rate / 10),
      100,
    );
    return () => window.clearInterval(timer);
  }, [playing, page, rate]);

  useEffect(() => {
    if (!playing || !page || head <= duration) return;
    if (page.next_after == null) {
      setPlaying(false);
      setHead(duration);
      return;
    }
    const lastFrame = page.rows.at(-1);
    boundary.current = lastFrame ? observed(lastFrame) : null;
    if (boundary.current === null) setPlaying(false);
    setPages((value) => [...value, cursor]);
    setPage(undefined);
    setCursor(page.next_after);
  }, [playing, page, head, duration, cursor]);

  function next() {
    if (page?.next_after == null) return;
    boundary.current = null;
    setPages([...pages, cursor]);
    setPage(undefined);
    setCursor(page.next_after);
  }

  function apply(event: FormEvent) {
    event.preventDefault();
    setPlaying(false);
    setEntryDelay(0);
    setPages([]);
    boundary.current = null;
    setCursor(-1);
    setActive(
      query({
        start: utc(range.start),
        end: utc(range.end),
        topic: range.topic,
      }),
    );
  }
  async function showRaw() {
    if (!frame) return;
    setRaw("");
    try {
      const params = query({
        segment: frame.raw_segment_id ?? "",
        offset: String(frame.raw_offset),
        length: String(frame.raw_length),
      });
      setRaw((await get<{ hex: string }>(`${base}/raw?${params}`)).hex);
    } catch (e) {
      setError(String(e));
    }
  }
  const positions = rows.flatMap((item) => {
    const broadcast = validRemotePosition(item);
    if ((!broadcast && item.checksum_status !== "OK") || item.valid === false || item.invalid)
      return [];
    const values = measurements(item);
    const lat = values.lat ?? values.latitude_deg,
      lon = values.lon ?? values.longitude_deg;
    // MAVLink geographic topics represent reported positions. Require the recorded
    // validity bit before placing a point in the historical route view.
    if (
      (!broadcast && item.valid !== true) ||
      !Number.isFinite(lat) ||
      !Number.isFinite(lon) ||
      Math.abs(lat) > 90 ||
      Math.abs(lon) > 180
    )
      return [];
    return [{ position: [lon, lat] as [number, number], status: broadcast ? "OBSERVED" : "COVERED" }];
  });
  const discontinuities = rows.filter(
    (r, i) =>
      r.host_clock_event ||
      (i > 0 &&
        (r.connection !== rows[i - 1].connection ||
          times[i] === null ||
          times[i - 1] === null ||
          times[i]! - times[i - 1]! > 3)),
  );
  return (
    <div className="series-page">
      <p>
        {entry.node} / {entry.protocol} / {entry.session} ·{" "}
        {entry.metadata.source} · {entry.metadata.rows} 条 · 启动{" "}
        {entry.metadata.boot_id}
      </p>
      <form className="protocol-form" onSubmit={apply}>
        <label>
          起始 UTC{" "}
          <input
            type="datetime-local"
            step="1"
            value={range.start}
            onChange={(e) => setRange({ ...range, start: e.target.value })}
          />
        </label>
        <label>
          结束 UTC{" "}
          <input
            type="datetime-local"
            step="1"
            value={range.end}
            onChange={(e) => setRange({ ...range, end: e.target.value })}
          />
        </label>
        <label>
          报文类别{" "}
          <input
            value={range.topic}
            onChange={(e) => setRange({ ...range, topic: e.target.value })}
          />
        </label>
        <button>按区间检索</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {entryDelay > 0 && (
        <p>上一页边界间隔 {entryDelay.toFixed(2)} 秒。按记录时间查看。</p>
      )}
      {!rows.length && <p>{page ? "此区间暂无记录" : "正在读取…"}</p>}
      <div className="dialog-actions">
        <button
          disabled={!rows.length || first === null}
          onClick={() => setPlaying(!playing)}
        >
          {playing ? "暂停" : "播放"}
        </button>
        <button
          disabled={index + 1 >= rows.length || times[index + 1] == null}
          onClick={() => {
            setPlaying(false);
            setHead(times[index + 1]!);
          }}
        >
          单步
        </button>
        <label>
          倍速{" "}
          <select
            value={rate}
            onChange={(e) => setRate(Number(e.target.value))}
          >
            {[0.25, 0.5, 1, 2, 5, 10].map((value) => (
              <option key={value}>{value}</option>
            ))}
          </select>
        </label>
        <button
          disabled={!pages.length}
          onClick={() => {
            setPlaying(false);
            setEntryDelay(0);
            setCursor(pages.at(-1)!);
            setPages(pages.slice(0, -1));
          }}
        >
          上一页
        </button>
        <button
          disabled={page?.next_after == null}
          onClick={() => {
            setPlaying(false);
            next();
          }}
        >
          下一页
        </button>
      </div>
      <label>
        历史播放头{" "}
        <input
          type="range"
          min="0"
          max={duration}
          step="0.01"
          value={Math.max(0, Math.min(head, duration))}
          onChange={(e) => {
            setPlaying(false);
            setHead(Number(e.target.value));
          }}
        />
      </label>
      <p>
        相对时间 {head.toFixed(2)} 秒 · 采集 UTC{" "}
        {head < 0 ? "等待下一条记录" : (frame?.host_utc ?? "UNKNOWN")} ·{" "}
        {frame?.topic ?? "UNKNOWN"}
      </p>
      {discontinuities.length > 0 && (
        <details>
          <summary>当前页中断或时钟事件 {discontinuities.length}</summary>
          {discontinuities.map((item) => (
            <p key={item.sequence_number}>
              {item.host_utc ?? "UNKNOWN"} ·{" "}
              {item.host_clock_event ?? "记录间隔或连接变化"}
            </p>
          ))}
        </details>
      )}
      <label>
        曲线字段{" "}
        <select value={field} onChange={(e) => setField(e.target.value)}>
          <option value="">请选择</option>
          {fields.map((value) => (
            <option key={value}>{value}</option>
          ))}
        </select>
      </label>
      {field && (
        <Plot
          label={field}
          cursor={head}
          points={rows.flatMap((row, i) => {
            const time = times[i],
              value = measurements(row)[field];
            return time !== null &&
              Number.isFinite(value) &&
              (row.checksum_status === "OK" || validRemotePosition(row))
              ? [[time, value] as [number, number]]
              : [];
          })}
          breakAfterSeconds={3}
        />
      )}
      {positions.length > 0 && (
        <ReplayMap
          path={[]}
          markers={positions}
          label="带有效性证据的历史位置"
        />
      )}
      {frame && (
        <details>
          <summary>结构化值和原始报文</summary>
          <pre>{JSON.stringify(frame, null, 2)}</pre>
          <button disabled={!frame.raw_segment_id} onClick={showRaw}>
            查看原始字节
          </button>
          {raw && <pre>{raw}</pre>}
        </details>
      )}
    </div>
  );
}

export function DataCenter({ connected }: { connected: boolean }) {
  const [tab, setTab] = useState(connected ? sections[0] : sections[2]);
  const [filters, setFilters] = useState({
    node: "",
    device: "",
    protocol: "",
    session: "",
    experiment: "",
    tag: "",
    state: "",
    start: "",
    end: "",
    topic: "",
    fields: "",
  });
  const [active, setActive] = useState("");
  const [anchor, setAnchor] = useState("");
  const [data, setData] = useState<Catalogue>();
  const [samples, setSamples] = useState<Samples>();
  const [sampleOffset, setSampleOffset] = useState(0);
  const [selection, setSelection] = useState<Entry>();
  const [comparison, setComparison] = useState<Entry[]>([]);
  const [metric, setMetric] = useState("");
  const [statistics, setStatistics] = useState<
    {
      session: string;
      protocol: string;
      field: string;
      records: number;
      valid: number;
      min?: number;
      max?: number;
      mean?: number;
    }[]
  >([]);
  const [working, setWorking] = useState(false);
  const [storage, setStorage] = useState<Storage>();
  const [audit, setAudit] = useState<unknown>();
  const [error, setError] = useState("");
  const [reply, setReply] = useState<unknown>();
  const [token, setToken] = useState("");
  const [digest, setDigest] = useState("");
  const [file, setFile] = useState<File>();
  const [category, setCategory] = useState("archives");
  const [before, setBefore] = useState("");
  const [preview, setPreview] = useState("");
  const [revision, refresh] = useState(0);

  const params = useMemo(() => {
    const all = new URLSearchParams(active);
    return (keys: string[]) =>
      query(
        Object.fromEntries(keys.map((name) => [name, all.get(name) ?? ""])),
      );
  }, [active]);

  useEffect(() => {
    if (!connected) return;
    const controller = new AbortController();
    const opts = { signal: controller.signal };
    const fail = (e: unknown) => {
      if (!controller.signal.aborted) setError(String(e));
    };
    if (tab === "History Catalogue" || tab === "Statistics") {
      get<Catalogue>(`${api}/catalogue?${active}&${anchor}`, opts)
        .then(setData)
        .catch(fail);
      get<Samples>(
        `${api}/sample-sessions?${params(["node", "protocol", "session", "start", "end"])}&offset=${sampleOffset}`,
        opts,
      )
        .then(setSamples)
        .catch(fail);
    } else if (tab === "Storage Management" || tab === "Retention Policy") {
      get<Storage>(`${api}/storage`, opts).then(setStorage).catch(fail);
    } else if (tab === "Audit Log") {
      get<unknown>(`${api}/audit`, opts).then(setAudit).catch(fail);
    }
    return () => controller.abort();
  }, [connected, tab, active, anchor, sampleOffset, revision, params]);

  const auth = { Authorization: "Bearer " + token };
  async function submitArchive(event: FormEvent) {
    event.preventDefault();
    if (!file) return;
    setError("");
    setReply(undefined);
    try {
      const url = `${api}/import?${query({ experiment: filters.experiment, tag: filters.tag })}`;
      setReply(
        await get(url, {
          method: "POST",
          body: file,
          headers: {
            ...auth,
            "X-Content-SHA256": digest,
            "Content-Type": "application/zip",
          },
        }),
      );
      refresh(revision + 1);
    } catch (e) {
      setError(String(e));
    }
  }
  async function cleanup(approve: boolean) {
    setError("");
    setReply(undefined);
    const key = `${category}/${utc(before)}`;
    try {
      if (approve && key !== preview) throw Error("请先预演当前范围");
      const result = await get(`${api}/cleanup`, {
        method: "POST",
        headers: { ...auth, "Content-Type": "application/json" },
        body: JSON.stringify({ kind: category, before: utc(before), approve }),
      });
      setPreview(approve ? "" : key);
      setReply(result);
      refresh(revision + 1);
    } catch (e) {
      setError(String(e));
    }
  }

  async function compareSessions(event: FormEvent) {
    event.preventDefault();
    setWorking(true);
    setError("");
    setStatistics([]);
    try {
      const q = params(["start", "end", "topic"]);
      for (const entry of comparison) {
        const stats = await get<(typeof statistics)[number]>(
          api +
            "/archives/" +
            entry.digest +
            "/statistics?field=" +
            encodeURIComponent(metric) +
            "&" +
            q,
        );
        setStatistics((before) => [...before, stats]);
      }
    } catch (e) {
      setError(String(e));
    } finally {
      setWorking(false);
    }
  }

  function filtersForm(event: FormEvent) {
    event.preventDefault();
    setError("");
    setAnchor("");
    setSampleOffset(0);
    setActive(
      query({ ...filters, start: utc(filters.start), end: utc(filters.end) }),
    );
  }

  return (
    <section className="workspace-panel" aria-label="Data Center">
      <h2>Data Center</h2>
      <nav className="research-tabs" aria-label="历史数据工作区">
        {sections.map((name) => (
          <button
            key={name}
            aria-current={tab === name ? "page" : undefined}
            disabled={!connected && name !== "Replay"}
            onClick={() => {
              setTab(name);
              setError("");
              setReply(undefined);
            }}
          >
            {name}
          </button>
        ))}
      </nav>
      {error && <p role="alert">{error}</p>}
      {connected &&
        ["History Catalogue", "Statistics", "Export Center"].includes(tab) && (
          <form className="protocol-form" onSubmit={filtersForm}>
            {(
              [
                ["node", "节点"],
                ["device", "设备"],
                ["session", "会话"],
                ["experiment", "试验"],
                ["tag", "标签"],
                ["topic", "报文类别"],
                ["fields", "字段（逗号分隔）"],
              ] as const
            ).map(([key, label]) => (
              <label key={key}>
                {label}{" "}
                <input
                  maxLength={key === "fields" ? 1300 : 64}
                  value={filters[key]}
                  onChange={(e) =>
                    setFilters({ ...filters, [key]: e.target.value })
                  }
                />
              </label>
            ))}
            <label>
              协议{" "}
              <select
                value={filters.protocol}
                onChange={(e) =>
                  setFilters({ ...filters, protocol: e.target.value })
                }
              >
                <option value="">全部</option>
                <option>gnss</option>
                <option>crsf</option>
                <option>mavlink</option>
                <option>remoteid</option>
              </select>
            </label>
            <label>
              归档状态{" "}
              <select
                value={filters.state}
                onChange={(e) =>
                  setFilters({ ...filters, state: e.target.value })
                }
              >
                <option value="">全部</option>
                <option>ARCHIVED_VERIFIED</option>
                <option>EXPIRED</option>
              </select>
            </label>
            <label>
              起始 UTC{" "}
              <input
                type="datetime-local"
                value={filters.start}
                onChange={(e) =>
                  setFilters({ ...filters, start: e.target.value })
                }
              />
            </label>
            <label>
              结束 UTC{" "}
              <input
                type="datetime-local"
                value={filters.end}
                onChange={(e) =>
                  setFilters({ ...filters, end: e.target.value })
                }
              />
            </label>
            <button>应用筛选</button>
          </form>
        )}
      {data && ["History Catalogue", "Statistics"].includes(tab) && (
        <>
          <p>
            中心完整归档 · {data.count} 个会话 · {data.bytes} 字节 ·{" "}
            {data.earliest ?? "UNKNOWN"} 至 {data.latest ?? "UNKNOWN"}
          </p>
          <table>
            <thead>
              <tr>
                <th>节点 / 设备</th>
                <th>协议 / 数据来源</th>
                <th>会话</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              {data.entries.map((entry) => (
                <tr key={entry.digest}>
                  <td>
                    {entry.node} / {entry.device}
                  </td>
                  <td>
                    {entry.protocol} / {entry.metadata.source}
                  </td>
                  <td>{entry.session}</td>
                  <td>
                    {entry.availability ?? entry.state}
                    {entry.tag ? " · PROTECTED" : ""}
                  </td>
                  <td>
                    <button
                      disabled={
                        (entry.availability ?? entry.state) !==
                        "ARCHIVED_VERIFIED"
                      }
                      onClick={() => {
                        setSelection(entry);
                        setTab("Replay");
                      }}
                    >
                      回放
                    </button>
                    <button
                      disabled={
                        working ||
                        (entry.availability ?? entry.state) !==
                          "ARCHIVED_VERIFIED"
                      }
                      onClick={() =>
                        setComparison(
                          comparison.some((e) => e.digest === entry.digest)
                            ? comparison.filter(
                                (e) => e.digest !== entry.digest,
                              )
                            : [...comparison, entry].slice(-6),
                        )
                      }
                    >
                      {comparison.some((e) => e.digest === entry.digest)
                        ? "取消比较"
                        : "加入比较"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <button disabled={!anchor} onClick={() => setAnchor("")}>
            返回首页
          </button>
          <button
            disabled={!data.next}
            onClick={() =>
              setAnchor(query({ before: data.next![0], digest: data.next![1] }))
            }
          >
            下一页
          </button>
          {comparison.length > 0 && (
            <ul>
              {comparison.map((e) => (
                <li key={e.digest}>
                  {e.node} / {e.protocol} / {e.session} · {e.metadata.rows} 条 ·{" "}
                  {e.metadata.raw_bytes} 原始字节 ·{" "}
                  {e.metadata.time_index_bytes} 时间索引字节
                </li>
              ))}
            </ul>
          )}
          {tab === "Statistics" && comparison.length > 0 && (
            <form className="protocol-form" onSubmit={compareSessions}>
              <label>
                比较字段{" "}
                <input
                  required
                  pattern="[A-Za-z0-9_.-]{1,64}"
                  value={metric}
                  onChange={(e) => setMetric(e.target.value)}
                  placeholder="例如 uplink_lq_percent"
                />
              </label>
              <button disabled={working}>按已应用区间计算各会话统计</button>
              {statistics.length > 0 && (
                <table>
                  <thead>
                    <tr>
                      <th>会话/协议</th>
                      <th>原字段</th>
                      <th>有效/总数</th>
                      <th>最小</th>
                      <th>均值</th>
                      <th>最大</th>
                    </tr>
                  </thead>
                  <tbody>
                    {statistics.map((stat) => (
                      <tr key={stat.session}>
                        <td>
                          {stat.session} / {stat.protocol}
                        </td>
                        <td>{stat.field}</td>
                        <td>
                          {stat.valid}/{stat.records}
                        </td>
                        <td>{stat.min ?? "UNKNOWN"}</td>
                        <td>{stat.mean?.toPrecision(6) ?? "UNKNOWN"}</td>
                        <td>{stat.max ?? "UNKNOWN"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </form>
          )}
          {samples && (
            <details>
              <summary>中心采样会话 · PARTIAL_ARCHIVE</summary>
              <p>保留起点 {samples.retained_after ?? "UNKNOWN"}</p>
              <ul>
                {samples.entries.map((e) => (
                  <li key={`${e.node_id}/${e.protocol}/${e.collector_session}`}>
                    {e.node_id} / {e.protocol} / {e.collector_session} ·{" "}
                    {e.samples} 样本
                  </li>
                ))}
              </ul>
              <button
                disabled={!samples.next_offset}
                onClick={() => setSampleOffset(samples.next_offset!)}
              >
                下一批采样会话
              </button>
            </details>
          )}
        </>
      )}
      {tab === "Replay" && (
        <>
          {selection && connected && (
            <HistoryReplay key={selection.digest} entry={selection} />
          )}
          <details open={!selection}>
            <summary>本地离线观测 · Edge 导出页</summary>
            <LocalObservationReview />
          </details>
        </>
      )}
      {tab === "Import Center" && connected && (
        <form onSubmit={submitArchive} className="protocol-form">
          <label>
            封存会话 ZIP{" "}
            <input
              type="file"
              accept=".zip"
              required
              onChange={(e) => setFile(e.target.files?.[0])}
            />
          </label>
          <label>
            文件 SHA-256{" "}
            <input
              required
              pattern="[0-9a-f]{64}"
              value={digest}
              onChange={(e) => setDigest(e.target.value)}
            />
          </label>
          <label>
            试验 ID{" "}
            <input
              maxLength={64}
              value={filters.experiment}
              onChange={(e) =>
                setFilters({ ...filters, experiment: e.target.value })
              }
            />
          </label>
          <label>
            保护标签{" "}
            <input
              maxLength={64}
              value={filters.tag}
              onChange={(e) => setFilters({ ...filters, tag: e.target.value })}
            />
          </label>
          <label>
            历史管理令牌{" "}
            <input
              required
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          <button>校验并归档</button>
        </form>
      )}
      {tab === "Export Center" && connected && (
        <>
          <p>中心采样 · PARTIAL_ARCHIVE · 导出已筛选的全部可用记录</p>
          {["json", "csv"].map((format) => (
            <a
              key={format}
              href={`${api}/samples/export?format=${format}&${params(["node", "protocol", "session", "topic", "start", "end", "fields"])}`}
            >
              采样 {format.toUpperCase()}{" "}
            </a>
          ))}
          {selection && (
            <p>
              完整会话 {selection.session} ·{" "}
              {["json", "csv", "zip", "raw", "raw-gzip"].map((format) => (
                <a
                  key={format}
                  href={`${api}/archives/${selection.digest}/export?format=${format}&${["json", "csv"].includes(format) ? params(["topic", "start", "end", "fields"]) : ""}`}
                >
                  {format.toUpperCase()}{" "}
                </a>
              ))}
            </p>
          )}
          <p>地理数据格式沿用 Ground Review 和 Flight Review 导出。</p>
        </>
      )}
      {tab === "Storage Management" && storage && (
        <>
          <h3>中心存储</h3>
          <pre>{JSON.stringify(storage, null, 2)}</pre>
          <EdgeStorageSummary />
        </>
      )}
      {tab === "Retention Policy" && connected && (
        <div className="protocol-form">
          <p>
            中心自动策略由服务部署配置读取。每个边缘节点使用自己的策略和审计日志。
          </p>
          <pre>{JSON.stringify(storage?.policy ?? {}, null, 2)}</pre>
          <label>
            数据类别{" "}
            <select
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            >
              <option value="archives">中心完整归档</option>
              <option value="protocol_observation">中心采样</option>
            </select>
          </label>
          <label>
            保留起点 UTC{" "}
            <input
              type="datetime-local"
              value={before}
              onChange={(e) => setBefore(e.target.value)}
            />
          </label>
          <label>
            历史管理令牌{" "}
            <input
              type="password"
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          <button disabled={!before || !token} onClick={() => cleanup(false)}>
            清理预演
          </button>
          <button
            disabled={
              !before || !token || preview !== `${category}/${utc(before)}`
            }
            onClick={() => cleanup(true)}
          >
            确认中心清理范围
          </button>
        </div>
      )}
      {tab === "Audit Log" && connected && (
        <pre>{JSON.stringify(audit ?? [], null, 2)}</pre>
      )}
      {reply != null && (
        <pre role="status">{JSON.stringify(reply, null, 2)}</pre>
      )}
    </section>
  );
}
