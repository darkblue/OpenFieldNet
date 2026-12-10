import { useState } from "react";
import type { Snapshot } from "./feed";

const actions = {
  start: "启动 / 恢复巡视",
  pause: "暂停巡视",
  end: "结束巡视",
  survey: "常速巡视",
  inspection: "慢速观察",
  link_outage: "链路中断 8 秒",
  position_jump: "位置跳变",
  time_discontinuity: "时钟突变",
  missing_position: "位置缺测",
  gnss_degraded: "GNSS 质量下降",
  sensor_inconsistent: "传感器观测矛盾",
  clear_fault: "解除告警并保持暂停",
} as const;
const reasonLabels: Record<string, string> = {
  center_lost: "中心心跳中断",
  restarted: "模拟器重启",
  expired_or_invalid_deadline: "请求已过期或期限无效",
  insufficient_grant: "无操作授权",
  invalid_transition: "当前状态不支持此操作",
  session_changed: "连接会话已变化",
  fault_latched: "请先处置告警",
  clear_existing_fault: "已有未解除告警",
  no_active_fault: "当前无告警",
  publish_unavailable: "未获得传输确认",
  simulator_unavailable: "设备状态陈旧",
  link_outage: "通信路径中断",
  position_jump: "合成位置跳变，位置不可信",
  time_discontinuity: "时钟不连续，采集龄未知",
  missing_position: "缺少位置观测，位置质量未知",
  gnss_degraded: "合成 GNSS 质量下降",
  sensor_inconsistent: "合成传感器观测矛盾",
  confirmed: "模拟器已确认",
  dispatch_reserved: "已登记发送",
};
const phases = { running: "巡视中", paused: "已暂停", ended: "已结束" };
const outcomes: Record<string, string> = {
  pending: "等待确认",
  applied: "已确认",
  rejected: "已拒绝",
  denied: "权限拒绝",
  unconfirmed: "未确认",
};

export function SimulationConsole({
  device,
  snapshot,
  now,
  live,
}: {
  device: string;
  snapshot: Snapshot;
  now: number;
  live: boolean;
}) {
  const [action, setAction] = useState<keyof typeof actions>("pause");
  const [busy, setBusy] = useState(false),
    [feedback, setFeedback] = useState("");
  const state = snapshot.simulation?.devices[device];
  const authorized = snapshot.operator?.devices.includes(device);
  const active =
    !!state &&
    live &&
    snapshot.broker_connected &&
    now - Date.parse(state.at) < 5000;
  const records = (snapshot.simulation?.audit ?? []).filter(
    (r) => r.device_id === device,
  );
  async function submit() {
    if (!state || !active || busy || !authorized) return;
    setBusy(true);
    try {
      const r = await fetch("/api/v1/simulation/requests", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          device_id: device,
          action,
          epoch: state.epoch,
          request_id: crypto.randomUUID(),
          expires_at: new Date(now + 9000).toISOString(),
        }),
      });
      if (r.ok) {
        const data = await r.json();
        setFeedback(
          "请求 " + data.request_id.slice(0, 8) + " 的结果见操作记录。",
        );
      } else setFeedback(r.status === 403 ? "无操作授权" : "请求未获接受");
    } catch {
      setFeedback("连接中断，请核对操作记录。");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="panel sim-console" aria-label="模拟巡视操作">
      <div className="section-title">
        <h2>模拟巡视</h2>
        <span>{authorized ? snapshot.operator?.actor : "只读"}</span>
      </div>
      <div className="sim-body">
        <p data-testid="patrol-status">
          {state
            ? phases[state.phase] +
              " · " +
              (state.mode === "inspection" ? "慢速观察" : "常速巡视")
            : "等待模拟器"}
          {!active && " · 状态陈旧或未知"}
        </p>
        {state?.fault && (
          <p className="sim-alert" role="status">
            {reasonLabels[state.fault]} · 安全暂停
          </p>
        )}
        {authorized && (
          <div className="sim-controls">
            <label>
              模拟操作
              <select
                aria-label="模拟操作"
                value={action}
                onChange={(e) =>
                  setAction(e.target.value as keyof typeof actions)
                }
              >
                {Object.entries(actions).map(([k, v]) => (
                  <option value={k} key={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <button disabled={!active || busy} onClick={submit}>
              执行模拟操作
            </button>
          </div>
        )}
        {feedback && <small aria-live="polite">{feedback}</small>}
        <details open>
          <summary>最近操作记录</summary>
          {records.length === 0 ? (
            <small>暂无记录</small>
          ) : (
            <ol className="sim-audit">
              {records.slice(0, 8).map((r) => {
                const outcome =
                  r.outcome === "pending" &&
                  now > Date.parse(r.expires_at) &&
                  !records.some(
                    (other) =>
                      other.request_id === r.request_id && other.id > r.id,
                  )
                    ? "unconfirmed"
                    : r.outcome;
                return (
                  <li key={r.id}>
                    <b>
                      {actions[r.action as keyof typeof actions] ??
                        "自动安全暂停"}{" "}
                      · {outcomes[outcome]}
                    </b>
                    <small>
                      {r.actor} · {r.at.slice(11, 19)} UTC ·{" "}
                      {r.request_id.slice(0, 8)}
                    </small>
                    <small>{reasonLabels[r.reason] ?? r.reason}</small>
                  </li>
                );
              })}
            </ol>
          )}
        </details>
      </div>
    </section>
  );
}
