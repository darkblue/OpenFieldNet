import { useMemo, useState } from "react";
import { ReplayMap } from "./FlightReview";
import { Plot, useArchive } from "./OfflineReview";
import { PhysicalBench } from "./PhysicalBench";

export const communicationPages = [
  "Command Consistency Lab",
  "Communication Quality",
  "Coverage Lab",
  "Latency & Deadline Lab",
] as const;

type Quantiles = {
  p50: number | null;
  p95: number | null;
  p99: number | null;
  max?: number | null;
  samples?: number;
};
type PathEvidence = {
  path: string;
  session: string;
  received: number;
  received_unique: number;
  delay_ms: Quantiles | null;
  delay_max_ms: number | null;
  rtt_ms: Quantiles;
  jitter_mean_absolute_delay_change_ms: number | null;
  duplicate_rate: number | null;
  out_of_order_rate: number | null;
  not_received_fraction: number | null;
  queue_peak: number;
  queue_drops: number;
  goodput_bytes_per_s: number | null;
  disconnect_s: number;
  aoi_s: number | null;
  one_way_clock: string;
  window_origin_s: number;
  rtt_samples: { at_s: number; ms: number }[];
  windows: { end_s: number; aoi_s: number | null; message_rate_hz: number }[];
};
type Coverage = {
  at_s: number;
  station_id: string;
  station_kind: string;
  session: string;
  status: "COVERED" | "DEGRADED" | "OUTAGE" | "UNKNOWN";
  position: [number, number];
  position_basis: string;
  last_valid_observation_s: number | null;
  valid_until_s: number | null;
  observation: string;
  backhaul: string;
};
type Result = {
  request_id: string;
  outcome: string;
  reason: string;
  value: number;
};
type Command = {
  summary: Record<string, number>;
  requests: {
    name: string;
    actor: string;
    amount: number;
    request_id: string;
    expires_s: number;
  }[];
  deliveries: {
    id: string;
    at_s: number;
    request_id: string;
    path: string;
    session: string;
    status: string;
    confirmed: boolean;
    receipt: Result | null;
  }[];
  recovery: Record<string, string | number | boolean>;
  unknown_before_recovery: number;
};
type Network = {
  paths: PathEvidence[];
  coverage: Coverage[];
  summary: Record<string, number>;
  resources: {
    elapsed_ms: number;
    cpu_ms: number;
    peak_rss_kib_process: number;
    sqlite_bytes: { database: number; wal: number };
  };
  center_health: {
    at_s: number;
    status: string;
    last_live_center_s: number | null;
    stale: boolean;
  }[];
  topology: { dependencies: string[] }[];
  stages: {
    local_encode_ms: Quantiles;
    persist_ms: Quantiles;
    browser_display_ms: number | null;
  };
};
type Run = {
  scenario: string;
  experiment_id: string;
  network: Network;
  command?: Command;
};
type Latency = {
  case: string;
  retention_s: number;
  details_compacted: number;
  initial_requests: number;
  duplicate_copies: number;
  virtual_duplicate_delay_ms: number;
  deadline_ms: number;
  lock_timeout_ms: number;
  first_confirmed: number;
  over_deadline_fraction: number;
  database_bytes: number;
  committed_new: number;
  first_ms: Record<string, Quantiles>;
  duplicate_ms: Quantiles;
  confirmed_via_read_ms: Quantiles;
};
type BrowserEvidence = {
  browser: string;
  samples: {
    mode: string;
    interaction_ms: number;
    response_to_dom_ms: number | null;
  }[];
  mock_input: { axis: number; input_to_dom_ms: number }[];
};
export type CommunicationReport = {
  environment: { platform: string; python: string };
  recorded_at: string;
  runs: Run[];
  latency: Latency[];
  browser?: BrowserEvidence;
  workloads?: {
    bulk_loopback: {
      samples: { received_bytes: number; elapsed_ms: number }[];
    };
    recorded_media: {
      status: string;
      decoder_elapsed_ms?: number;
      decoder_active_before_telemetry?: boolean;
      decoder_active_after_telemetry?: boolean;
      telemetry_only?: { stages: Network["stages"] };
      with_recorded_video_decode?: { stages: Network["stages"] };
    };
  };
};

const labels: Record<string, string> = {
  single: "单路径基准",
  multipath: "多路径与事务故障",
  outages: "站点、回传与共享 Broker 中断",
  "unknown-clock": "跨节点时钟未知",
};
const commands: Record<string, string> = {
  logical_requests: "逻辑请求",
  delivery_attempts: "交付次数",
  reception_records: "接收记录",
  duplicate_deliveries: "重复交付",
  conflicts: "冲突",
  committed_transactions: "提交事务",
  state_changes: "状态变化",
  counter_value: "计数器值",
  confirmed_results: "确认结果",
  unknown_results: "未确认结果",
};
const units = (value: number | null | undefined, digits = 2) =>
  value === null || value === undefined ? "未知" : value.toFixed(digits);
const pct = (value: number | null) =>
  value === null ? "未知" : units(value * 100, 1) + "%";
const quantiles = (row: Quantiles | null) =>
  [row?.p50, row?.p95, row?.p99].map((value) => units(value, 3)).join(" / ");

function Summary({ values }: { values: Record<string, number> }) {
  return (
    <dl className="comm-summary">
      {Object.entries(values).map(([key, value]) => (
        <div key={key}>
          <dt>{commands[key] ?? key}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function CommandEvidence({ run }: { run: Run }) {
  const command = run.command;
  if (!command) return <p>此场景只产生遥测证据。</p>;
  return (
    <>
      <Summary values={command.summary} />
      <p>
        恢复前未确认 {command.unknown_before_recovery}{" "}
        项。回执查询只读取已提交结果。
      </p>
      {Object.keys(command.recovery).length > 0 && (
        <p>
          SQLite 写入回滚 {String(command.recovery.rolled_back)} · 进程退出码{" "}
          {command.recovery.crash_exit_code} · 退出回滚{" "}
          {String(command.recovery.crash_rolled_back)} · 重启退出码{" "}
          {command.recovery.restarted_exit_code}
        </p>
      )}
      <div className="mavlink-scroll">
        <table aria-label="事务交付记录">
          <thead>
            <tr>
              <th>虚拟时间</th>
              <th>请求 ID</th>
              <th>路径 / 会话</th>
              <th>处理状态</th>
              <th>持久回执</th>
              <th>应用确认</th>
            </tr>
          </thead>
          <tbody>
            {command.deliveries.map((entry) => (
              <tr key={entry.id}>
                <td>{units(entry.at_s)} s</td>
                <td>
                  <code>{entry.request_id.slice(0, 8)}</code>
                </td>
                <td>
                  {entry.path} / {entry.session}
                </td>
                <td>{entry.status}</td>
                <td>
                  {entry.receipt
                    ? entry.receipt.outcome + " · " + entry.receipt.reason
                    : "未知"}
                </td>
                <td>{entry.confirmed ? "已收到" : "未收到"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <details>
        <summary>查看原始请求</summary>
        <ul>
          {command.requests.map((item) => (
            <li key={item.request_id}>
              {item.name} · {item.actor} · +{item.amount} · 截止{" "}
              {item.expires_s}s · <code>{item.request_id}</code>
            </li>
          ))}
        </ul>
      </details>
    </>
  );
}

function QualityEvidence({ run }: { run: Run }) {
  const [selected, choose] = useState("");
  const network = run.network;
  const path =
    network.paths.find((item) => item.session === selected) ?? network.paths[0];
  return (
    <>
      <p>
        原始事件 {network.summary.original_events} · 中心唯一事件{" "}
        {network.summary.archived_unique_events} · 收件{" "}
        {network.summary.receptions} · 历史恢复{" "}
        {network.summary.historical_receptions}
      </p>
      <div className="mavlink-scroll">
        <table aria-label="分路径通信质量">
          <thead>
            <tr>
              <th>路径 / 会话</th>
              <th>接收 / 唯一</th>
              <th>延迟 P50 / P95 / P99 ms</th>
              <th>RTT P50 / P95 / P99 ms</th>
              <th>抖动 ms</th>
              <th>AoI s</th>
              <th>丢失 / 重复 / 乱序</th>
              <th>积压峰值 / 丢弃</th>
              <th>有效载荷 B/s</th>
              <th>失联 s</th>
              <th>单向钟质</th>
            </tr>
          </thead>
          <tbody>
            {network.paths.map((item) => (
              <tr key={item.session}>
                <td>
                  {item.path} / {item.session}
                </td>
                <td>
                  {item.received} / {item.received_unique}
                </td>
                <td>{quantiles(item.delay_ms)}</td>
                <td>{quantiles(item.rtt_ms)}</td>
                <td>{units(item.jitter_mean_absolute_delay_change_ms)}</td>
                <td>{units(item.aoi_s)}</td>
                <td>
                  {pct(item.not_received_fraction)} / {pct(item.duplicate_rate)}{" "}
                  / {pct(item.out_of_order_rate)}
                </td>
                <td>
                  {item.queue_peak} / {item.queue_drops}
                </td>
                <td>{units(item.goodput_bytes_per_s)}</td>
                <td>{units(item.disconnect_s)}</td>
                <td>{item.one_way_clock}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p>
        逻辑路径共同资源{" "}
        {Array.from(
          new Set(network.topology.flatMap(({ dependencies }) => dependencies)),
        ).join(" · ")}
      </p>
      {path && (
        <>
          <label>
            趋势会话{" "}
            <select
              aria-label="趋势会话"
              value={path.session}
              onChange={(e) => choose(e.target.value)}
            >
              {network.paths.map((item) => (
                <option key={item.session}>{item.session}</option>
              ))}
            </select>
          </label>
          <div className="comm-plots">
            {path.rtt_samples.length > 0 && (
              <div>
                <h3>虚拟往返 RTT · ms</h3>
                <Plot
                  label="RTT 趋势"
                  points={path.rtt_samples.map((p) => [p.at_s, p.ms])}
                />
              </div>
            )}
            {path.windows.some((window) => window.aoi_s !== null) && (
              <div>
                <h3>虚拟新鲜度 AoI · s</h3>
                <Plot
                  label="AoI 趋势"
                  points={path.windows.flatMap((w) =>
                    w.aoi_s === null
                      ? []
                      : [[w.end_s + path.window_origin_s, w.aoi_s]],
                  )}
                />
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}

function CoverageEvidence({ run }: { run: Run }) {
  const [cursor, setCursor] = useState(3);
  const network = run.network;
  const windows = [...new Set(network.coverage.map((point) => point.at_s))];
  const at = windows.reduce(
    (last, time) => (time <= cursor ? time : last),
    windows[0],
  );
  const points = useMemo(
    () => network.coverage.filter((point) => point.at_s === at),
    [network, at],
  );
  const markers = useMemo(
    () => points.map(({ position, status }) => ({ position, status })),
    [points],
  );
  const center = network.center_health.find((state) => state.at_s === at);
  return (
    <>
      <p>覆盖图标记有时效的合成点证据。点之间和图外区域为 UNKNOWN。</p>
      <label>
        历史证据时间{" "}
        <input
          aria-label="历史证据时间"
          type="range"
          min={windows[0]}
          max={windows.at(-1)}
          step={0.5}
          value={at}
          onChange={(e) => setCursor(Number(e.target.value))}
        />{" "}
        {at.toFixed(1)} s
      </label>
      <p aria-label="中心观测状态">
        中心 {center?.status ?? "UNKNOWN"} · 最后有效接收{" "}
        {units(center?.last_live_center_s)} s{center?.stale && " · 陈旧"}
      </p>
      <ReplayMap path={[]} markers={markers} label="合成覆盖证据地图" />
      <div className="mavlink-scroll">
        <table aria-label="历史覆盖证据">
          <thead>
            <tr>
              <th>站点 / 类型</th>
              <th>状态</th>
              <th>观测 / 回传</th>
              <th>最后观测 / 有效期</th>
              <th>历史位置</th>
            </tr>
          </thead>
          <tbody>
            {points.map((item) => (
              <tr key={item.session}>
                <td>
                  {item.station_id} / {item.station_kind}
                </td>
                <td>{item.status}</td>
                <td>
                  {item.observation} / {item.backhaul}
                </td>
                <td>
                  {units(item.last_valid_observation_s)} /{" "}
                  {units(item.valid_until_s)} s
                </td>
                <td>
                  {item.position.map((value) => value.toFixed(6)).join(", ")} ·{" "}
                  {item.position_basis === "last_observed"
                    ? "最后已知"
                    : "合成站点设定"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function LatencyEvidence({
  trials,
  network,
  workloads,
  browser,
}: {
  trials: Latency[];
  network: Network;
  workloads?: CommunicationReport["workloads"];
  browser?: BrowserEvidence;
}) {
  const stages = network.stages;
  const resources = network.resources;
  const bulk = workloads?.bulk_loopback.samples;
  const media = workloads?.recorded_media;
  return (
    <>
      <p>
        SQLite
        耗时采用本机单调钟。重复交付延时来自虚拟时钟，保留期只用于整理过期详情。
      </p>
      <div className="mavlink-scroll">
        <table aria-label="延迟与截止期限">
          <thead>
            <tr>
              <th>负载</th>
              <th>保留 s / 压缩条数</th>
              <th>首次确认 / 最终提交 / 请求</th>
              <th>虚拟重复参数</th>
              <th>首次 P50 / P95 / P99 ms</th>
              <th>首次最大 ms</th>
              <th>写锁 / 查询 / 提交 P95 ms</th>
              <th>重复 P95 ms</th>
              <th>查询确认 P95 ms</th>
              <th>超截止比例</th>
              <th>DB 字节</th>
            </tr>
          </thead>
          <tbody>
            {trials.map((t) => (
              <tr key={t.case}>
                <td>
                  {t.case} · 写锁 {t.lock_timeout_ms} ms
                </td>
                <td>
                  {t.retention_s} / {t.details_compacted}
                </td>
                <td>
                  {t.first_confirmed} / {t.committed_new} / {t.initial_requests}
                </td>
                <td>
                  {t.duplicate_copies} 次 / {t.virtual_duplicate_delay_ms} ms
                </td>
                <td>{quantiles(t.first_ms.elapsed)}</td>
                <td>{units(t.first_ms.elapsed.max, 3)}</td>
                <td>
                  {[
                    t.first_ms.write_lock.p95,
                    t.first_ms.identity_lookup.p95,
                    t.first_ms.commit.p95,
                  ]
                    .map((n) => units(n, 3))
                    .join(" / ")}
                </td>
                <td>{units(t.duplicate_ms.p95, 3)}</td>
                <td>{units(t.confirmed_via_read_ms.p95, 3)}</td>
                <td>
                  {pct(t.over_deadline_fraction)} / {t.deadline_ms} ms
                </td>
                <td>{t.database_bytes}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="comm-plots">
        <div>
          <h3>每组首次事务 P95 · ms</h3>
          <Plot
            label="首次事务尾部延迟"
            points={trials.flatMap((t, index) =>
              t.first_ms.elapsed.p95 === null
                ? []
                : [[index, t.first_ms.elapsed.p95]],
            )}
          />
        </div>
      </div>
      <p>
        生成与编码 P95 {units(stages.local_encode_ms.p95, 3)} ms · 中心持久化
        P95 {units(stages.persist_ms.p95, 3)} ms · 浏览器显示{" "}
        {units(stages.browser_display_ms)}
      </p>
      {bulk?.length && (
        <p>
          回环批量文件 · {bulk.length} 次 · 每次 {bulk[0].received_bytes} B ·
          最长 {units(Math.max(...bulk.map(({ elapsed_ms }) => elapsed_ms)), 3)}{" "}
          ms
        </p>
      )}
      {media && (
        <p>
          本机录像解码 {media.status} · 解码 {units(media.decoder_elapsed_ms)}{" "}
          ms · 受控并发持久化 P95{" "}
          {units(media.telemetry_only?.stages.persist_ms.p95, 3)} →{" "}
          {units(media.with_recorded_video_decode?.stages.persist_ms.p95, 3)} ms
        </p>
      )}
      {browser && (
        <div className="mavlink-scroll">
          <table aria-label="浏览器本地测量">
            <thead>
              <tr>
                <th>Chromium {browser.browser} 工作负载</th>
                <th>样本数</th>
                <th>最大值 ms</th>
              </tr>
            </thead>
            <tbody>
              {["normal", "event-loop-work"].map((mode) => {
                const subset = browser.samples.filter(
                  (sample) => sample.mode === mode,
                );
                return (
                  <tr key={mode}>
                    <td>{mode} · 切入工作区至 DOM</td>
                    <td>{subset.length}</td>
                    <td>
                      {units(
                        subset.length
                          ? Math.max(
                              ...subset.map((sample) => sample.interaction_ms),
                            )
                          : null,
                        3,
                      )}
                    </td>
                  </tr>
                );
              })}
              <tr>
                <td>Mock 滑杆事件至 DOM</td>
                <td>{browser.mock_input.length}</td>
                <td>
                  {units(
                    browser.mock_input.length
                      ? Math.max(
                          ...browser.mock_input.map(
                            (sample) => sample.input_to_dom_ms,
                          ),
                        )
                      : null,
                    3,
                  )}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
      <p>
        实验进程 CPU {units(resources.cpu_ms)} ms · RSS 峰值{" "}
        {resources.peak_rss_kib_process} KiB · SQLite / WAL{" "}
        {resources.sqlite_bytes.database} / {resources.sqlite_bytes.wal} B
      </p>
    </>
  );
}

export function CommunicationLabs({
  page,
  openReplay,
  operator,
}: {
  page: string;
  operator: boolean;
  openReplay: (key: string) => void;
}) {
  const archive = useArchive<CommunicationReport>(
    "/api/v1/review/communication",
  );
  const [choice, setChoice] = useState("");
  const [physical, setPhysical] = useState(false);
  const data = archive.data;
  const fallback = page === "Coverage Lab" ? "outages" : "multipath";
  const available = (data?.runs ?? []).filter(
    (run) => page !== "Command Consistency Lab" || run.command,
  );
  const run =
    available.find((item) => item.scenario === (choice || fallback)) ??
    available[0];
  return (
    <section className="panel research comm-lab" aria-label={page}>
      <h2>{page}</h2>
      {page === "Communication Quality" && (
        <label>
          证据视图{" "}
          <select value={physical ? "bench" : "software"} onChange={(event) => setPhysical(event.target.value === "bench")}>
            <option value="software">合成软件实验</option>
            <option value="bench">台架报告</option>
          </select>
        </label>
      )}
      {physical && <PhysicalBench operator={operator} openReplay={openReplay} />}
      {!physical && archive.error && <p role="alert">无法读取实验报告。</p>}
      {!physical && run && data && (
        <>
          <p>
            合成软件实验 · {data.environment.platform} · Python{" "}
            {data.environment.python} · <time>{data.recorded_at}</time>
          </p>
          <p>
            实验 <code>{run.experiment_id}</code>
          </p>
          <div className="research-actions">
            <label>
              实验场景{" "}
              <select
                aria-label="实验场景"
                value={run.scenario}
                onChange={(e) => setChoice(e.target.value)}
              >
                {available.map((item) => (
                  <option value={item.scenario} key={item.scenario}>
                    {labels[item.scenario] ?? item.scenario}
                  </option>
                ))}
              </select>
            </label>
            <button onClick={() => openReplay("comm:" + run.scenario)}>
              在 Flight Review 中回放
            </button>
            <a href="/api/v1/review/communication" download="phase-07-4.json">
              下载实验报告
            </a>
          </div>
          {page === "Command Consistency Lab" && <CommandEvidence run={run} />}
          {page === "Communication Quality" && <QualityEvidence run={run} />}
          {page === "Coverage Lab" && <CoverageEvidence run={run} />}
          {page === "Latency & Deadline Lab" && (
            <LatencyEvidence
              trials={data.latency}
              network={run.network}
              workloads={data.workloads}
              browser={data.browser}
            />
          )}
        </>
      )}
    </section>
  );
}
