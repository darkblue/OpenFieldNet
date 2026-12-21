import { TrafficObservation } from "./TrafficObservation";
import { DataCenter } from "./DataCenter";
import { LocalObservationReview, TelemetryObservation } from "./TelemetryObservation";
import { CrsfObservation } from "./CrsfObservation";
import { GnssObservation } from "./GnssObservation";
import {GroundMonitor} from "./GroundMonitor";
import { FormEvent, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  LabPanel,
  NetworkPanel,
  ReplayPanel,
  TerrainPanel,
  VideoPanel,
} from "./ResearchPanels";
import { SimulationConsole } from "./SimulationConsole";
import { ControllerInspector } from "./ControllerInspector";
import { CommunicationLabs, communicationPages } from "./CommunicationLabs";
import { FlightReview } from "./FlightReview";
import { LiveVideo } from "./LiveVideo";
import { NetworkTopology, ProtocolLab } from "./ProtocolLab";
import DynamicTopology from "./DynamicTopology";
import { GcsCompatibility, LogReview, SceneRegistration, StationObservations } from "./OfflineReview";
import { MavlinkInspector } from "./MavlinkInspector";
import { FieldMap } from "./FieldMap";
import { age, Device, freshness, names, useFeed } from "./feed";
import "./style.css";

function Access({ ready }: { ready: () => void }) {
  const [token, setToken] = useState(""),
    [error, setError] = useState("");
  async function submit(e: FormEvent) {
    e.preventDefault();
    try {
      const r = await fetch("/api/v1/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token }),
      });
      if (r.ok) {
        setToken("");
        ready();
      } else
        setError(r.status === 401 ? "令牌无效，请重试。" : "服务暂不可用。");
    } catch {
      setError("无法连接中心服务。");
    }
  }
  return (
    <form className="access" onSubmit={submit}>
      <strong>连接观测会话</strong>
      <small>
        查看地图使用 <code>make viewer</code>，执行模拟操作使用{" "}
        <code>make operator</code> 获取令牌。
      </small>
      <label>
        访问令牌
        <input
          type="password"
          value={token}
          required
          onChange={(e) => setToken(e.target.value)}
          autoComplete="off"
        />
      </label>
      <button>进入监测台</button>
      {error && <small role="alert">{error}</small>}
    </form>
  );
}
function Telemetry({
  d,
  now,
  limit,
}: {
  d: Device;
  now: number;
  limit: number;
}) {
  const a = age(d, now),
    p = d.position;
  const values = [
    ["数据新鲜度", freshness(d, now, limit)],
    ["采集龄", a === null ? "未知" : a.toFixed(1) + " s"],
    ["中心接收龄", Math.max(0, (now - Date.parse(d.received_at)) / 1000).toFixed(1) + " s"],
    ...(d.queue_counters ? [["中心队列 · 本次运行", `替代 ${d.queue_counters.snapshot_replaced ?? 0} · 满载拒绝 ${d.queue_counters.queue_full ?? 0} · 过期 ${d.queue_counters.expired_snapshot ?? 0}`]] : []),
    ...(d.sequence_gap ? [["可见序列缺口", `${d.sequence_gap.start}–${d.sequence_gap.end} · 原因未知`]] : []),
    ["纬度", p?.latitude_deg.toFixed(5) ?? "未知"],
    ["经度", p?.longitude_deg.toFixed(5) ?? "未知"],
    ["位置质量", p && d.position_valid ? "± " + p.accuracy_m + " m" : "未知"],
    ["网络路径", d.link_path],
    ...(d.kind === "aircraft"
      ? [
          ["相对地高", p ? p.height_agl_m.toFixed(1) + " m" : "未知"],
          ["电量", d.battery_pct?.toFixed(1) + " %"],
        ]
      : [
          ["观测来源", "模拟站点自身"],
          ["坐标系", "EPSG:4326"],
        ]),
  ];
  return (
    <section className="panel detail">
      <div className="section-title">
        <h2>{d.device_id}</h2>
        <span>{names[d.kind]}</span>
      </div>
      <dl>
        {values.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
      <div className="stamp">
        UTC {d.captured_at.replace("T", " ").slice(0, 19)} · SEQ {d.sequence}
      </div>
    </section>
  );
}
function App() {
  const [page, setPage] = useState("Operations");
  const [replaySource, setReplaySource] = useState<string>();
  const { snapshot, state, now, reload } = useFeed(),
    [selected, select] = useState("sim-01"),
    [switching, setSwitching] = useState(false);
  const devices = snapshot?.devices ?? [],
    current = devices.find((d) => d.device_id === selected) ?? devices[0];
  const limit = snapshot?.stale_after_s ?? 5;
  const fresh = devices.filter((d) => {
    const a = age(d, now);
    return a !== null && a <= limit;
  }).length;
  return (
    <>
      <header>
        <div className="brand">
          <b className="logo">∿</b>OpenFieldNet
        </div>
        <span className="header-tag">仿真工作区</span>
        {snapshot && (
          <button
            className="switch-role"
            onClick={() => setSwitching(!switching)}
          >
            {switching ? "取消切换" : "切换身份"}
          </button>
        )}
        <span className="topstatus">
          {state === "live"
            ? "● 实时连接"
            : state === "offline"
              ? "○ 已断开"
              : "○ 等待连接"}
        </span>
      </header>
      <main>
        <div className="page-title">
          <div>
            <h1>巡视监测台</h1>
          </div>
          <div className="utc">
            UTC <b>{new Date(now).toISOString().slice(11, 19)}</b>
          </div>
        </div>
        {snapshot && state !== "login" && (
          <nav className="research-tabs" aria-label="工作区页面">
            {[
              "Operations",
              "Ground Test Monitor",
              "Network",
              "Dynamic Topology",
              "Protocol Lab",
              ...communicationPages,
              "Simulation Lab",
              "Terrain",
              "Event Replay",
              "MAVLink Inspector",
              "Live Video",
              "GCS Compatibility",
              "Station Observation",
              "Log Review",
              "Flight Review",
              "Telemetry Observation",
              "Traffic Observation",
              "Risk Advisory Lab",
              "Data Center",
              "GNSS Observation",
              "CRSF Observation",
              "Controller Inspector",
              "Scene Registration",
            ].map((name) => (
              <button
                key={name}
                aria-current={name === page ? "page" : undefined}
                onClick={() => {
                  if (name === "Flight Review") setReplaySource(undefined);
                  setPage(name);
                }}
              >
                {name}
              </button>
            ))}
          </nav>
        )}
        {snapshot && page === "Dynamic Topology" && <DynamicTopology />}
        {snapshot && page === "Network" && (
          <>
            <NetworkTopology snapshot={snapshot} now={now} />
            <NetworkPanel snapshot={snapshot} now={now} />
          </>
        )}
        {snapshot && page === "Simulation Lab" && (
          <>
            <button onClick={() => setPage("Dynamic Topology")}>查看 SITL 动态站点</button>
            <LabPanel operator={!!snapshot.operator} />
          </>
        )}
        {snapshot && page === "Protocol Lab" && <ProtocolLab />}
        {snapshot && communicationPages.some((name) => name === page) && (
          <CommunicationLabs key={page} page={page} operator={!!snapshot.operator} openReplay={(key) => {
            setReplaySource(key);
            setPage("Flight Review");
          }} />
        )}
        {snapshot && page === "Terrain" && <TerrainPanel />}
        {snapshot && page === "Event Replay" && <ReplayPanel />}
        {snapshot && page === "MAVLink Inspector" && <MavlinkInspector />}
        {snapshot && page === "Live Video" && (
          <LiveVideo
            telemetry={devices.find((device) => device.device_id === "sim-01")}
          />
        )}
        {snapshot && page === "GCS Compatibility" && <GcsCompatibility />}
        {snapshot && page === "Station Observation" && <StationObservations />}
        {snapshot && page === "Ground Test Monitor" && <GroundMonitor operator={!!snapshot.operator} openReplay={(key) => {
          setReplaySource(key);
          setPage("Flight Review");
        }} />}
        {snapshot && page === "Log Review" && <LogReview operator={!!snapshot.operator} />}
        {!snapshot && <button onClick={() => setPage(page === "Telemetry Observation" ? "Operations" : "Telemetry Observation")}>
          {page === "Traffic Observation" && snapshot && <TrafficObservation />}
        {page === "Risk Advisory Lab" && snapshot && <TrafficObservation lab />}
        {page === "Telemetry Observation" ? "返回登录" : "打开离线观测"}
        </button>}
        {page === "Traffic Observation" && snapshot && <TrafficObservation />}
        {page === "Risk Advisory Lab" && snapshot && <TrafficObservation lab />}
        {page === "Telemetry Observation" && <TelemetryObservation connected={!!snapshot} />}
        {page === "Data Center" && <DataCenter connected={!!snapshot} />}
        {page === "GNSS Observation" && <GnssObservation />}
        {page === "CRSF Observation" && <CrsfObservation />}
        {snapshot && page === "Flight Review" && <details><summary>载入多协议观测</summary><LocalObservationReview /></details>}
        {snapshot && page === "Flight Review" && (
          <FlightReview initialSource={replaySource} key={replaySource ?? "default"}
            operator={!!snapshot.operator} deviceIds={devices.map(item => item.device_id)} />
        )}
        {snapshot && page === "Controller Inspector" && <ControllerInspector operator={snapshot.operator} />}
        {snapshot && page === "Scene Registration" && <SceneRegistration />}
        <div
          className="layout"
          hidden={page !== "Operations" && !!snapshot && state !== "login"}
        >
          <section className="panel map-panel">
            <div className="section-title">
              <div>
                <h2>实时态势图</h2>
              </div>
              <span className="chip">合成地形底图</span>
            </div>
            <FieldMap
              devices={devices}
              selected={selected}
              onSelect={select}
              now={now}
              limit={limit}
            />
            {(state === "login" || switching) && (
              <Access
                ready={() => {
                  setSwitching(false);
                  reload();
                }}
              />
            )}
            <div className="mapfoot">
              <span>WGS 84 · 虚构区域</span>
              {snapshot?.telemetry_queue && (
                <span>
                  中心队列 {snapshot.telemetry_queue.depth} 条
                  {snapshot.telemetry_queue.oldest_receive_age_s != null &&
                    ` · 最早到达 ${snapshot.telemetry_queue.oldest_receive_age_s.toFixed(1)} s 前`}
                </span>
              )}
              <span>
                MQTT{" "}
                {snapshot
                  ? snapshot.broker_connected
                    ? "已连接"
                    : "已断开"
                  : "待确认"}
              </span>
            </div>
          </section>
          <aside>
            <section className="panel">
              <div className="section-title">
                <div>
                  <h2>设备与站点</h2>
                </div>
                <span>
                  {fresh} / {devices.length} 新鲜
                </span>
              </div>
              {devices.length === 0 ? (
                <p className="empty">
                  {state === "login" ? "登录后查看设备状态" : "等待中心遥测…"}
                </p>
              ) : (
                devices.map((d) => {
                  const a = age(d, now);
                  return (
                    <button
                      key={d.device_id}
                      className={
                        "device " +
                        (current?.device_id === d.device_id ? "active" : "")
                      }
                      onClick={() => select(d.device_id)}
                    >
                      <i className={"glyph " + d.kind}>
                        {d.kind === "aircraft"
                          ? "✥"
                          : d.kind === "fixed_station"
                            ? "▣"
                            : "◇"}
                      </i>
                      <span>
                        <b>{d.device_id}</b>
                        <small>{names[d.kind]}</small>
                      </span>
                      <em className={a !== null && a <= limit ? "fresh" : ""}>
                        {freshness(d, now, limit)}
                      </em>
                    </button>
                  );
                })
              )}
            </section>
            {current?.kind === "aircraft" && snapshot && (
              <SimulationConsole
                key={current.device_id}
                device={current.device_id}
                snapshot={snapshot}
                now={now}
                live={state === "live"}
              />
            )}
            {current && <Telemetry d={current} now={now} limit={limit} />}
            {current?.integrity && (
              <section className="panel research" aria-label="导航完整性">
                <h2>导航完整性 · {current.integrity.state}</h2>
                <ul>
                  {current.integrity.findings.map(({ category, code }) => (
                    <li key={code}>
                      {category} · {code}
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </aside>
        </div>
        {page === "Operations" && current?.kind === "aircraft" && (
          <VideoPanel
            key={current.device_id}
            device={current}
            now={now}
            operator={!!snapshot?.operator?.devices.includes(current.device_id)}
          />
        )}
        <footer>
          OpenFieldNet <span>虚拟巡视 · 合成数据</span>
        </footer>
      </main>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
