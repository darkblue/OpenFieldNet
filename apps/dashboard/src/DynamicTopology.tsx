import { useEffect, useRef, useState } from "react";

type Status = { state: string; source: string; observed_at: string | null; valid: boolean };
type Station = {
  station_id: string;
  session_id: string | null;
  station: { kind: string; position_enu_m: [number, number, number] } | null;
  position_at: string | null;
  position_status: string;
  last_observed_at: string | null;
  pending: number | null;
  dimensions: Record<string, Status>;
  edges: { target: string; kind: string; evidence: string }[];
};
type TopologyEvent = { id: number; at: string; station_id: string; event: string; payload: { report?: { session_id: string } } };
type Snapshot = { mode: "REPLAY"; at: string; at_event: number; nodes: Station[] };
export type Topology = { nodes: Station[]; events: TopologyEvent[]; next_before: number | null };

const dimensions: Record<string, string> = {
  membership: "成员身份", process: "进程健康", backhaul: "中心回传",
  observation: "独立观测", storage: "本地存储", media: "独立媒体", clock: "时钟质量",
};

export default function DynamicTopology() {
  const [current, setCurrent] = useState<Topology>();
  const [error, setError] = useState(false);
  const [archive, setArchive] = useState<Topology>();
  const [replay, setReplay] = useState<Snapshot>();
  const [selectedEvent, setSelectedEvent] = useState<number>();
  const [selectedStation, setSelectedStation] = useState("");
  const replayRequest = useRef(0);
  useEffect(() => {
    const cancellation = new AbortController();
    async function refresh() {
      try {
        const reply = await fetch("/api/v1/sitl-topology", { signal: cancellation.signal });
        if (!reply.ok) throw Error();
        setCurrent(await reply.json());
        setError(false);
      } catch {
        if (!cancellation.signal.aborted) setError(true);
      }
    }
    void refresh();
    const timer = window.setInterval(refresh, 2000);
    return () => {
      window.clearInterval(timer);
      cancellation.abort();
    };
  }, []);
  async function older() {
    const cursor = (archive ?? current)?.next_before;
    if (!cursor) return;
    const reply = await fetch("/api/v1/sitl-topology?before=" + cursor);
    if (reply.ok) setArchive(await reply.json());
  }

  async function viewEvent(event: TopologyEvent) {
    const version = ++replayRequest.current;
    const reply = await fetch("/api/v1/sitl-topology/history/" + event.id).catch(() => null);
    if (!reply?.ok) return;
    const snapshot = await reply.json();
    if (version !== replayRequest.current) return;
    setSelectedEvent(event.id);
    setSelectedStation(event.station_id);
    setReplay(snapshot);
  }

  const nodes = replay?.nodes ?? current?.nodes ?? [];
  const selected = nodes.find((node) => node.station_id === selectedStation) ?? nodes[0];
  const positions = nodes.filter((node) => node.station !== null);
  const events = (archive ?? current)?.events ?? [];
  const detail = events.find((event) => event.id === selectedEvent);
  const extent = Math.max(1, ...positions.flatMap((node) => node.station!.position_enu_m.slice(0, 2).map(Math.abs)));
  return (
    <section className="panel research">
      <h2>Dynamic Topology Lab</h2>
      <p>{replay ? "REPLAY · 合成拓扑 · " + replay.at : "SITL · ArduCopter 被动观测"}</p>
      <p>观测和回传分别显示。逻辑连接可共用 Broker、主机或网卡。单站状态只说明该站的可观测性。</p>
      {replay && <button onClick={() => { ++replayRequest.current; setReplay(undefined); setSelectedEvent(undefined); }}>返回实时拓扑</button>}
      {error && <p role="alert">无法取得当前拓扑。显示最近成功取得的记录。</p>}
      {!!positions.length && <div style={{ position: "relative", minHeight: 210, border: "1px solid #617779", marginBottom: 16 }} aria-label="合成 ENU 站点示意">
        {positions.map((node) => {
          const [east, north] = node.station!.position_enu_m;
          return <button key={node.station_id} onClick={() => setSelectedStation(node.station_id)}
            title={node.station_id}
            aria-label={node.station_id + (node.position_status === "LAST_KNOWN" ? " 最后已知位置" : "")}
            style={{position: "absolute", top: (50 - north / extent * 37) + "%", left: (50 + east / extent * 37) + "%",
              transform: "translate(-50%, -50%)", opacity: node.position_status === "LAST_KNOWN" ? 0.65 : 1}}>
            {node.station_id.replace(/^station-/, "")}{node.position_status === "LAST_KNOWN" ? " ◌" : ""}
          </button>;
        })}
      </div>}
      {!nodes.length && <p>等待通过授权的站点加入。使用 station_lab.py 启动独立节点。</p>}
      {selected && <>
        <label htmlFor="topology-station">站点</label>
        <select id="topology-station" value={selected.station_id} onChange={event => setSelectedStation(event.target.value)}>
          {nodes.map((node) => <option key={node.station_id}>{node.station_id}</option>)}
        </select>
        <p>{selected.station?.kind ?? "未知类型"} · {selected.session_id ?? "尚无会话"}</p>
        {selected.station && <p>{selected.position_status === "LAST_KNOWN" ? "最后已知位置" : "合成位置"} · ENU {selected.station.position_enu_m.map(n => n.toFixed(1)).join(", ")} m · {selected.position_at}</p>}
        <p>最近观测 {selected.last_observed_at ?? "未知"} · 待确认缓存 {selected.pending ?? "未知"}</p>
        <div className="mavlink-scroll"><table>
          <thead><tr><th>维度</th><th>状态</th><th>时间</th><th>依据</th></tr></thead>
          <tbody>{Object.entries(selected.dimensions).map(([key, value]) => <tr key={key}>
            <td>{dimensions[key]}</td><td>{value.state}</td><td>{value.observed_at ?? "未知"}</td><td>{value.source}</td>
          </tr>)}</tbody>
        </table></div>
        <ul>{selected.edges.map((edge) => <li key={edge.kind}>{selected.station_id} → {edge.target} · {edge.kind} · {edge.evidence}</li>)}</ul>
      </>}
      <h3>拓扑历史</h3>
      {archive && <button onClick={() => { setArchive(undefined); setSelectedEvent(undefined); }}>最新事件</button>}
      <div className="mavlink-scroll"><table>
        <thead><tr><th>时间</th><th>站点</th><th>事件</th></tr></thead>
        <tbody>{events.map((event) => <tr key={event.id}>
          <td>{event.at}</td><td>{event.station_id}</td><td><button onClick={() => { void viewEvent(event); }}>{event.event}</button></td>
        </tr>)}</tbody>
      </table></div>
      {(archive ?? current)?.next_before && <button onClick={() => { void older(); }}>更早的事件</button>}
      {detail && <pre aria-label="历史事件详情">{JSON.stringify(detail, null, 2)}</pre>}
    </section>
  );
}
