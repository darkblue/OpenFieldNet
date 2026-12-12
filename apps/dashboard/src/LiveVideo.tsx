import { useEffect, useRef, useState } from "react";
import type { Device } from "./feed";

type Source = {
  device_id: string;
  camera_id: string;
  stream_id: string;
  session_id: string | null;
  source_type: string;
  codec: string;
  stream_status: "disabled" | "unavailable" | "ready";
};

type FrameClock = {
  presented: number;
  received?: number;
  captured?: number;
};

type Receiver = {
  frame?: FrameClock;
  bytes?: number;
  statsTime?: number;
  frames?: number;
  dropped?: number;
  kbps?: number;
  fps?: number;
  lost?: number;
  width?: number;
  height?: number;
};

function gather(peer: RTCPeerConnection, signal: AbortSignal) {
  if (peer.iceGatheringState === "complete") return Promise.resolve();
  return new Promise<void>((resolve, reject) => {
    const cleanup = () => {
      clearTimeout(timer);
      peer.removeEventListener("icegatheringstatechange", changed);
      signal.removeEventListener("abort", cancel);
    };
    const changed = () => {
      if (peer.iceGatheringState === "complete") {
        cleanup();
        resolve();
      }
    };
    const cancel = () => {
      cleanup();
      reject(new Error("ICE gathering interrupted"));
    };
    const timer = window.setTimeout(cancel, 4000);
    peer.addEventListener("icegatheringstatechange", changed);
    signal.addEventListener("abort", cancel, { once: true });
    if (signal.aborted) cancel();
    else changed();
  });
}

function utc(at?: number) {
  return at === undefined
    ? "未知"
    : new Date(performance.timeOrigin + at).toISOString();
}

export function LiveVideo({
  telemetry,
  overlay,
}: {
  telemetry?: Device;
  overlay?: string[];
}) {
  const [visible, show] = useState(true);
  const video = useRef<HTMLVideoElement>(null);
  const lastFrame = useRef<FrameClock | undefined>(undefined);
  const [source, setSource] = useState<Source>();
  const [stream, setStream] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [state, setState] = useState<"connecting" | "playing" | "interrupted">(
    "connecting",
  );
  const [stats, setStats] = useState<Receiver>({});
  const [at, setAt] = useState(performance.now());

  useEffect(() => {
    const abort = new AbortController();
    let timer = 0;
    async function poll() {
      try {
        const response = await fetch("/api/v1/media/source", {
          signal: AbortSignal.any([abort.signal, AbortSignal.timeout(5500)]),
        });
        if (!response.ok) throw Error();
        setSource(await response.json());
      } catch {
        if (!abort.signal.aborted) setSource(undefined);
      } finally {
        if (!abort.signal.aborted) timer = window.setTimeout(poll, 2000);
      }
    }
    void poll();
    return () => {
      abort.abort();
      clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    const element = video.current;
    if (!stream || !element) return;
    const peer = new RTCPeerConnection();
    const abort = new AbortController();
    let location: string | null = null;
    let frameCallback = 0;
    let previous: { bytes: number; timestamp: number } | undefined;
    const closeRemote = () => {
      if (location?.startsWith("/api/v1/media/whep/")) {
        void fetch(location, { method: "DELETE", keepalive: true }).catch(
          () => {},
        );
        location = null;
      }
    };

    setState("connecting");
    setStats({});
    lastFrame.current = undefined;
    peer.addTransceiver("video", { direction: "recvonly" });
    peer.ontrack = (event) => {
      element.srcObject = event.streams[0] ?? new MediaStream([event.track]);
    };
    peer.onconnectionstatechange = () => {
      if (
        peer.connectionState === "failed" ||
        peer.connectionState === "disconnected"
      )
        setState("interrupted");
    };
    const frame: VideoFrameRequestCallback = (_at, metadata) => {
      lastFrame.current = {
        presented: metadata.presentationTime,
        received: metadata.receiveTime,
        captured: metadata.captureTime,
      };
      setState("playing");
      frameCallback = element.requestVideoFrameCallback(frame);
    };
    frameCallback = element.requestVideoFrameCallback(frame);

    async function connect() {
      try {
        await peer.setLocalDescription(await peer.createOffer());
        await gather(peer, abort.signal);
        const response = await fetch("/api/v1/media/whep", {
          method: "POST",
          headers: { "Content-Type": "application/sdp" },
          body: peer.localDescription?.sdp,
          signal: AbortSignal.any([abort.signal, AbortSignal.timeout(5500)]),
        });
        if (!response.ok) throw Error();
        location = response.headers.get("Location");
        if (abort.signal.aborted) {
          closeRemote();
          return;
        }
        await peer.setRemoteDescription({
          type: "answer",
          sdp: await response.text(),
        });
      } catch {
        if (!abort.signal.aborted) setState("interrupted");
      }
    }
    void connect();

    const poll = window.setInterval(() => {
      setAt(performance.now());
      void peer
        .getStats()
        .then((reports) => {
          if (abort.signal.aborted) return;
          reports.forEach((report) => {
            if (report.type !== "inbound-rtp" || report.kind !== "video")
              return;
            const kbps =
              previous && report.timestamp > previous.timestamp
                ? ((report.bytesReceived - previous.bytes) * 8) /
                  (report.timestamp - previous.timestamp)
                : undefined;
            previous = {
              bytes: report.bytesReceived,
              timestamp: report.timestamp,
            };
            setStats({
              kbps,
              frame: lastFrame.current,
              fps: report.framesPerSecond,
              width: report.frameWidth,
              height: report.frameHeight,
              lost: report.packetsLost,
              bytes: report.bytesReceived,
              statsTime: report.timestamp,
              frames: report.framesDecoded,
              dropped: report.framesDropped,
            });
          });
        })
        .catch(() => {});
    }, 1000);
    const deadline = window.setTimeout(() => {
      if (!lastFrame.current) setState("interrupted");
    }, 12000);
    return () => {
      abort.abort();
      clearInterval(poll);
      clearTimeout(deadline);
      element.cancelVideoFrameCallback(frameCallback);
      element.srcObject = null;
      peer.close();
      closeRemote();
    };
  }, [stream, attempt]);

  const idle = stats.frame
    ? Math.max(0, at - stats.frame.presented) / 1000
    : undefined;
  const status =
    stream &&
    (state === "interrupted" ||
      (idle !== undefined && idle > 3) ||
      source?.stream_status !== "ready")
      ? "流已中断"
      : stream && state === "playing"
        ? "正在播放"
        : stream
          ? "正在连接"
          : "等待播放";

  const desktop = source?.source_type === "desktop_uvc";
  const fresh = status === "正在播放" && idle !== undefined && idle <= 3;
  return (
    <section className="panel research" aria-label="实时视频">
      <div className="section-title">
        <h2>实时视频</h2>
        <span>
          WebRTC ·{" "}
          {desktop
            ? "USB 桌面 · 操作者声明"
            : source
              ? "合成摄像头"
              : "来源未知"}
        </span>
      </div>
      <p>
        {source?.device_id ?? "UNKNOWN"} · {source?.codec ?? "H264"} ·{" "}
        {source?.stream_status === "ready"
          ? "来源可用"
          : source?.stream_status === "disabled"
            ? "媒体服务未启用"
            : "来源不可用"}
      </p>
      {overlay && (
        <label>
          <input
            type="checkbox"
            checked={visible}
            onChange={(e) => show(e.target.checked)}
          />{" "}
          Viewer OSD · 仅本地显示
        </label>
      )}
      <div className="monitor-player">
        <video
          style={{ opacity: fresh ? 1 : 0 }}
          ref={video}
          autoPlay
          muted
          playsInline
          aria-label={desktop ? "桌面实时画面" : "合成实时画面"}
        />
        {overlay && visible && (
          <div aria-label="视频信息叠加" className="monitor-osd">
            <div>
              {source?.camera_id ?? "UNKNOWN"} ·{" "}
              {source?.source_type ?? "UNKNOWN"} · {status} ·{" "}
              {fresh && stats.width ? stats.width + "×" + stats.height : "—"} ·{" "}
              {fresh ? (stats.fps ?? "—") : "—"} fps
            </div>
            {overlay.map((line, i) => (
              <div key={i}>{line}</div>
            ))}
          </div>
        )}
      </div>
      <div className="research-actions">
        <button
          disabled={source?.stream_status !== "ready"}
          onClick={() => {
            setStream(true);
            setAttempt((n) => n + 1);
          }}
        >
          {stream ? "重新连接视频" : "播放实时视频"}
        </button>
        {stream && <button onClick={() => setStream(false)}>停止播放</button>}
      </div>
      <p role="status">{status}</p>
      {fresh && (
        <>
          <p
            aria-label="接收统计"
            data-bytes={stats.bytes}
            data-stats-time={stats.statsTime}
            data-frames={stats.frames}
            data-dropped={stats.dropped}
            data-lost={stats.lost}
            data-fps={stats.fps}
          >
            分辨率{" "}
            {stats.width && stats.height
              ? stats.width + " × " + stats.height
              : "未知"}{" "}
            · 帧率 {stats.fps ?? "未知"} · 比特率{" "}
            {stats.kbps?.toFixed(1) ?? "未知"} kbps · RTP 丢包{" "}
            {stats.lost ?? "未知"}
          </p>
          <p>
            采集 {utc(stats.frame?.captured)} · 接收{" "}
            {utc(stats.frame?.received)} · 呈现 {utc(stats.frame?.presented)}
          </p>
          <p>
            最近呈现 {idle?.toFixed(1) ?? "未知"} s · 端到端延迟未知 ·
            {source?.device_id ?? "UNKNOWN"} 遥测采集{" "}
            {desktop ? "未关联" : (telemetry?.captured_at ?? "未知")}
          </p>
        </>
      )}
    </section>
  );
}
