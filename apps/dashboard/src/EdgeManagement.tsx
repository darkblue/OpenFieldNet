import { useState } from "react";
import { EdgeStorageSummary } from "./EdgeStorageSummary";

type Snapshot = {
  device: string;
  architecture: string;
  hardware: string;
  observed_at: string;
  verification: string;
  installed_package?: Build;
  running_package?: Build;
  gnss_recording?: string;
  configuration_sha256?: string;
};
type Build = {
  development_phase?: string;
  feature_manifest?: { gnss_passive?: string };
  version?: string;
  build_id?: string;
  git_commit?: string;
  manifest_sha256?: string;
};
type Row = Record<string, string>;
const fields =
  "transaction device state target from_version from_build build_id commit configuration_sha256 manifest from_manifest reason health service signature direction at started ended approved protected channel".split(
    " ",
  );
const text = (value: unknown) =>
  typeof value === "string" || typeof value === "boolean"
    ? String(value).slice(0, 200)
    : "UNKNOWN";
const base = "https://github.com/darkblue/OpenFieldNet/releases/";
function download(rows: unknown) {
  return (
    "data:application/json;charset=utf-8," +
    encodeURIComponent(JSON.stringify(rows, null, 2))
  );
}
type Device = Snapshot & {
  os?: string;
  features?: string;
  channel?: string;
  protected?: string;
  last?: string;
  environment?: string;
  smoke?: string;
  service?: string;
};
export function EdgeManagement({ inventory = [] }: { inventory?: Snapshot[] }) {
  const [devices, setDevices] = useState<Device[]>([]);
  const [reports, setReports] = useState<Row[]>([]);
  const [history, setHistory] = useState<Row[]>([]);
  const [indexes, setIndexes] = useState<Row[]>([]);
  const [target, setTarget] = useState("");
  const [filter, setFilter] = useState("");
  const [node, setNode] = useState("pi4-mobile");
  const [selected, select] = useState<string[]>([]);
  const [message, note] = useState("");
  const all: Device[] = [...devices, ...inventory];
  const release = indexes.find((i) => i.build_id + i.channel === target);
  const plan = all
    .filter((d) => selected.includes(d.device))
    .map((d) => ({
      device: d.device,
      observed_at: d.observed_at,
      from: d.installed_package?.build_id,
      target: release?.build_id,
      channel: release?.channel,
      version: release?.version,
      precheck: d.protected === "true" ? "BLOCKED" : "LOCAL_CHECK_REQUIRED",
      impact: "停止本节点服务 · 需人工重启",
      approval: "WAITING_APPROVAL",
    }));
  const visible = history.filter((row) =>
    [row.device, row.transaction, row.state, row.build_id, row.target]
      .join(" ")
      .toLowerCase()
      .includes(filter.toLowerCase()),
  );
  async function load(f?: File) {
    if (!f) return;
    try {
      if (f.size > 1024 * 1024) throw Error();
      const raw = JSON.parse(await f.text());
      if (raw.kind === "gnss_acceptance") {
        if (
          ![3, 5].includes(raw.level) ||
          !["NOT_RUN", "BLOCKED", "FAIL", "PASS"].includes(raw.result) ||
          typeof raw.device !== "string" ||
          !/^[0-9a-f]{64}$/.test(raw.build?.manifest_sha256) ||
          raw.build_verification !== "MATCH" ||
          raw.build.manifest_sha256 !== raw.installed_build?.manifest_sha256
        )
          throw Error();
        const report = {
          device: text(raw.device),
          digest: text(raw.build.manifest_sha256),
          level: String(raw.level),
          result: text(raw.result),
          at: text(raw.finished_at),
        };
        setReports((previous) => [report, ...previous].slice(0, 100));
      } else if (Array.isArray(raw)) {
        if (
          raw.length > 500 ||
          !raw.every(
            (x) =>
              typeof x?.transaction === "string" &&
              typeof x?.state === "string",
          )
        )
          throw Error();
        const rows = raw.map((x) =>
          Object.fromEntries(
            fields.map((k) => [
              k,
              text(x[k] ?? (k === "device" ? node : null)),
            ]),
          ),
        );
        setHistory((old) =>
          Array.from(
            new Map(
              [...old, ...rows].map((r) => [JSON.stringify(r), r]),
            ).values(),
          ).slice(0, 2000),
        );
      } else if (
        raw.repository === "darkblue/OpenFieldNet" &&
        /^0\.\d+\.\d+$/.test(raw.version) &&
        raw.tag === "v" + raw.version &&
        ["candidate", "stable", "development"].includes(raw.channel) &&
        raw.assets?.arm64 &&
        raw.assets?.amd64
      ) {
        const row = Object.fromEntries(
          ["channel", "version", "build_id", "commit", "created", "tag"].map(
            (k) => [k, text(raw[k])],
          ),
        );
        setIndexes((old) =>
          [
            row,
            ...old.filter(
              (x) => x.build_id !== row.build_id || x.channel !== row.channel,
            ),
          ].slice(0, 30),
        );
        setTarget(row.build_id + row.channel);
      } else if (raw.current?.package || raw.kind === "inventory") {
        const p = raw.current?.package ?? raw.installed_package;
        const r = raw.running_package ?? raw.running?.[0]?.package;
        const build = (b?: Build) => ({
          version: text(b?.version),
          development_phase: text(b?.development_phase),
          feature_manifest: {
            gnss_passive: text(b?.feature_manifest?.gnss_passive),
          },
          build_id: text(b?.build_id),
          git_commit: text(b?.git_commit),
          manifest_sha256: text(b?.manifest_sha256),
        });
        const item = {
          device: text(raw.device ?? raw.last?.device ?? node),
          architecture: text(raw.architecture),
          hardware: text(raw.hardware),
          os: text(raw.os),
          features: text(raw.current?.features),
          channel: text(raw.policy?.channel),
          last: text(raw.last?.state),
          environment: text(raw.storage?.state ?? raw.last?.environment),
          smoke: text(raw.last_smoke?.runtime ?? raw.last?.runtime_smoke),
          service: text(raw.last?.service),
          protected: text(raw.protected),
          gnss_recording: text(raw.gnss_recording),
          installed_package: build(p),
          running_package: build(r),
          observed_at: text(raw.observed_at),
          configuration_sha256: text(
            raw.configuration_sha256 ?? raw.last?.configuration_sha256,
          ),
          verification:
            raw.restart_required ||
            (r?.manifest_sha256 && r.manifest_sha256 !== p?.manifest_sha256)
              ? "RESTART_REQUIRED"
              : text(raw.verification),
        };
        setDevices((old) => [item, ...old].slice(0, 100));
      } else throw Error();
      note("已载入本地副本 · 未上传");
    } catch {
      note("文件无效或超过 1 MiB，原有记录已保留");
    }
  }
  return (
    <section className="panel research">
      <div className="section-title">
        <h2>Edge Device Management · 边缘设备版本管理</h2>
        <span className="chip">历史快照 · 在线状态 UNKNOWN</span>
      </div>
      <p>
        按设备载入脱敏的 status、inventory、history 、GNSS 实机自检 report.json
        或发布索引。缺少节点标识时采用所选归属。快照不会更新实时状态。
      </p>
      <div className="research-actions">
        <select
          aria-label="文件归属"
          value={node}
          onChange={(e) => setNode(e.target.value)}
        >
          {["pi4-mobile", "pi4-fixed", "pi3-observer"].map((x) => (
            <option key={x}>{x}</option>
          ))}
        </select>
        <label>
          载入维护 JSON{" "}
          <input
            type="file"
            accept=".json"
            onChange={(e) => {
              void load(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
        </label>
        {message}
        <a href={base + "latest"}>正式发布与说明</a>
        <a href="https://github.com/darkblue/OpenFieldNet/actions/workflows/phase-06-edge.yml">
          原生候选包
        </a>
        <a href="https://github.com/darkblue/OpenFieldNet/blob/main/KNOWN_ISSUES.md">
          已知问题
        </a>
      </div>
      <details><summary>查询边缘存储摘要</summary><EdgeStorageSummary /></details>
      {indexes.map((i) => (
        <article key={i.build_id + i.channel} className="monitor-node">
          <label>
            <input
              type="radio"
              checked={target === i.build_id + i.channel}
              onChange={() => setTarget(i.build_id + i.channel)}
            />{" "}
            {i.channel} · {i.version} · {i.build_id}
          </label>
          <p>
            {i.created} · {i.commit} · 构建与签名待设备核验
          </p>
          {i.channel === "stable" &&
            ["arm64", "amd64"].map((a) => (
              <a
                key={a}
                href={
                  base +
                  "download/" +
                  i.tag +
                  "/ofn-edge-" +
                  i.version +
                  "-" +
                  a +
                  ".zip"
                }
              >
                {" "}
                {a}{" "}
              </a>
            ))}
        </article>
      ))}
      {all.map((d, n) => (
        <article className="monitor-node" key={n}>
          <label>
            <input
              type="checkbox"
              checked={selected.includes(d.device)}
              onChange={(e) =>
                select(
                  e.target.checked
                    ? [...selected, d.device]
                    : selected.filter((x) => x !== d.device),
                )
              }
            />{" "}
            {d.device} · {d.hardware} · {d.os ?? "UNKNOWN"} · {d.architecture}
          </label>
          <p>
            安装 {d.installed_package?.version} /{" "}
            {d.installed_package?.build_id} · 运行 {d.running_package?.version}{" "}
            / {d.running_package?.build_id} · {d.verification}
          </p>
          <p>
            开发阶段（安装 / 运行）{" "}
            {text(d.installed_package?.development_phase)} /{" "}
            {text(d.running_package?.development_phase)} · GNSS（安装 / 运行）{" "}
            {text(d.installed_package?.feature_manifest?.gnss_passive)} /{" "}
            {text(d.running_package?.feature_manifest?.gnss_passive)} ·
            快照时记录状态 {text(d.gnss_recording)} · GNSS
            实机验收（本地报告，未独立认证）{" "}
            {reports
              .filter(
                (r) =>
                  r.device === d.device &&
                  r.digest === d.installed_package?.manifest_sha256,
              )
              .map((r) => "L" + r.level + " " + r.result + " " + r.at)
              .join(" · ") || "UNKNOWN"}
          </p>
          <p>
            功能 {d.features ?? "UNKNOWN"} · 渠道 {d.channel ?? "UNKNOWN"} ·
            保护 {d.protected ?? "UNKNOWN"} · 最近结果 {d.last ?? "UNKNOWN"} ·{" "}
            {d.observed_at}
          </p>
          <p>
            历史环境 {d.environment ?? "UNKNOWN"} · 采样 {d.smoke ?? "UNKNOWN"}{" "}
            · 安装时服务 {d.service ?? "UNKNOWN"}
          </p>
          <details>
            <summary>安装与进程来源</summary>安装 Git{" "}
            {d.installed_package?.git_commit} · 运行 Git{" "}
            {d.running_package?.git_commit} · 配置 {d.configuration_sha256} ·
            清单 {d.installed_package?.manifest_sha256}
          </details>
        </article>
      ))}
      {release && plan.length > 0 && (
        <>
          <h3>本地维护计划 · 待人工审批</h3>
          {plan.map((p, i) => (
            <p key={i}>
              {p.device} → {p.version} · {p.precheck} · {p.impact}
            </p>
          ))}
          <a download="maintenance-plan.json" href={download(plan)}>
            导出计划
          </a>
        </>
      )}
      <div className="research-actions">
        <input
          aria-label="筛选升级历史"
          placeholder="节点、构建或状态"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <a download="update-history.json" href={download(visible)}>
          导出升级历史 ({visible.length})
        </a>
      </div>
      {visible.slice(0, 50).map((r, i) => (
        <details key={i}>
          <summary>
            {r.at} · {r.device} · {r.state} · {r.target}
          </summary>
          {fields.map((k) => (
            <p key={k}>
              {k} · {r[k]}
            </p>
          ))}
        </details>
      ))}
      <small>
        仅浏览器本地处理。保留最多 100 份设备快照、30 份索引和 2000
        条历史，显示筛选结果前 50 条。计划不执行远程操作。
      </small>
    </section>
  );
}
