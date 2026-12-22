import { EdgeManagement } from "./EdgeManagement";
import { useEffect, useState } from "react";
import { LiveVideo } from "./LiveVideo";
import type { Topology } from "./DynamicTopology";
import type { GroundMeta } from "./GroundReview";
import { useArchive } from "./OfflineReview";
import "./monitor.css";

const base = "/api/v1/review/acceptance";
const roles = ["pi4-mobile", "pi4-fixed", "pi3-observer", "windows"];
const uuid = /^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/i;
type Build = {
  version?: string;
  stage?: string;
  git_commit?: string;
  build_id?: string;
  manifest_sha256?: string;
};
type Inventory = {
  kind: string;
  device: string;
  hardware: string;
  architecture: string;
  verification: string;
  observed_at: string;
  process_started_at: string;
  installed_at: string;
  configuration_sha256: string;
  running_package: Build;
  installed_package: Build;
  phase85?: { node_id: string; protocols: Record<string, string>; same_boot_config_build: boolean };
};
function Software({ row }: { row: Inventory }) {
  return (
    <article className="monitor-node" style={{ overflowWrap: "anywhere" }}>
      <strong>
        {row.device} · {row.hardware} · {row.architecture}
      </strong>{" "}
      <b data-state={row.verification}>{row.verification}</b>
      {(
        [
          ["磁盘安装", row.installed_package, row.installed_at],
          ["进程运行", row.running_package, row.process_started_at],
        ] as const
      ).map(([label, p, time]) => (
        <div key={label}>
          <p>
            {label} · {p?.version ?? "UNKNOWN"} · Phase {p?.stage ?? "UNKNOWN"}{" "}
            · {p?.build_id ?? "UNKNOWN"}
          </p>
          <small>
            {time ?? "UNKNOWN"} · Git {p?.git_commit ?? "UNKNOWN"}
          </small>
        </div>
      ))}
      <details>
        <summary>配置与清单摘要</summary>配置{" "}
        {row.configuration_sha256 ?? "UNKNOWN"}
        <p>安装 {row.installed_package?.manifest_sha256 ?? "UNKNOWN"}</p>
        <p>运行 {row.running_package?.manifest_sha256 ?? "UNKNOWN"}</p>
      </details>
      <small>观测时间 {row.observed_at ?? "UNKNOWN"}</small>
    </article>
  );
}
type Reading = {
  inventory?: Inventory;
  device: string;
  experiment: string;
  boot_session: string;
  session: string;
  actual: number;
  interval_s: number;
  at: string;
  state: string;
  source: string;
  missed: number;
  errors: number;
  disk_free_bytes?: number;
  temperature?: { value: number }[];
  cpu_pct?: number;
  peak_rss_kib?: number;
  camera_state?: string;
  clock?: { state: string; time_source: string; measured_at: string };
};
type Feed = {
  sample?: Reading;
  progress?: number;
  changed?: boolean;
  error?: string;
};
type Props = { operator: boolean; openReplay: (key: string) => void };
type Directory = {
  getFileHandle: (name: string) => Promise<{ getFile: () => Promise<File> }>;
};

// Check only file length. File bytes and paths never leave the operator's browser.
function useRecording() {
  type Handle = { getFile: () => Promise<File> };
  const [handle, watch] = useState<Handle>();
  const [progress, set] = useState<number>();
  async function pick() {
    set(undefined);
    watch(undefined);
    try {
      const [file] = await (
        window as unknown as { showOpenFilePicker: () => Promise<Handle[]> }
      ).showOpenFilePicker();
      watch(file);
    } catch {
      watch(undefined);
    }
  }
  useEffect(() => {
    if (!handle) return;
    let closed = false,
      timer = 0,
      previous: number | undefined;
    const read = async () => {
      try {
        const { size } = await handle.getFile();
        if (closed) return;
        if (previous !== undefined && size > previous) set(performance.now());
        if (previous !== undefined && size < previous) set(undefined);
        previous = size;
      } catch {
        if (!closed) set(undefined);
        previous = undefined;
      }
      if (!closed) timer = window.setTimeout(read, 1500);
    };
    void read();
    return () => {
      closed = true;
      clearTimeout(timer);
    };
  }, [handle]);
  return {
    pick,
    handle,
    progress,
    stop: () => {
      set(undefined);
      watch(undefined);
    },
  };
}

function useRecorder() {
  const [folder, setFolder] = useState<Directory>();
  const [feed, set] = useState<Feed>({});
  async function pick() {
    try {
      const handle = await (
        window as unknown as { showDirectoryPicker: () => Promise<Directory> }
      ).showDirectoryPicker();
      set({});
      setFolder(handle);
    } catch {
      setFolder(undefined);
      set({
        error: "请使用 HTTPS 或 localhost 的 Chrome / Edge，授权只读实验目录",
      });
    }
  }
  useEffect(() => {
    if (!folder) return;
    let closed = false,
      timer = 0;
    async function read() {
      try {
        const file = await (
          await folder!.getFileHandle("status.json")
        ).getFile();
        if (file.size > 131072) throw Error();
        const s: Reading = JSON.parse(await file.text());
        if (
          s.source !== "LINUX_READ_ONLY" ||
          !uuid.test(s.experiment) ||
          !uuid.test(s.session) ||
          typeof s.device !== "string" ||
          !Number.isInteger(s.actual) ||
          !Number.isFinite(s.interval_s) ||
          s.interval_s <= 0 ||
          !Number.isFinite(Date.parse(s.at)) ||
          typeof s.state !== "string" ||
          (s.clock != null &&
            (typeof s.clock.state !== "string" ||
              typeof s.clock.time_source !== "string" ||
              typeof s.clock.measured_at !== "string"))
        )
          throw Error();
        const stamp = performance.now();
        if (!closed)
          set((old) => {
            const p = old.sample;
            const changed =
              !!p &&
              (p.session !== s.session ||
                p.boot_session !== s.boot_session ||
                p.experiment !== s.experiment ||
                p.device !== s.device ||
                s.actual < p.actual);
            return {
              sample: s,
              changed: changed || old.changed,
              progress:
                !p || changed
                  ? undefined
                  : s.actual > p.actual
                    ? stamp
                    : old.progress,
            };
          });
      } catch {
        if (!closed) set({ error: "UNKNOWN · 无法读取 status.json" });
      }
      if (!closed) timer = window.setTimeout(read, 1000);
    }
    void read();
    return () => {
      closed = true;
      clearTimeout(timer);
    };
  }, [folder]);
  return {
    feed,
    pick,
    stop: () => {
      setFolder(undefined);
      set({});
    },
  };
}
function health(s?: Reading) {
  const n = (x?: number, scale = 1) =>
    typeof x === "number" ? (x / scale).toFixed(1) : "—";
  return s
    ? "CPU " +
        n(s.cpu_pct) +
        "% · 峰值 RSS " +
        n(s.peak_rss_kib, 1024) +
        " MiB · " +
        n(s.temperature?.[0]?.value) +
        " °C · 可用 " +
        n(s.disk_free_bytes, 1024 ** 3) +
        " GiB"
    : "设备健康 UNKNOWN";
}
function state(f: Feed, now: number) {
  const s = f.sample;
  if (!s) return "UNKNOWN";
  if (s.state !== "RECORDING") return "最后记录 " + s.state;
  if (f.progress === undefined) return "等待连续样本";
  return now - f.progress > Math.max(3000, 3000 * s.interval_s)
    ? "STALE · UNKNOWN"
    : "RECORDING";
}
type Manifest = {
  status: string;
  checks: Record<string, string>;
  missing: string[];
  reports: Inventory[];
  ground: GroundMeta[];
  media: unknown[];
  logs: unknown[];
};
function Acceptance({
  experiment,
  operator,
  openReplay,
}: { experiment: string } & Props) {
  const url = base + "/" + experiment;
  const { data, error, reload } = useArchive<Manifest>(url);
  const [role, change] = useState(roles[0]);
  const [message, note] = useState("");
  async function importFile(file?: File) {
    if (!file || file.size > 131072) {
      note("请选择 128 KiB 内的脱敏 JSON");
      return;
    }
    note("正在校验");
    const r = await fetch(url + "/" + role, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: file,
    }).catch(() => null);
    if (!r?.ok) {
      note("拒绝导入 · " + (r?.status ?? "服务不可用"));
      return;
    }
    note((await r.json()).duplicate ? "已有相同证据" : "证据已归档");
    reload();
  }
  return (
    <>
      {operator && (
        <div className="research-actions">
          <select
            aria-label="验收节点"
            value={role}
            onChange={(e) => change(e.target.value)}
          >
            {roles.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
          <label>
            导入脱敏验收 JSON{" "}
            <input
              type="file"
              accept=".json"
              onChange={(e) => {
                void importFile(e.target.files?.[0]);
                e.target.value = "";
              }}
            />
          </label>
          {message}
        </div>
      )}
      {error ? (
        <p>证据索引不可用 · UNKNOWN</p>
      ) : (
        data && (
          <>
            <p>
              <strong>{data.status}</strong> · 待补 {data.missing.length} 项 ·
              报告 {data.reports.length} · 历史卷 {data.ground.length} · 录像{" "}
              {data.media.length} · 日志 {data.logs.length}　
              <a href={url} download="experiment-manifest.json">
                下载实验清单
              </a>
            </p>
            <h3>Device Software Inventory · 历史快照</h3>
            {data.reports.some((r) => r.kind === "inventory") ? (
              data.reports
                .filter((r) => r.kind === "inventory")
                .map((r) => <Software key={r.device} row={r} />)
            ) : (
              <p>UNKNOWN · 请导入节点诊断 inventory JSON</p>
            )}
            <div className="monitor-checks">
              {Object.entries(data.checks).map(([k, v]) => (
                <div key={k}>
                  {k} <b data-state={v}>{v}</b>
                </div>
              ))}
            </div>
            {data.reports.filter((r) => r.phase85).map((r) => (
              <div key={r.phase85!.node_id}>
                <strong>{r.phase85!.node_id} · 历史板卡验收</strong>
                <ul>{Object.entries(r.phase85!.protocols).map(([name, value]) =>
                  <li key={name}>{name} · {value}</li>
                )}</ul>
              </div>
            ))}
            <div className="research-actions">
              {Array.from(new Set(data.ground.map((r) => r.series_id)))
                .filter(Boolean)
                .map((id) => (
                  <button key={id} onClick={() => openReplay("series:" + id)}>
                    Series Review · {id?.slice(0, 8)}
                  </button>
                ))}
              {data.ground
                .filter((r) => !r.series_id)
                .map((r) => (
                  <button
                    key={r.session}
                    onClick={() => openReplay("ground:" + r.session)}
                  >
                    历史回放 · {r.hardware}
                  </button>
                ))}
            </div>
          </>
        )
      )}
    </>
  );
}
export function GroundMonitor(props: Props) {
  const archives = useArchive<{ runs: GroundMeta[] }>("/api/v1/review/ground");
  const reports = useArchive<string[]>(base);
  const [topology, setTopology] = useState<Topology>();
  const [exp, setExp] = useState("");
  const [now, tick] = useState(performance.now());
  const [selected, select] = useState(0);
  const nodes = [useRecorder(), useRecorder(), useRecorder()];
  const recording = useRecording();
  const writing =
    recording.progress !== undefined && now - recording.progress < 5000;
  const current = nodes[selected].feed;
  const label = state(current, now);
  const live = label === "RECORDING" ? current.sample : undefined;
  const [station, name] = useState("");
  useEffect(() => {
    const timer = setInterval(() => tick(performance.now()), 500);
    const abort = new AbortController();
    let later = 0;
    async function poll() {
      try {
        const r = await fetch("/api/v1/sitl-topology", {
          signal: AbortSignal.any([abort.signal, AbortSignal.timeout(3500)]),
        });
        if (!r.ok) throw Error();
        setTopology(await r.json());
      } catch {
        setTopology(undefined);
      }
      if (!abort.signal.aborted) later = window.setTimeout(poll, 2500);
    }
    void poll();
    return () => {
      clearInterval(timer);
      clearTimeout(later);
      abort.abort();
    };
  }, []);
  return (
    <div className="monitor">
      <section className="panel research">
        <div className="section-title">
          <h2>Ground Test Monitor</h2>
          <span className="chip">只读观察</span>
        </div>
        <p>
          接入已挂载的实验目录。连续采样只证明本地进度，视频与节点独立，未作帧级关联。
        </p>
        <label>
          本地观察站{" "}
          <input
            placeholder="观察站名称"
            maxLength={48}
            value={station}
            onChange={(e) => name(e.target.value)}
          />
        </label>
        <div className="research-actions">
          <button onClick={recording.pick}>观察录像文件增长</button>
          {recording.handle && (
            <button onClick={recording.stop}>停止观察文件</button>
          )}
          <small>独立文件 · 只读大小，不验证帧完整性</small>
        </div>
      </section>
      <div className="monitor-grid">
        <LiveVideo
          overlay={[
            "观察站 " +
              (station || "UNKNOWN") +
              (writing ? " · 录像文件增长中" : " · 录像 UNKNOWN"),
            "实验 " + (current.sample?.experiment ?? "UNKNOWN"),
            (current.sample?.device ?? "—") + " · 记录器 " + label,
            health(live),
            "浏览器 UTC " +
              new Date().toISOString().slice(11, 19) +
              " · 节点 " +
              String(live?.clock?.time_source ?? "UNKNOWN") +
              " / " +
              String(live?.clock?.state ?? "UNKNOWN"),
          ]}
        />
        <section className="panel research">
          <h3>地面节点 · 本地记录器</h3>
          {nodes.map(({ feed, pick, stop }, i) => {
            const s = feed.sample,
              status = state(feed, now),
              fresh = status === "RECORDING" ? s : undefined;
            return (
              <article
                key={i}
                className="monitor-node"
                data-selected={i === selected}
              >
                <div className="research-actions">
                  <label>
                    <input
                      type="radio"
                      checked={selected === i}
                      onChange={() => select(i)}
                    />
                    {s?.device ?? "节点 " + (i + 1)}
                  </label>
                  <button onClick={pick}>选择目录</button>
                  {s && <button onClick={stop}>断开查看</button>}
                  <b data-state={status}>{status}</b>
                </div>
                {feed.error ||
                  (s && (
                    <>
                      <p>
                        {feed.changed && "重启或会话变化 · "}
                        {s.source} · 最后更新 {s.at}
                      </p>
                      <p>
                        {s.experiment} · 最后计数 {String(s.actual)} · 缺测{" "}
                        {String(s.missed ?? "—")} · 错误{" "}
                        {String(s.errors ?? "—")}
                      </p>
                      <p>
                        {health(fresh)} · 相机枚举{" "}
                        {String(fresh?.camera_state ?? "UNKNOWN")}
                      </p>
                      <p>
                        节点时钟{" "}
                        {String(fresh?.clock?.time_source ?? "UNKNOWN")} /{" "}
                        {String(fresh?.clock?.state ?? "UNKNOWN")} ·{" "}
                        {String(fresh?.clock?.measured_at ?? "误差未知")}
                      </p>
                      <button onClick={() => setExp(s.experiment)}>
                        查看本次历史归档
                      </button>
                    </>
                  ))}
                {fresh?.inventory && <Software row={fresh.inventory} />}
                <ServiceTail now={now} key={s?.session ?? i} />
              </article>
            );
          })}
          <details>
            <summary>SITL · 独立仿真站点</summary>
            {topology?.nodes.length
              ? topology.nodes.map((n) => (
                  <p key={n.station_id}>
                    {n.station_id} ·{" "}
                    {n.dimensions.process?.valid
                      ? n.dimensions.process.state
                      : "UNKNOWN"}{" "}
                    · {n.dimensions.process?.observed_at ?? "—"}
                  </p>
                ))
              : "UNKNOWN"}
          </details>
        </section>
      </div>
      <EdgeManagement
        inventory={nodes.flatMap(({ feed }) =>
          state(feed, now) === "RECORDING" && feed.sample?.inventory
            ? [feed.sample.inventory]
            : [],
        )}
      />
      <section className="panel research">
        <div className="section-title">
          <h2>Hardware Acceptance Center</h2>
          <span className="chip">历史证据 · REPLAY</span>
        </div>
        <div className="research-actions">
          <label>
            实验编号{" "}
            <input
              list="archived-experiments"
              size={38}
              placeholder="UUID"
              value={exp}
              onChange={(e) => setExp(e.target.value.trim())}
            />
          </label>
          <datalist id="archived-experiments">
            {Array.from(
              new Set([
                ...(reports.data ?? []),
                ...(archives.data?.runs.map((x) => x.experiment) ?? []),
              ]),
            ).map((id) => (
              <option value={id} key={id} />
            ))}
          </datalist>
          <button onClick={() => props.openReplay("synthetic-flight-demo")}>
            打开历史回放 · 合成样例
          </button>
        </div>
        {uuid.test(exp) ? (
          <Acceptance key={exp} {...props} experiment={exp} />
        ) : (
          <p>输入或选择历史实验 UUID。验收结果只评价提交的材料。</p>
        )}
      </section>
    </div>
  );
}

// Inspect the producer's existing JSONL without sending local service logs to the API.
function ServiceTail({ now }: { now: number }) {
  const [file, setFile] = useState<{ getFile: () => Promise<File> }>();
  const [view, set] = useState<{ text: string; until?: number }>({
    text: "UNKNOWN",
  });
  async function choose() {
    setFile(undefined);
    set({ text: "UNKNOWN" });
    try {
      const [handle] = await (
        window as unknown as {
          showOpenFilePicker: () => Promise<{ getFile: () => Promise<File> }[]>;
        }
      ).showOpenFilePicker();
      setFile(handle);
    } catch {
      set({ text: "未授权或浏览器不支持" });
    }
  }
  useEffect(() => {
    if (!file) return;
    let closed = false,
      timer = 0,
      last = -1,
      run = "";
    async function read() {
      try {
        const f = await file!.getFile();
        const header = JSON.parse(
          (await f.slice(0, 65536).text()).split("\n")[0],
        );
        const tail = JSON.parse(
          (await f.slice(-65536).text()).trim().split("\n").pop()!,
        );
        if (closed) return;
        if (
          header.kind !== "environment" ||
          header.schema !== 2 ||
          !(header.sample_interval_s > 0 && header.sample_interval_s <= 3600)
        )
          throw Error();
        if (tail.kind !== "sample") {
          set({
            text:
              tail.kind === "summary" || tail.kind === "end"
                ? "历史 · 采样已结束"
                : "UNKNOWN",
          });
          last = -1;
        } else if (Number.isInteger(tail.sequence)) {
          if (run !== header.started_at || last < 0 || tail.sequence < last)
            set({ text: "等待新服务样本" });
          else if (tail.sequence > last) {
            const rows = Object.keys(header.required_services)
              .slice(0, 16)
              .map((key) => {
                const s = tail.services[key];
                return (
                  key +
                  " / " +
                  String(s?.role ?? "—") +
                  " · " +
                  String(s?.state ?? "UNKNOWN") +
                  (s?.service_exit?.NRestarts != null
                    ? " · 重启 " + s.service_exit.NRestarts
                    : "")
                );
              });
            set({
              text:
                String(header.mode) +
                " · " +
                String(tail.at) +
                " · " +
                (rows.join(" | ") || "UNKNOWN"),
              until:
                performance.now() +
                Math.max(6000, 3000 * header.sample_interval_s),
            });
          }
          last = tail.sequence;
          run = header.started_at;
        } else throw Error();
      } catch {
        last = -1;
        if (!closed) set({ text: "UNKNOWN" });
      }
      if (!closed) timer = window.setTimeout(read, 2000);
    }
    void read();
    return () => {
      closed = true;
      clearTimeout(timer);
    };
  }, [file]);
  return (
    <details>
      <summary>节点服务 · 独立 JSONL</summary>
      <p>人工选择本站的 edge_pi_bench 报告。只在采样推进时显示服务状态。</p>
      <button onClick={choose}>选择服务日志</button>
      {file && (
        <button
          onClick={() => {
            setFile(undefined);
            set({ text: "UNKNOWN" });
          }}
        >
          停止读取
        </button>
      )}
      <p>{view.until && now > view.until ? "STALE · UNKNOWN" : view.text}</p>
    </details>
  );
}
