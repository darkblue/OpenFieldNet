import { useState } from "react";
import { useArchive } from "./OfflineReview";
import type { GroundMeta } from "./GroundReview";

export type Series = {
  parts: { part: number; session: string; start: number; end: number }[];
  gaps: [number, number][];
  missing: number[];
  extent_known: boolean;
  meta: GroundMeta;
};
type Page = {
  rows: {
    part: number;
    index: number;
    sample: { t: number; event?: string };
  }[];
  count: number;
  mean: number | null;
  valid: number;
  valid_ratio: number | null;
};
const metrics: Record<string, string> = {
  temperature_c: "°C",
  ground_mps: "m/s",
  altitude_m: "m",
  hdop: "1",
  vdop: "1",
  satellites_used: "颗",
  cn0_dbhz: "dB-Hz",
  snr_db: "dB",
  lq_pct: "%",
  received: "条",
  rtt_ms: "ms",
};
function Download({ url }: { url: string }) {
  const [message, set] = useState("");
  const [busy, lock] = useState(false);
  async function save() {
    lock(true);
    set("正在生成分卷…");
    try {
      const res = await fetch(url);
      if (!res.ok || !res.body)
        throw Error(
          res.status === 507
            ? "服务端空间不足"
            : res.status === 413
              ? "请缩短导出区间"
              : "导出失败 " + res.status,
        );
      const size = Number(res.headers.get("Content-Length"));
      const reader = res.body.getReader();
      const chunks: BlobPart[] = [];
      let n = 0;
      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        chunks.push(value);
        n += value.byteLength;
        set("已接收 " + Math.round((100 * n) / size) + "%");
      }
      if (n !== size) throw Error("接收不完整");
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        new Blob(chunks, { type: "application/zip" }),
      );
      link.download = "historical-series.zip";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 30000);
      set("已提交浏览器保存");
    } catch (error) {
      set(String(error));
    } finally {
      lock(false);
    }
  }
  return (
    <>
      <button disabled={busy} onClick={save}>
        导出 Series ZIP
      </button>
      {message}
    </>
  );
}
function Rows({ url, seek }: { url: string; seek: (t: number) => void }) {
  const [offset, change] = useState(0);
  const { data: d, error } = useArchive<Page>(
    url + "&limit=50&offset=" + offset,
  );
  if (error || !d)
    return <p>{error ? "请检查历史区间及证据一致性" : "正在统计…"}</p>;
  return (
    <>
      <p>
        数值样本 {d.valid} / {d.count} · 有效率{" "}
        {d.valid_ratio == null ? "—" : (d.valid_ratio * 100).toFixed(2) + "%"} ·
        原始样本均值 {d.mean?.toFixed(3) ?? "UNKNOWN"}
      </p>
      <details>
        <summary>
          跨卷原始记录 · {offset + 1}–{offset + d.rows.length}
        </summary>
        <button disabled={!offset} onClick={() => change(offset - 50)}>
          上一批
        </button>
        <button
          disabled={offset + 50 >= d.count}
          onClick={() => change(offset + 50)}
        >
          下一批
        </button>
        <div className="series-page">
          {d.rows.map((r) => (
            <details key={r.part + "-" + r.index}>
              <summary>
                卷 {r.part + 1} · {r.sample.t} s · {r.sample.event ?? "采样"}
              </summary>
              <button onClick={() => seek(r.sample.t)}>定位记录</button>
              <pre>{JSON.stringify(r.sample, null, 2)}</pre>
            </details>
          ))}
        </div>
      </details>
    </>
  );
}
export function SeriesReview({
  id,
  series,
  active,
  seek,
}: {
  id: string;
  series: Series;
  active: string;
  seek: (t: number) => void;
}) {
  const [metric, measure] = useState("temperature_c");
  const [range, set] = useState("");
  const [only, single] = useState(false);
  const base = "/api/v1/review/ground/series/" + id;
  const q = "metric=" + metric + range;
  const choices = {
    ...metrics,
    network_rssi: series.meta.network_unit,
    receiver_rssi: series.meta.receiver_unit,
  };
  return (
    <section className="panel research" aria-label="Series Review">
      <div className="section-title">
        <h2>Series Review</h2>
        <span className="chip">REPLAY · {series.parts.length} 卷</span>
      </div>
      <p>
        {series.meta.hardware} · {series.meta.basis} · {series.meta.topic} ·{" "}
        {series.meta.converter} · {series.meta.altitude_reference} ·{" "}
        {series.meta.vertical_datum}
      </p>
      <label>
        卷定位{" "}
        <select
          value={active}
          onChange={(e) =>
            seek(series.parts.find((p) => p.session === e.target.value)!.start)
          }
        >
          <option value="" disabled>
            缺口 · UNKNOWN
          </option>
          {series.parts.map((p) => (
            <option value={p.session} key={p.session}>
              卷 {p.part + 1} · {p.start}–{p.end} s
            </option>
          ))}
        </select>
      </label>
      {!series.extent_known && <p>旧版清单 · 总卷数未知</p>}
      {!!series.missing.length && (
        <p>缺卷 {series.missing.map((n) => n + 1).join(", ")}</p>
      )}
      {!active && <strong>无记录 · GAP · UNKNOWN</strong>}
      {series.gaps.map(([a, b]) => (
        <button key={a} onClick={() => seek(b)}>
          间断 {a}–{b} s
        </button>
      ))}
      <form
        className="research-actions"
        onSubmit={(e) => {
          e.preventDefault();
          const f = new FormData(e.currentTarget);
          set("&start=" + (f.get("a") || 0) + "&end=" + (f.get("b") || 1e12));
        }}
      >
        <select
          aria-label="全卷统计指标"
          value={metric}
          onChange={(e) => measure(e.target.value)}
        >
          {Object.entries(choices).map(([k, v]) => (
            <option key={k} value={k}>
              {k} · {v}
            </option>
          ))}
        </select>
        <input
          type="number"
          name="a"
          min="0"
          step="any"
          placeholder="原始起点 s"
        />
        <input
          type="number"
          name="b"
          min="0"
          step="any"
          placeholder="原始终点 s"
        />
        <button>应用区间</button>
      </form>
      <small>统计和导出范围 · {range ? range.slice(1) : "全部已归档卷"}</small>
      <Rows key={q} url={base + "/samples?" + q} seek={seek} />
      <div className="research-actions">
        <label>
          <input
            type="checkbox"
            checked={only}
            onChange={(e) => single(e.target.checked)}
          />
          仅选定指标与证据索引
        </label>
        <Download url={base + "/archive?" + (only ? q : range.slice(1))} />
      </div>
    </section>
  );
}
