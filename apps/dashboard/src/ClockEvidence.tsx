export type ClockSample = {
  device_id: string;
  boot_session: string;
  time_source: string;
  method: string;
  state: string;
  offset_s?: number | null;
  uncertainty_s?: number | null;
  measured_at: string;
  resolution_s?: number;
  root_delay_s?: number;
  root_dispersion_s?: number;
  frequency_ppm?: number;
};
export type Reference = {
  status: string;
  utc?: string | null;
  uncertainty_s?: number | null;
  method?: string;
};
export function TimeReference({ value }: { value?: Reference }) {
  return (
    <p className="time-reference">
      {value?.utc ?? "UTC 未同步"} · {value?.status ?? "无有效锚点"} ·{" "}
      {value?.uncertainty_s != null
        ? "± " + value.uncertainty_s + " s"
        : "误差未知"}{" "}
      {value?.method}
    </p>
  );
}
const labels: Record<string, string> = {
  REPORTED_SYNC: "设备自报同步",
  SYNCING: "同步中",
  UNAVAILABLE: "授时服务不可用",
  UNKNOWN: "同步状态未知",
};
export function ClockHistory({
  name,
  basis,
  clocks,
}: {
  name: string;
  basis: string;
  clocks: ClockSample[];
}) {
  const last = clocks.at(-1);
  return (
    <div className="clock-node">
      <b>{name}</b> · {basis} · {clocks.length} 次时钟诊断
      {last ? (
        <>
          <p>
            {last.time_source} / {last.method} · {labels[last.state]} · 偏差{" "}
            {last.offset_s != null ? last.offset_s + " s" : "未知"} ·{" "}
            {last.uncertainty_s != null
              ? "± " + last.uncertainty_s + " s"
              : "误差未知"}
          </p>
          <details>
            <summary>历史时钟变化 · {last.measured_at}</summary>
            <pre>
              {clocks
                .map((c) =>
                  [
                    c.measured_at,
                    c.time_source,
                    labels[c.state],
                    c.offset_s ?? "未知",
                  ].join(" · "),
                )
                .join("\n")}
            </pre>
            <pre>{JSON.stringify(last, null, 2)}</pre>
          </details>
        </>
      ) : (
        <p>无节点授时诊断 · 精度未知</p>
      )}
    </div>
  );
}
