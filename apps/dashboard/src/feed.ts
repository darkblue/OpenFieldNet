import { useEffect, useState } from "react";
export type Kind = "aircraft" | "fixed_station" | "mobile_station";
export type Device = {
  device_id: string;
  kind: Kind;
  generation: number;
  sequence: number;
  sequence_gap?: {start: number; end: number; reason: "UNKNOWN"};
  queue_counters?: { queued?: number; snapshot_replaced?: number; queue_full?: number; expired_snapshot?: number } | null;
  captured_at: string;
  received_at: string;
  clock_quality: string;
  node_id?: string;
  sent_at?: string;
  integrity?: {
    state: string;
    findings: { category: string; code: string; state: string }[];
  };
  position_valid: boolean;
  link_path: string;
  battery_pct?: number;
  speed_mps?: number;
  heading_deg?: number;
  pitch_deg?: number;
  roll_deg?: number;
  position: null | {
    longitude_deg: number;
    latitude_deg: number;
    height_agl_m: number;
    accuracy_m: number;
  };
};
export type Snapshot = {
  operator?: null | { actor: string; devices: string[] };
  simulation?: {
    devices: Record<
      string,
      {
        phase: "paused" | "running" | "ended";
        mode: string;
        epoch: string;
        fault: string | null;
        at: string;
      }
    >;
    audit: Array<{
      id: number;
      device_id: string;
      request_id: string;
      actor: string;
      action: string;
      reason: string;
      at: string;
      expires_at: string;
      outcome: string;
    }>;
  };
  devices: Device[];
  broker_connected: boolean;
  server_time: string;
  stale_after_s: number;
  telemetry_queue?: { depth: number; oldest_receive_age_s: number | null };
};
export const names: Record<Kind, string> = {
  aircraft: "虚拟无人机",
  fixed_station: "固定地面站",
  mobile_station: "移动地面站",
};
export function age(d: Device, now: number) {
  const seconds = (now - Date.parse(d.captured_at)) / 1000;
  return d.clock_quality === "unknown" || seconds < -1
    ? null
    : Math.max(0, seconds);
}
export function freshness(device: Device, now: number, limit: number) {
  const receiveAge = (now - Date.parse(device.received_at)) / 1000;
  const sampleAge = age(device, now);
  if (receiveAge > 2 * limit) return "离线 · 陈旧";
  if (sampleAge === null) return "未知";
  if (sampleAge > limit) return "陈旧";
  if (
    device.sent_at &&
    Date.parse(device.received_at) - Date.parse(device.sent_at) > 1000
  )
    return "延迟";
  return "新鲜";
}
export function useFeed() {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [state, setState] = useState<
    "connecting" | "live" | "offline" | "login"
  >("connecting");
  const [revision, setRevision] = useState(0);
  const [clock, setClock] = useState({
    server: Date.now(),
    local: performance.now(),
  });
  const [tick, setTick] = useState(performance.now());
  useEffect(() => {
    const id = setInterval(() => setTick(performance.now()), 500);
    return () => clearInterval(id);
  }, []);
  useEffect(() => {
    let closed = false,
      socket: WebSocket | undefined,
      retry: ReturnType<typeof setTimeout>;
    const abort = new AbortController();
    const apply = (data: Snapshot) => {
      setSnapshot(data);
      setClock({
        server: Date.parse(data.server_time),
        local: performance.now(),
      });
    };
    const reconnect = () => {
      if (!closed) {
        setState("offline");
        retry = setTimeout(connect, 1800);
      }
    };
    async function connect() {
      try {
        const response = await fetch("/api/v1/state", {
          cache: "no-store",
          signal: abort.signal,
        });
        if (closed) return;
        if (response.status === 401) {
          setState("login");
          setSnapshot(null);
          return;
        }
        if (!response.ok) throw Error();
        const initial = await response.json();
        if (closed) return;
        apply(initial);
        socket = new WebSocket(
          (location.protocol === "https:" ? "wss://" : "ws://") +
            location.host +
            "/api/v1/live",
        );
        socket.onmessage = (e) => {
          if (!closed) {
            apply(JSON.parse(e.data));
            setState("live");
          }
        };
        socket.onclose = reconnect;
      } catch {
        reconnect();
      }
    }
    void connect();
    return () => {
      closed = true;
      abort.abort();
      clearTimeout(retry);
      socket?.close();
    };
  }, [revision]);
  return {
    snapshot,
    state,
    now: clock.server + Math.max(0, tick - clock.local),
    reload: () => setRevision((x) => x + 1),
  };
}
