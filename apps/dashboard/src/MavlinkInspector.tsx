import { useEffect, useState } from "react";

type Message = {
  type: string;
  system_id: number;
  component_id: number;
  sequence: number;
  protocol_version: number;
  integrity: string;
  length: number;
  received_at: string;
  normalized: {
    source_time_basis: string;
    boot_ms: number | null;
    source_time_usec: number | null;
    values: Record<string, unknown>;
  };
};
type LiveMessage = Message & {
  count: number;
  rate_hz: number;
  age_s: number;
  stale: boolean;
};
type Live = {
  source: string;
  enabled: boolean;
  online: boolean;
  broker_connected: boolean;
  session_id: string | null;
  rate_window_s: number;
  status: {
    state: string;
    px4_version: string;
    firmware_version?: string;
    counts: Record<string, number>;
  } | null;
  messages: LiveMessage[];
  outcomes: Record<string, number>;
};
type Archived = Message & {
  id: number;
  session_id: string;
  source: string;
  duplicate: boolean;
  raw_hex: string;
};
type Page = { mode: "REPLAY"; frames: Archived[]; next_before: number | null };

async function read<T>(endpoint: string, signal: AbortSignal): Promise<T> {
  const response = await fetch("/api/v1/mavlink/" + endpoint, { signal });
  if (!response.ok) throw new Error(String(response.status));
  return response.json() as Promise<T>;
}

function TelemetryValues({ observation }: { observation: Message }) {
  const { normalized } = observation;
  return (
    <>
      <p>
        接收时间 {observation.received_at} · 飞控时钟{" "}
        {normalized.source_time_basis}{" "}
        {normalized.boot_ms ?? normalized.source_time_usec ?? ""}
      </p>
      <pre>{JSON.stringify(normalized.values, null, 2)}</pre>
    </>
  );
}

export function MavlinkInspector() {
  const [source, setSource] = useState("px4-sih");
  return (
    <>
      <label>仿真飞控 <select value={source} onChange={(event) => setSource(event.target.value)}>
        <option value="px4-sih">PX4 SIH</option>
        <option value="arducopter">ArduCopter</option>
      </select></label>
      <Inspector key={source} source={source} />
    </>
  );
}

function Inspector({ source }: { source: string }) {
  const [mode, setMode] = useState<"SITL" | "REPLAY">("SITL");
  const [live, setLive] = useState<Live | null>(null);
  const [selected, select] = useState("GLOBAL_POSITION_INT");
  const [before, setBefore] = useState<number | null>(null);
  const [history, setHistory] = useState<Page | null>(null);
  const [index, setIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [error, setError] = useState(false);

  useEffect(() => {
    const abort = new AbortController();
    let timer: number;
    async function poll() {
      try {
        setLive(await read<Live>("live?source=" + source, abort.signal));
        setError(false);
      } catch {
        if (!abort.signal.aborted) setError(true);
      }
      if (!abort.signal.aborted) timer = window.setTimeout(poll, 1000);
    }
    if (mode === "SITL") void poll();
    return () => {
      abort.abort();
      window.clearTimeout(timer);
    };
  }, [mode, source]);

  useEffect(() => {
    if (mode !== "REPLAY") return;
    const abort = new AbortController();
    read<Page>(
      "history?limit=50&source=" + source + (before ? "&before=" + before : ""),
      abort.signal,
    )
      .then((data) => {
        setHistory({ ...data, frames: data.frames.reverse() });
        setIndex(0);
        setError(false);
      })
      .catch(() => {
        if (!abort.signal.aborted) setError(true);
      });
    return () => abort.abort();
  }, [mode, before, source]);

  const entries = history?.frames ?? [];
  const frame = entries[index];
  const next = entries[index + 1];
  useEffect(() => {
    if (mode !== "REPLAY" || !playing || !frame || !next) return;
    const delay = Math.max(
      10,
      Date.parse(next.received_at) - Date.parse(frame.received_at),
    );
    const timer = window.setTimeout(() => {
      setIndex(index + 1);
      if (index + 2 >= entries.length) setPlaying(false);
    }, delay);
    return () => window.clearTimeout(timer);
  }, [mode, playing, index, frame, next, entries.length]);

  const observation = live?.messages.find((item) => item.type === selected);
  return (
    <section className="panel research" aria-label="MAVLink Inspector">
      <div className="section-title">
        <h2>MAVLink Inspector</h2>
        <span>{mode}</span>
      </div>
      <div className="research-actions">
        <button
          aria-pressed={mode === "SITL"}
          onClick={() => {
            setPlaying(false);
            setMode("SITL");
          }}
        >
          实时遥测
        </button>
        <button
          aria-pressed={mode === "REPLAY"}
          onClick={() => setMode("REPLAY")}
        >
          历史回放
        </button>
      </div>
      {error && (
        <p role="alert">暂时无法读取 MAVLink 数据。已显示的值可能过期。</p>
      )}
      {mode === "SITL" && live && (
        <>
          <p>
            {live.source} · {live.status?.firmware_version ?? live.status?.px4_version ?? "—"} ·{" "}
            {live.enabled
              ? live.online
                ? live.status?.state
                : "采集未连接或陈旧"
              : "SITL 未启用"}{" "}
            · MQTT {live.broker_connected ? "已连接" : "未连接"}
          </p>
          {live.session_id && <small>会话 {live.session_id}</small>}
          <p>
            入口解析错误 {live.status?.counts.parse_errors ?? "—"} ·
            中心解析错误 {live.outcomes.parse_error ?? 0} · 重复{" "}
            {live.outcomes.duplicate ?? 0} · 迟到{" "}
            {live.outcomes.out_of_order ?? 0} · 队列丢弃{" "}
            {live.outcomes.queue_full ?? 0}
          </p>
          {live.messages.length > 0 && (
            <div className="mavlink-scroll">
              <table>
                <thead>
                  <tr>
                    <th>消息类型</th>
                    <th>数量</th>
                    <th>Hz（{live.rate_window_s} s）</th>
                    <th>字节</th>
                    <th>System / Component</th>
                    <th>接收龄</th>
                  </tr>
                </thead>
                <tbody>
                  {live.messages.map((item) => (
                    <tr key={item.type}>
                      <td>
                        <button
                          aria-pressed={selected === item.type}
                          onClick={() => select(item.type)}
                        >
                          {item.type}
                        </button>
                      </td>
                      <td>{item.count}</td>
                      <td>{item.rate_hz.toFixed(1)}</td>
                      <td>{item.length}</td>
                      <td>
                        {item.system_id} / {item.component_id}
                      </td>
                      <td>
                        {item.age_s.toFixed(1)} s
                        {(item.stale || error) && " · 陈旧"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {observation && <TelemetryValues observation={observation} />}
          {!live.messages.length && live.enabled && <p>等待 PX4 遥测帧。</p>}
        </>
      )}
      {mode === "REPLAY" && history && (
        <>
          <div className="research-actions">
            <button
              disabled={!index}
              onClick={() => {
                setPlaying(false);
                setIndex(index - 1);
              }}
            >
              上一帧
            </button>
            <button disabled={!next} onClick={() => setPlaying(!playing)}>
              {playing ? "暂停" : "按接收时间播放"}
            </button>
            <button
              disabled={!next}
              onClick={() => {
                setPlaying(false);
                setIndex(index + 1);
              }}
            >
              下一帧
            </button>
            <button
              disabled={!history.next_before}
              onClick={() => {
                setPlaying(false);
                setBefore(history.next_before);
              }}
            >
              更早记录
            </button>
            <button
              disabled={!before}
              onClick={() => {
                setPlaying(false);
                setBefore(null);
              }}
            >
              最新记录
            </button>
          </div>
          {frame ? (
            <>
              <p>
                {index + 1} / {entries.length} · {frame.type} · {frame.source} ·
                MAVLink {frame.protocol_version} · SI {frame.system_id} / CI{" "}
                {frame.component_id} · SEQ {frame.sequence}
              </p>
              <p>
                {frame.session_id} · {frame.integrity}
                {frame.duplicate ? " · 重复" : ""}
              </p>
              <details open>
                <summary>原始报文（{frame.length} 字节）</summary>
                <pre className="mavlink-bytes">
                  {frame.raw_hex.match(/.{2}/g)?.join(" ")}
                </pre>
              </details>
              <TelemetryValues observation={frame} />
            </>
          ) : (
            <p>暂无已记录的 MAVLink 报文。</p>
          )}
        </>
      )}
    </section>
  );
}
