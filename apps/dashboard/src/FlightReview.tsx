import { SeriesReview, Series } from "./SeriesReview";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { GroundReview, GroundImport, GroundMeta } from "./GroundReview";
import { ReplayMap } from "./ReplayMap";
export { ReplayMap } from "./ReplayMap";
import { Meta, Plot, useArchive } from "./OfflineReview";
import { recordedSample } from "./controller";
import { ControllerTrace } from "./ControllerTrace";

const api = "/api/v1/review";
const demo = "synthetic-flight-demo";
type Geo = {
  lon: number;
  lat: number;
  alt_m: number | null;
  altitude_datum: string | null;
  crs: string;
};
type Pose = {
  position?: Geo | null;
  height_agl_m?: number;
  speed_mps?: number;
  roll_deg?: number;
  pitch_deg?: number;
  yaw_deg?: number;
};
type Sample = {
  topic: string;
  fields: Record<string, unknown>;
  pose: Pose;
  original_seconds: number | null;
  original_at: string | null;
  timeline_s: number | null;
};
type Track = {
  series?: Series;
  key: string;
  kind: string;
  label: string;
  basis: string;
  provenance: string;
  frame?: string;
  alignment: "reference" | "anchored" | "unrelated";
  aligned_start_s: number | null;
  aligned_end_s: number | null;
  uncertainty_s: number | null;
  anchor_provenance: string | null;
  low_confidence?: boolean;
  sampled: boolean;
  source_count: number;
  rows: Sample[];
};
type Recording = {
  series?: string;
  segment?: number;
  frame_rate?: number;
  missing_before?: number;
  interrupted?: boolean;
  bytes?: number;
  id: string;
  source: string;
  format: string;
  width: number;
  height: number;
  start_s: number;
  end_s: number;
  basis: string;
  sha256: string;
  availability: string;
};
type Replay = {
  mode: "REPLAY";
  master: { log_id: string; timestamp_basis: string; time_limit_s?: number };
  reference_start_s: number | null;
  start_s: number | null;
  end_s: number | null;
  tracks: Track[];
  recording: Recording | null;
  devices: string[];
};
type Experiment = { experiment_id: string; name: string; state: string };
type VideoAnchor = {
  offset: number;
  media_s: number;
  radius: number;
  uncertainty: number;
  provenance: string;
};
type Coordinate = [number, number];

function atOrBefore<T extends { timeline_s: number | null }>(
  rows: T[],
  cursor: number,
) {
  for (let index = rows.length - 1; index >= 0; index--) {
    const row = rows[index];
    if (row.timeline_s !== null && row.timeline_s <= cursor) return row;
  }
  return undefined;
}

function rowLabel(row: Sample) {
  const item = row.fields;
  return (
    [
      item.station_id ??
        (item.station as { station_id?: string } | undefined)?.station_id,
      item.actor,
      item.action ??
        item.event ??
        item.status ??
        item.detail ??
        (item.assessment as { state?: string } | undefined)?.state,
      item.outcome,
    ]
      .filter((value) => typeof value === "string")
      .join(" · ") || row.topic
  );
}

function timeLabel(seconds: number | null, basis?: string) {
  if (seconds === null) return "未同步";
  if (basis === "utc" || basis === "receiver_utc_unverified") {
    const date = new Date(seconds * 1000);
    if (Number.isFinite(date.getTime()))
      return date.toISOString().slice(11, 23) + " UTC";
  }
  return seconds.toFixed(2) + " s";
}

function VideoPlayback({
  recording,
  offset,
  cursor,
  playing,
  rate,
  allowed,
}: {
  recording: Recording;
  offset: number | null;
  cursor: number;
  playing: boolean;
  rate: number;
  allowed: boolean;
}) {
  const ref = useRef<HTMLVideoElement>(null);
  const [state, setState] = useState("正在读取录像");
  const [ready, setReady] = useState(false);
  useEffect(() => {
    const video = ref.current;
    if (!video || !ready || offset === null) return;
    const seconds = cursor - offset;
    if (!allowed || seconds < recording.start_s || seconds >= recording.end_s) {
      video.pause();
      return;
    }
    if (Math.abs(video.currentTime - seconds) > (playing ? 0.25 : 0.04))
      video.currentTime = seconds;
    video.playbackRate = rate;
    if (playing && video.paused)
      void video.play().catch(() => setState("浏览器暂停了自动播放"));
    if (!playing) video.pause();
  }, [ready, offset, cursor, rate, playing, allowed, recording]);
  const url = api + "/recordings/" + recording.id + "/content";
  async function readError() {
    const response = await fetch(url, { method: "HEAD" }).catch(() => null);
    if (response?.status === 404) setState("录像文件缺失");
    else
      setState(
        !response?.ok || ref.current?.error?.code === 2
          ? "录像读取失败"
          : "无法解码或格式不受支持",
      );
  }
  return (
    <div className="flight-recording">
      {recording.availability === "missing" ? (
        <p role="status">录像文件缺失。</p>
      ) : (
        <video
          ref={ref}
          aria-label="历史录像"
          src={url}
          playsInline
          muted
          style={{
            visibility:
              offset !== null &&
              (!allowed ||
                cursor - offset < recording.start_s ||
                cursor - offset >= recording.end_s)
                ? "hidden"
                : "visible",
          }}
          preload="metadata"
          controls={offset === null}
          onLoadedMetadata={() => {
            setReady(true);
            setState("录像可播放");
          }}
          onError={() => void readError()}
        />
      )}
      <p role="status">
        {state} ·{" "}
        {offset === null
          ? "录像未同步"
          : !allowed ||
              cursor - offset < recording.start_s ||
              cursor - offset >= recording.end_s
            ? "播放头在录像有效区间外"
            : "随时间轴播放"}
      </p>
      <p className="flight-muted">
        {recording.source} · {recording.width} × {recording.height} ·{" "}
        {recording.basis}
      </p>
    </div>
  );
}

export function FlightReview({
  operator,
  deviceIds,
  initialSource = demo,
}: {
  operator: boolean;
  deviceIds: string[];
  initialSource?: string;
}) {
  const archives = useArchive<{ enabled: boolean; logs: Meta[] }>(
    api + "/logs",
  );
  const experiments = useArchive<{ experiments: Experiment[] }>(
    "/api/v1/lab/experiments",
  );
  const catalogue = useArchive<{ recordings: Recording[] }>(
    api + "/recordings",
  );
  const communication = useArchive<{ runs: { scenario: string }[] }>(
    api + "/communication",
  );
  const bench = useArchive<{ experiments: string[] }>(api + "/physical-bench");
  const ground = useArchive<{ runs: GroundMeta[] }>(api + "/ground");
  const [source, setSource] = useState(initialSource);

  const [device, setDevice] = useState("sim-01");
  const [compare, setCompare] = useState<string[]>([]);
  const [replay, setReplay] = useState<Replay>();
  const [error, setError] = useState("");
  const [cursor, setCursor] = useState(0);
  const series =
    source.startsWith("series:") && replay?.master.log_id === source
      ? replay.tracks[0]?.series
      : undefined;
  const active = series?.parts.find(
    (p, i) =>
      cursor >= p.start &&
      (cursor <= p.end ||
        (cursor < series.parts[i + 1]?.start &&
          !series.gaps.some(([a]) => a === p.end))),
  );
  const groundId = source.startsWith("ground:")
    ? source.slice(7)
    : (active?.session ?? "");
  const [jump, setJump] = useState("");
  const [rate, setRate] = useState(1);
  const [playing, setPlaying] = useState(false);
  const [traceKey, setTraceKey] = useState("");
  const [eventTrack, setEventTrack] = useState("");
  const [eventDetail, setEventDetail] = useState<Sample>();
  const [asset, setAsset] = useState("");
  const [videoAnchor, setVideoAnchor] = useState<VideoAnchor>();
  const [anchors, setAnchors] = useState<
    Record<string, Record<string, unknown>>
  >({});
  const [uploadStatus, setUploadStatus] = useState("");

  useEffect(() => {
    const abort = new AbortController();
    setPlaying(false);
    setReplay(undefined);
    setError("");
    setTraceKey("");
    setEventTrack("");
    setEventDetail(undefined);
    fetch(api + "/flight", {
      method: "POST",
      signal: abort.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        source,
        device,
        compare_logs: compare,
        anchors: Object.values(anchors),
      }),
    })
      .then(async (response) => {
        if (!response.ok) throw Error();
        const data: Replay = await response.json();
        if (abort.signal.aborted) return;
        setReplay(data);
        setCursor(data.start_s ?? 0);
      })
      .catch(() => {
        if (!abort.signal.aborted) setError("无法读取所选归档。");
      });
    return () => abort.abort();
  }, [source, device, compare, anchors]);

  const start = replay?.start_s ?? 0,
    end = replay?.end_s ?? start;
  const hasClock = replay?.start_s != null;
  const referenceStart = replay?.reference_start_s;
  useEffect(() => {
    if (!playing) return;
    let refreshed = performance.now();
    const task = window.setInterval(() => {
      const now = performance.now(),
        delta = (now - refreshed) / 1000;
      refreshed = now;
      setCursor((position) => Math.min(end, position + delta * rate));
    }, 50);
    return () => window.clearInterval(task);
  }, [playing, rate, end]);
  useEffect(() => {
    if (cursor >= end) setPlaying(false);
  }, [cursor, end]);

  const controllerHistory = useMemo(
    () =>
      (replay?.tracks ?? []).flatMap((track) =>
        track.rows.flatMap((row) => {
          if (row.topic !== "controller-step" || row.timeline_s === null)
            return [];
          const sample = recordedSample(row.fields);
          return sample ? [{ sample, seconds: row.timeline_s }] : [];
        }),
      ),
    [replay],
  );
  const tracks = replay?.tracks ?? [];
  const visualTracks = tracks.filter((track) =>
    track.rows.some(
      (row) => row.timeline_s !== null && Object.keys(row.pose).length > 0,
    ),
  );
  const trace =
    visualTracks.find((track) => track.key === traceKey) ?? visualTracks[0];
  const geospatial = useMemo(
    () =>
      trace?.rows.filter(
        (row) => row.timeline_s != null && "position" in row.pose,
      ) ?? [],
    [trace],
  );
  const trajectory = useMemo<Coordinate[]>(
    () =>
      geospatial.flatMap((row) =>
        row.pose.position
          ? [[row.pose.position.lon, row.pose.position.lat]]
          : [],
      ),
    [geospatial],
  );
  const traceAtCursor =
    trace?.alignment !== "anchored" ||
    (trace.aligned_start_s !== null &&
      trace.aligned_end_s !== null &&
      cursor >= trace.aligned_start_s &&
      cursor <= trace.aligned_end_s);
  const current = traceAtCursor ? atOrBefore(geospatial, cursor) : undefined;
  const fieldsAt = (key: keyof Pose) =>
    (traceAtCursor
      ? atOrBefore(
          trace?.rows.filter((row) => typeof row.pose[key] === "number") ?? [],
          cursor,
        )?.pose[key]
      : undefined) as number | undefined;
  const poseSeries = (key: keyof Pose) =>
    trace?.rows.flatMap((row): [number, number][] => {
      const value = row.pose[key];
      return row.timeline_s !== null && typeof value === "number"
        ? [[row.timeline_s - start, value]]
        : [];
    }) ?? [];
  const altitude =
    trace?.rows.flatMap((row): [number, number][] =>
      row.timeline_s !== null && row.pose.position?.alt_m != null
        ? [[row.timeline_s - start, row.pose.position.alt_m]]
        : [],
    ) ?? [];
  const height = poseSeries("height_agl_m");
  const timeBasis = replay?.master.timestamp_basis;
  const steps = [
    ...new Set(
      tracks.flatMap((track) =>
        track.rows.flatMap((row) =>
          row.timeline_s === null ? [] : [row.timeline_s],
        ),
      ),
    ),
  ].sort((a, b) => a - b);
  const events = tracks.filter(
    (track) =>
      [
        "station",
        "topology",
        "risk",
        "operation",
        "communication",
        "coverage",
      ].includes(track.kind) ||
      (source.startsWith("comm:") && track.kind === "telemetry"),
  );
  const eventRows = events
    .filter((track) => !eventTrack || track.key === eventTrack)
    .flatMap((track) =>
      track.rows
        .filter((row) => row.timeline_s !== null)
        .map((row) => ({ track, row })),
    )
    .sort((a, b) => a.row.timeline_s! - b.row.timeline_s!);
  const atCursor = eventRows.findIndex(({ row }) => row.timeline_s! >= cursor);
  const eventStart =
    atCursor < 0
      ? Math.max(0, eventRows.length - 15)
      : Math.max(0, atCursor - 15);
  const topology = new Map<string, string>();
  for (const track of events.filter((item) => item.kind === "topology"))
    for (const row of track.rows) {
      if (
        row.timeline_s !== null &&
        row.timeline_s <= cursor &&
        typeof row.fields.station_id === "string"
      )
        topology.set(
          row.fields.station_id,
          String(row.fields.event ?? row.topic),
        );
    }
  const selectedVideo = asset
    ? catalogue.data?.recordings.find((recording) => recording.id === asset)
    : replay?.recording;
  const videoOffset =
    selectedVideo && !asset && source === demo
      ? 0
      : (videoAnchor?.offset ?? null);
  const videoAllowed =
    !videoAnchor ||
    ((!series || !!active) &&
      videoAnchor.uncertainty <= (replay?.master.time_limit_s ?? 1) &&
      Math.abs(cursor - videoAnchor.offset - videoAnchor.media_s) <=
        videoAnchor.radius);
  const logs = archives.data?.logs ?? [];

  function chooseSource(value: string) {
    setSource(value);
    setCompare([]);
    setAnchors({});
    setVideoAnchor(undefined);
    setAsset("");
  }
  function seek(time: number) {
    if (Number.isFinite(time)) {
      setPlaying(false);
      setCursor(Math.min(end, Math.max(start, time)));
    }
  }
  function alignLog(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const chosen = logs.find((log) => log.log_id === form.get("log"));
    if (!chosen || !replay || referenceStart == null) return;
    const anchor = {
      source_log_id: chosen.log_id,
      target_log_id: replay.master.log_id,
      source_basis: chosen.timestamp_basis,
      target_basis: replay.master.timestamp_basis,
      source_seconds: Number(form.get("foreign")),
      target_seconds: referenceStart + Number(form.get("primary")),
      uncertainty_seconds: Number(form.get("error")),
      valid_radius_seconds: Number(form.get("radius")),
      provenance: form.get("proof"),
    };
    setAnchors((previous) => ({ ...previous, [chosen.log_id]: anchor }));
  }
  function alignVideo(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    if (referenceStart == null) return;
    const media_s = Number(form.get("media"));
    if (
      !selectedVideo ||
      media_s > selectedVideo.end_s ||
      [
        media_s,
        Number(form.get("primary")),
        Number(form.get("radius")),
        Number(form.get("error")),
      ].some((v) => !Number.isFinite(v)) ||
      !String(form.get("proof")).trim()
    ) {
      setVideoAnchor(undefined);
      return;
    }
    setVideoAnchor({
      offset: referenceStart + Number(form.get("primary")) - media_s,
      media_s,
      uncertainty: Number(form.get("error")),
      radius: Number(form.get("radius")),
      provenance: String(form.get("proof")),
    });
  }
  async function addRecording(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const file = values.get("file");
    if (
      !(file instanceof File) ||
      file.size === 0 ||
      file.size > 64 * 1024 * 1024
    ) {
      setUploadStatus("选择不超过 64 MiB 的录像。");
      return;
    }
    const url = new URLSearchParams();
    for (const key of ["experiment", "source", "width", "height", "duration_s"])
      url.set(key, String(values.get(key)));
    url.set("device", String(values.get("device") || device));
    for (const key of [
      "series",
      "segment",
      "frame_rate",
      "original_start_s",
      "interrupted",
    ])
      if (values.get(key)) url.set(key, String(values.get(key)));
    setUploadStatus("正在入库");
    const reply = await fetch(
      api + "/recordings/" + values.get("format") + "?" + url,
      {
        method: "POST",
        headers: { "Content-Type": "application/octet-stream" },
        body: file,
      },
    ).catch(() => null);
    if (reply?.ok) {
      const added: Recording = await reply.json();
      catalogue.reload();
      setAsset(added.id);
      setVideoAnchor(undefined);
      form.reset();
    }
    setUploadStatus(
      reply?.ok
        ? "录像已入库。添加时间锚点后可与时间轴同步。"
        : "录像入库失败。",
    );
  }

  return (
    <section className="flight-review research" aria-label="Flight Review">
      <div className="panel flight-heading">
        <div className="section-title">
          <h2>Flight Review</h2>
          <span className="chip">REPLAY · 离线</span>
        </div>
        <div className="research-actions">
          <label>
            回放来源{" "}
            <select
              value={source}
              onChange={(e) => chooseSource(e.target.value)}
            >
              <option value={demo}>合成回放样例</option>
              <option value="center">中心接收历史</option>
              {Array.from(
                new Map(
                  ground.data?.runs
                    .filter((r) => r.series_id && r.basis !== "unknown")
                    .map((r) => [r.series_id, r]),
                ),
              ).map(([id, r]) => (
                <option key={id} value={"series:" + id}>
                  Series · {r.hardware} · {r.topic} · {id?.slice(-6)}
                </option>
              ))}
              {ground.data?.runs.map((r) => (
                <option key={r.session} value={"ground:" + r.session}>
                  地面 · {r.hardware} · {r.session.slice(-6)}
                </option>
              ))}
              {communication.data?.runs.map(({ scenario }) => (
                <option key={scenario} value={"comm:" + scenario}>
                  通信实验 · {scenario}
                </option>
              ))}
              {bench.data?.experiments.map((id) => (
                <option key={id} value={"bench:" + id}>
                  台架实验 · {id}
                </option>
              ))}
              {!!experiments.data?.experiments.length && (
                <optgroup label="归档实验">
                  {experiments.data.experiments.map((item) => (
                    <option
                      key={item.experiment_id}
                      value={"experiment:" + item.experiment_id}
                    >
                      {item.name} · {item.state}
                    </option>
                  ))}
                </optgroup>
              )}
              {!!logs.length && (
                <optgroup label="导入日志">
                  {logs.map((item) => (
                    <option key={item.log_id} value={item.log_id}>
                      {item.experiment_id} · {item.vehicle_id} · {item.format}
                    </option>
                  ))}
                </optgroup>
              )}
            </select>
          </label>
          {(source === "center" || source.startsWith("experiment:")) && (
            <label>
              回放设备{" "}
              <select
                value={device}
                onChange={(e) => {
                  setDevice(e.target.value);
                  setAnchors({});
                  setVideoAnchor(undefined);
                }}
              >
                {[
                  ...new Set([
                    "sim-01",
                    ...deviceIds,
                    ...(replay?.devices ?? []),
                    "arducopter",
                    "px4-sih",
                  ]),
                ].map((id) => (
                  <option key={id}>{id}</option>
                ))}
              </select>
            </label>
          )}
          {!!logs.length && (
            <label>
              附加日志{" "}
              <select
                value=""
                disabled={compare.length >= 3}
                onChange={(e) => {
                  const id = e.target.value;
                  if (id) setCompare((selected) => [...selected, id]);
                }}
              >
                <option value="">添加日志（最多 3 份）</option>
                {logs
                  .filter(
                    (item) =>
                      item.log_id !== source && !compare.includes(item.log_id),
                  )
                  .map((item) => (
                    <option key={item.log_id} value={item.log_id}>
                      {item.source_id} · {item.format}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {compare.map((id) => (
            <button
              key={id}
              type="button"
              onClick={() => {
                setCompare((selected) =>
                  selected.filter((item) => item !== id),
                );
                setAnchors(({ [id]: _, ...remaining }) => remaining);
              }}
            >
              移除 {logs.find((log) => log.log_id === id)?.source_id ?? id}
            </button>
          ))}
        </div>
        {operator && archives.data?.enabled && (
          <GroundImport
            logs={logs}
            select={(id) => {
              ground.reload();
              chooseSource("ground:" + id);
            }}
          />
        )}
        <div className="flight-controls">
          <button
            disabled={!hasClock || end === start}
            onClick={() => {
              if (playing) setPlaying(false);
              else {
                if (cursor >= end) setCursor(start);
                setPlaying(true);
              }
            }}
          >
            {playing ? "暂停回放" : "播放回放"}
          </button>
          <button
            disabled={!hasClock}
            onClick={() =>
              seek(
                [...steps].reverse().find((value) => value < cursor - 1e-6) ??
                  start,
              )
            }
          >
            上一帧
          </button>
          <button
            disabled={!hasClock}
            onClick={() =>
              seek(steps.find((value) => value > cursor + 1e-6) ?? end)
            }
          >
            下一帧
          </button>
          <label>
            倍速{" "}
            <select
              value={rate}
              onChange={(e) => setRate(Number(e.target.value))}
            >
              {[0.25, 0.5, 1, 2, 4].map((value) => (
                <option value={value} key={value}>
                  {value}×
                </option>
              ))}
            </select>
          </label>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (jump !== "") seek(start + Number(jump));
            }}
          >
            <label>
              跳转秒数{" "}
              <input
                type="number"
                min={0}
                max={Math.max(0, end - start)}
                step="any"
                value={jump}
                onChange={(e) => setJump(e.target.value)}
              />
            </label>
            <button disabled={!hasClock}>跳转</button>
          </form>
        </div>
        <label className="flight-scrubber">
          多数据源时间轴
          <input
            type="range"
            min={0}
            max={Math.max(0.001, end - start)}
            step="0.01"
            value={cursor - start}
            disabled={!hasClock}
            onChange={(e) => seek(start + Number(e.target.value))}
          />
        </label>
        <output aria-label="播放时间">
          {hasClock
            ? (cursor - start).toFixed(2) +
              " / " +
              (end - start).toFixed(2) +
              " s"
            : "无可播放时标"}{" "}
          · {hasClock ? timeLabel(cursor, timeBasis) : "时间基准未知"}
        </output>
        {error && <p role="alert">{error}</p>}
        {compare.length > 0 && replay && referenceStart != null && (
          <details>
            <summary>为附加日志设置时间锚点</summary>
            <form className="research-actions" onSubmit={alignLog}>
              <label>
                锚点日志{" "}
                <select name="log" required>
                  {logs
                    .filter(
                      (log) =>
                        compare.includes(log.log_id) &&
                        log.timestamp_basis !== "unknown",
                    )
                    .map((log) => (
                      <option key={log.log_id} value={log.log_id}>
                        {log.source_id} · {log.format}
                      </option>
                    ))}
                </select>
              </label>
              <label>
                附加日志原始秒数{" "}
                <input name="foreign" type="number" step="any" required />
              </label>
              <label>
                主来源起点相对秒数{" "}
                <input name="primary" type="number" step="any" required />
              </label>
              <label>
                有效半径 s{" "}
                <input
                  name="radius"
                  type="number"
                  min="0.001"
                  step="any"
                  defaultValue={5}
                  required
                />
              </label>
              <label>
                不确定度 s{" "}
                <input name="error" type="number" min="0" step="any" required />
              </label>
              <label>
                锚点依据 <input name="proof" maxLength={200} required />
              </label>
              <button>应用日志锚点</button>
            </form>
          </details>
        )}
      </div>
      {series && (
        <SeriesReview
          key={source}
          series={series}
          id={source.slice(7)}
          active={groundId}
          seek={seek}
        />
      )}
      {groundId && (
        <GroundReview
          key={groundId}
          id={groundId}
          runs={ground.data?.runs ?? []}
          select={(id) => chooseSource("ground:" + id)}
          cursor={cursor}
          seek={seek}
          operator={operator}
        />
      )}
      <div className="flight-grid">
        {!groundId && !series && (
          <section className="panel flight-spatial">
            <div className="section-title">
              <h3>历史轨迹</h3>
              <span className="chip">WGS 84</span>
            </div>
            {visualTracks.length > 1 && (
              <label>
                轨迹来源{" "}
                <select
                  value={trace?.key}
                  onChange={(e) => setTraceKey(e.target.value)}
                >
                  {visualTracks.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <ReplayMap path={trajectory} current={current?.pose.position} />
            {!traceAtCursor && <p>播放头超出该轨迹可同步区间。</p>}
            <div className="flight-readouts">
              <span>
                位置{" "}
                <strong>
                  {current?.pose.position
                    ? [current.pose.position.lat, current.pose.position.lon]
                        .map((n) => n.toFixed(5))
                        .join(", ")
                    : "未知"}
                </strong>
              </span>
              <span>
                姿态 R / P / Y{" "}
                <strong>
                  {(["roll_deg", "pitch_deg", "yaw_deg"] as const)
                    .map((key) => fieldsAt(key)?.toFixed(1) ?? "–")
                    .join(" / ")}
                  °
                </strong>
              </span>
              <span>
                速度{" "}
                <strong>{fieldsAt("speed_mps")?.toFixed(1) ?? "–"} m/s</strong>
              </span>
              <span>
                位置样本{" "}
                <strong>
                  {current
                    ? timeLabel(current.original_seconds, trace?.basis)
                    : "无"}
                </strong>
              </span>
            </div>
          </section>
        )}
        <section className="panel flight-media">
          <div className="section-title">
            <h3>历史录像</h3>
            <span className="chip">HTTP 文件</span>
          </div>
          <label>
            录像{" "}
            <select
              value={asset}
              onChange={(e) => {
                setAsset(e.target.value);
                setVideoAnchor(undefined);
              }}
            >
              <option value="">
                {replay?.recording ? "当前合成录像" : "选择录像"}
              </option>
              {catalogue.data?.recordings.map((recording) => (
                <option key={recording.id} value={recording.id}>
                  {recording.source}
                  {recording.series
                    ? " · " +
                      recording.series.slice(0, 8) +
                      " #" +
                      recording.segment
                    : ""}
                </option>
              ))}
            </select>
          </label>
          {selectedVideo ? (
            <VideoPlayback
              key={selectedVideo.id}
              recording={selectedVideo}
              offset={videoOffset}
              cursor={cursor}
              playing={playing}
              rate={rate}
              allowed={videoAllowed}
            />
          ) : (
            <p>当前来源没有关联录像。</p>
          )}
          {selectedVideo && (
            <Sidecar
              clip={selectedVideo}
              source={source}
              anchor={videoAnchor}
              threshold={replay?.master.time_limit_s ?? 1}
              start={start}
              end={end}
            />
          )}
          {asset && referenceStart != null && (
            <details>
              <summary>设置录像时间锚点</summary>
              <form className="research-actions" onSubmit={alignVideo}>
                <label>
                  录像秒数{" "}
                  <input
                    name="media"
                    type="number"
                    min="0"
                    step="any"
                    required
                  />
                </label>
                <label>
                  主来源起点相对秒数{" "}
                  <input name="primary" type="number" step="any" required />
                </label>
                <label>
                  有效半径 s{" "}
                  <input
                    name="radius"
                    type="number"
                    min="0.001"
                    step="any"
                    defaultValue={5}
                    required
                  />
                </label>
                <label>
                  不确定度 s{" "}
                  <input
                    name="error"
                    type="number"
                    min="0"
                    step="any"
                    required
                  />
                </label>
                <label>
                  同步依据 <input name="proof" maxLength={200} required />
                </label>
                <button>应用录像锚点</button>
              </form>
            </details>
          )}
          {videoAnchor && (
            <p>
              人工锚点 · ± {videoAnchor.uncertainty} s ·{" "}
              {videoAnchor.provenance}{" "}
              {videoAnchor.uncertainty > (replay?.master.time_limit_s ?? 1) &&
                " · 误差超限，未同步"}
            </p>
          )}
          {operator && archives.data?.enabled && (
            <details>
              <summary>导入授权录像</summary>
              <form className="research-actions" onSubmit={addRecording}>
                <label>
                  录像文件{" "}
                  <input name="file" type="file" accept=".mp4,.webm" required />
                </label>
                <label>
                  录像格式{" "}
                  <select name="format">
                    <option>webm</option>
                    <option>mp4</option>
                  </select>
                </label>
                <label>
                  录像来源 <input name="source" maxLength={100} required />
                </label>
                <label>
                  录像设备{" "}
                  <input name="device" placeholder={device} maxLength={48} />
                </label>
                <label>
                  录像分组 UUID <input name="series" />
                </label>
                <label>
                  卷号（从 0 开始）
                  <input type="number" min="0" name="segment" />
                </label>
                <label>
                  原媒体起点 s{" "}
                  <input
                    name="original_start_s"
                    min="0"
                    type="number"
                    step="any"
                  />
                </label>
                <label>
                  实测帧率{" "}
                  <input
                    type="number"
                    name="frame_rate"
                    step="any"
                    min="0.001"
                  />
                </label>
                <label>
                  <input type="checkbox" name="interrupted" />
                  录像中断
                </label>
                <label>
                  所属实验 <input name="experiment" maxLength={64} required />
                </label>
                <label>
                  分辨率宽{" "}
                  <input
                    name="width"
                    type="number"
                    min={1}
                    max={8192}
                    required
                  />
                </label>
                <label>
                  分辨率高{" "}
                  <input
                    name="height"
                    type="number"
                    min={1}
                    max={8192}
                    required
                  />
                </label>
                <label>
                  录像时长 s{" "}
                  <input
                    name="duration_s"
                    type="number"
                    min="0.001"
                    max={86400}
                    step="any"
                    required
                  />
                </label>
                <button>保存录像</button>
                <output>{uploadStatus}</output>
              </form>
            </details>
          )}
        </section>
        {!groundId && !series && (
          <section className="panel flight-charts">
            <h3>高度与速度</h3>
            <div>
              {height.length ? (
                <Plot
                  points={height}
                  cursor={cursor - start}
                  label="离地高度 AGL m"
                />
              ) : altitude.length ? (
                <Plot
                  points={altitude}
                  cursor={cursor - start}
                  label={
                    "高度 m · " +
                    (trace?.rows.find((row) => row.pose.position?.alt_m != null)
                      ?.pose.position?.altitude_datum ?? "基准未知")
                  }
                />
              ) : (
                <p>未记录高度。</p>
              )}
              {poseSeries("speed_mps").length ? (
                <Plot
                  points={poseSeries("speed_mps")}
                  cursor={cursor - start}
                  label="速度 m/s"
                />
              ) : (
                <p>未记录速度。</p>
              )}
            </div>
          </section>
        )}
        <section className="panel flight-events">
          <h3>地面站与事件</h3>
          {topology.size > 0 && (
            <p aria-label="历史拓扑">
              {[...topology]
                .map(([name, state]) => name + " · " + state)
                .join("  /  ")}
            </p>
          )}
          {events.length > 1 && (
            <label>
              历史事件轨道{" "}
              <select
                aria-label="历史事件轨道"
                value={eventTrack}
                onChange={(e) => {
                  setEventTrack(e.target.value);
                  setEventDetail(undefined);
                }}
              >
                <option value="">全部轨道</option>
                {events.map((track) => (
                  <option key={track.key} value={track.key}>
                    {track.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <ul>
            {eventRows
              .slice(eventStart, eventStart + 120)
              .map(({ track, row }, index) => (
                <li
                  key={track.key + index}
                  data-past={row.timeline_s! <= cursor}
                >
                  <button
                    onClick={() => {
                      setEventDetail(row);
                      seek(row.timeline_s!);
                    }}
                  >
                    {timeLabel(row.timeline_s!, timeBasis)} · {rowLabel(row)}
                  </button>
                  <small>{track.label}</small>
                </li>
              ))}
          </ul>
          {!eventRows.length && <p>时间轴内没有已关联事件。</p>}
          {eventDetail && (
            <details open>
              <summary>所选事件证据</summary>
              <pre className="comm-detail">
                {JSON.stringify(eventDetail.fields, null, 2)}
              </pre>
            </details>
          )}
        </section>
      </div>
      {controllerHistory.length > 0 && (
        <section className="panel flight-sources">
          <h3>历史手柄输入</h3>
          <ControllerTrace
            samples={controllerHistory}
            origin={start}
            cursor={cursor}
            clock="实验虚拟时间 · 相对秒"
          />
        </section>
      )}
      <section className="panel flight-sources">
        <h3>数据源与时间依据</h3>
        {tracks.map((track) => (
          <details key={track.key}>
            <summary>
              {track.label} ·{" "}
              {track.alignment === "unrelated"
                ? "未同步"
                : track.alignment === "anchored"
                  ? "显式锚点"
                  : "参考时钟"}{" "}
              · {track.rows.length} / {track.source_count}
            </summary>
            <p>
              {track.basis} · {track.provenance} · {track.frame ?? "坐标系未知"}
              {track.anchor_provenance
                ? " · ± " +
                  track.uncertainty_s +
                  " s · " +
                  track.anchor_provenance
                : ""}
            </p>
            {track.low_confidence && <p>锚点误差超限，未同步</p>}
            {track.kind === "ground" && (
              <p>
                本卷使用独立原始时钟。UTC 锚点、误差和时钟变化见 Clock Quality
                与原始观测。
              </p>
            )}
            {!track.anchor_provenance && <p>跨源误差未知</p>}
            {track.sampled && (
              <p>按时间降采样。完整解析窗口可在 Log Review 中分段读取。</p>
            )}
            <ul>
              {track.rows
                .filter((row) => row.timeline_s === null)
                .slice(0, 24)
                .map((row, i) => (
                  <li key={i}>
                    {row.original_at ??
                      (row.original_seconds == null
                        ? "原始时间未知"
                        : timeLabel(row.original_seconds, track.basis))}{" "}
                    · {rowLabel(row)}
                  </li>
                ))}
            </ul>
          </details>
        ))}
      </section>
    </section>
  );
}

function Sidecar({
  clip,
  source,
  anchor,
  threshold,
  start,
  end,
}: {
  clip: Recording;
  source: string;
  anchor?: VideoAnchor;
  threshold: number;
  start: number;
  end: number;
}) {
  const from = anchor
    ? Math.max(0, anchor.media_s - anchor.radius, start - anchor.offset)
    : 0;
  const to = anchor
    ? Math.min(clip.end_s, anchor.media_s + anchor.radius, end - anchor.offset)
    : 0;
  function stamp(s: number) {
    const ms = Math.floor(s * 1000);
    return (
      [
        Math.floor(ms / 3600000),
        Math.floor(ms / 60000) % 60,
        Math.floor(ms / 1000) % 60,
      ]
        .map((n) => String(n).padStart(2, "0"))
        .join(":") +
      "." +
      String(ms % 1000).padStart(3, "0")
    );
  }
  const captions =
    anchor && anchor.uncertainty <= threshold && to - from >= 0.001
      ? "WEBVTT\n\n" +
        stamp(from) +
        " --> " +
        stamp(to) +
        "\nREPLAY · " +
        clip.id +
        " · " +
        source +
        " · t = media + " +
        anchor.offset +
        " s ± " +
        anchor.uncertainty +
        " s\n"
      : null;
  return (
    <div className="research-actions">
      <p>
        操作者声明 · {clip.bytes ?? "—"} B · {clip.frame_rate ?? "—"} fps ·{" "}
        {clip.interrupted ? "录像中断" : ""}{" "}
        {clip.missing_before ? "前缺 " + clip.missing_before + " 卷" : ""}
      </p>
      <a
        href={api + "/recordings/" + clip.id + "/content"}
        download={clip.id + "." + clip.format}
      >
        原始视频
      </a>
      <a
        download={clip.id + ".json"}
        href={
          "data:application/json;charset=utf-8," +
          encodeURIComponent(
            JSON.stringify(
              {
                clip,
                reference: source,
                anchor: anchor ?? null,
                limit_s: threshold,
              },
              null,
              2,
            ),
          )
        }
      >
        历史元数据
      </a>
      {captions && (
        <a
          download={clip.id + ".vtt"}
          href={"data:text/vtt;charset=utf-8," + encodeURIComponent(captions)}
        >
          时间锚点字幕 VTT
        </a>
      )}
    </div>
  );
}
