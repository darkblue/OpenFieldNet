import { ChangeEvent, useEffect, useState } from "react";
import type { Snapshot } from "./feed";

type Source = "gamepad" | "mock" | "recorded";
type Sample = { id: string; axes: number[]; buttons: boolean[]; at: string };
type Experiment = { experiment_id: string; name: string; state: string };
const empty = (): Sample => ({
  id: "本地模拟手柄",
  axes: [0, 0, 0, 0],
  buttons: [false, false, false, false],
  at: new Date().toISOString(),
});

function readPads() {
  try {
    return Array.from(navigator.getGamepads()).filter(
      (pad): pad is Gamepad => !!pad?.connected,
    );
  } catch {
    return [];
  }
}

function browserSample(pad: Gamepad): Sample {
  return {
    id: pad.id.slice(0, 100) || "浏览器输入设备",
    axes: Array.from(pad.axes).slice(0, 16),
    buttons: Array.from(pad.buttons)
      .slice(0, 32)
      .map((button) => button.pressed),
    at: new Date().toISOString(),
  };
}

function parseRecording(text: string): Sample[] {
  const document = JSON.parse(text);
  const rows = Array.isArray(document) ? document : document?.controller_inputs;
  if (!Array.isArray(rows) || !rows.length || rows.length > 2048)
    throw Error("Invalid recording");
  return rows.map((value): Sample => {
    const at = value?.observed_at ?? value?.at;
    if (
      typeof at !== "string" ||
      !Number.isFinite(Date.parse(at)) ||
      !Array.isArray(value.axes) ||
      value.axes.length > 16 ||
      !value.axes.every(
        (axis: unknown) =>
          typeof axis === "number" &&
          Number.isFinite(axis) &&
          Math.abs(axis) <= 1,
      ) ||
      !Array.isArray(value.buttons) ||
      value.buttons.length > 32 ||
      !value.buttons.every((pressed: unknown) => typeof pressed === "boolean")
    )
      throw Error("Invalid input sample");
    return {
      id: String(value.controller ?? value.id ?? "历史输入").slice(0, 100),
      axes: value.axes,
      buttons: value.buttons,
      at,
    };
  });
}

export function ControllerInspector({
  operator,
}: {
  operator: Snapshot["operator"];
}) {
  const [source, setSource] = useState<Source>("gamepad");
  const [focused, setFocused] = useState(
    () => document.hasFocus() && !document.hidden,
  );
  const [pads, setPads] = useState<Gamepad[]>([]);
  const [index, setIndex] = useState<number>();
  const [browser, setBrowser] = useState<Sample>();
  const [mock, setMock] = useState<Sample>(empty);
  const [mockConnected, setMockConnected] = useState(true);
  const [centre, setCentre] = useState<number[]>();
  const [rows, setRows] = useState<Sample[]>([]);
  const [recordAt, setRecordAt] = useState(0);
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [experiment, setExperiment] = useState("");
  const [device, setDevice] = useState("");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const supported = typeof navigator.getGamepads === "function";

  useEffect(() => {
    const sync = () => setFocused(document.hasFocus() && !document.hidden);
    const blur = () => setFocused(false);
    window.addEventListener("focus", sync);
    window.addEventListener("blur", blur);
    document.addEventListener("visibilitychange", sync);
    return () => {
      window.removeEventListener("focus", sync);
      window.removeEventListener("blur", blur);
      document.removeEventListener("visibilitychange", sync);
    };
  }, []);

  useEffect(() => {
    if (source !== "gamepad" || !focused || !supported) return;
    const read = () => {
      const detected = readPads();
      setPads(detected);
      const pad =
        detected.find((item) => item.index === index) ??
        (index === undefined ? detected[0] : undefined);
      setBrowser(pad ? browserSample(pad) : undefined);
    };
    const disconnect = (event: GamepadEvent) => {
      if (index === undefined || event.gamepad.index === index)
        setCentre(undefined);
      read();
    };
    read();
    const timer = window.setInterval(read, 100);
    window.addEventListener("gamepadconnected", read);
    window.addEventListener("gamepaddisconnected", disconnect);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("gamepadconnected", read);
      window.removeEventListener("gamepaddisconnected", disconnect);
    };
  }, [source, focused, supported, index]);

  useEffect(() => {
    if (
      !focused ||
      (source === "gamepad" && !browser) ||
      (source === "mock" && !mockConnected)
    ) {
      setCentre(undefined);
    }
  }, [browser, focused, mockConnected, source]);

  async function refreshExperiments(signal?: AbortSignal) {
    const reply = await fetch("/api/v1/lab/experiments", { signal }).catch(
      () => null,
    );
    if (reply?.ok) setExperiments((await reply.json()).experiments);
  }

  useEffect(() => {
    if (!operator) return;
    const abort = new AbortController();
    void refreshExperiments(abort.signal);
    return () => abort.abort();
  }, [!!operator]);

  const selected =
    source === "recorded"
      ? rows[recordAt]
      : !focused
        ? undefined
        : source === "mock"
          ? mockConnected
            ? mock
            : undefined
          : browser;
  const state =
    source === "recorded"
      ? selected
        ? "历史样本"
        : "等待导入"
      : !focused
        ? "输入采样暂停 · 窗口失焦"
        : source === "gamepad" && !supported
          ? "浏览器不支持 Gamepad API"
          : selected
            ? "已连接"
            : "未连接";

  async function load(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    try {
      if (!file || file.size > 1024 * 1024) throw Error();
      setRows(parseRecording(await file.text()));
      setRecordAt(0);
      setNotice("");
    } catch {
      setRows([]);
      setNotice("无法读取历史输入文件。");
    }
  }

  async function step() {
    if (
      !operator ||
      !focused ||
      document.hidden ||
      !document.hasFocus() ||
      source === "recorded" ||
      !experiment ||
      !device ||
      pending
    )
      return;
    const detected = source === "gamepad" ? readPads() : [];
    const pad =
      detected.find((item) => item.index === index) ??
      (index === undefined ? detected[0] : undefined);
    const sample =
      source === "gamepad"
        ? pad
          ? browserSample(pad)
          : undefined
        : mockConnected
          ? mock
          : undefined;
    if (!sample) return setNotice("输入设备已断开。");
    const now = Date.now();
    setPending(true);
    try {
      const response = await fetch("/api/v1/lab/controller-input", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          request_id: crypto.randomUUID(),
          experiment_id: experiment,
          device_id: device,
          source,
          controller: sample.id,
          axes: sample.axes,
          buttons: sample.buttons,
          observed_at: new Date(now).toISOString(),
          expires_at: new Date(now + 5000).toISOString(),
        }),
      });
      if (!response.ok) throw Error(String(response.status));
      const { feedback } = await response.json();
      setNotice(
        "SIMULATION · 虚拟时钟 " +
          feedback.time_s.toFixed(2) +
          " s · " +
          feedback.state,
      );
    } catch {
      setNotice("未应用：请确认活动实验正在运行、设备授权及输入时效。");
    } finally {
      setPending(false);
    }
  }

  return (
    <section className="panel research controller-inspector">
      <div className="section-title">
        <h2>Controller Inspector</h2>
        <span className="chip">本地输入 · SIMULATION</span>
      </div>
      <div className="research-actions">
        <label>
          输入来源{" "}
          <select
            value={source}
            onChange={(e) => {
              setSource(e.target.value as Source);
              setCentre(undefined);
              setNotice("");
            }}
          >
            <option value="gamepad">浏览器 Gamepad</option>
            <option value="mock">Mock 输入</option>
            <option value="recorded">历史输入</option>
          </select>
        </label>
        {source === "gamepad" && pads.length > 0 && (
          <label>
            连接设备{" "}
            <select
              value={index ?? pads[0].index}
              onChange={(e) => {
                setIndex(Number(e.target.value));
                setCentre(undefined);
              }}
            >
              {index !== undefined && !pads.some((p) => p.index === index) && (
                <option value={index}>已断开设备</option>
              )}
              {pads.map((pad) => (
                <option key={pad.index} value={pad.index}>
                  {pad.id || "输入设备"}
                </option>
              ))}
            </select>
          </label>
        )}
        {source === "mock" && (
          <button onClick={() => setMockConnected(!mockConnected)}>
            {mockConnected ? "断开模拟设备" : "重连模拟设备"}
          </button>
        )}
        {source === "recorded" && (
          <>
            <label>
              历史输入 JSON{" "}
              <input
                type="file"
                accept=".json,application/json"
                onChange={load}
              />
            </label>
            {selected && (
              <label>
                历史样本{" "}
                <input
                  type="range"
                  min={0}
                  max={rows.length - 1}
                  value={recordAt}
                  onChange={(e) => setRecordAt(Number(e.target.value))}
                />
              </label>
            )}
          </>
        )}
        {source !== "recorded" && (
          <button
            disabled={!selected}
            onClick={() => selected && setCentre([...selected.axes])}
          >
            记录中位
          </button>
        )}
      </div>
      <p role="status" aria-label="输入设备状态">
        {state} · {selected?.id ?? "无设备"} ·{" "}
        {centre ? "已记录中位" : "未校准"}
      </p>
      {selected && (
        <>
          <p>
            样本 UTC <time>{selected.at}</time>
          </p>
          <div className="controller-grid" aria-label="轴输入">
            {selected.axes.map((axis, i) => (
              <label key={i}>
                轴 {i + 1}{" "}
                <output>
                  {axis.toFixed(3)}
                  {centre && centre[i] !== undefined
                    ? " · 偏移 " + (axis - centre[i]).toFixed(3)
                    : ""}
                </output>
                {source === "mock" ? (
                  <input
                    aria-label={"模拟轴 " + (i + 1)}
                    type="range"
                    min="-1"
                    max="1"
                    step="0.01"
                    value={axis}
                    onChange={(e) => {
                      const value = Number(e.target.value);
                      setMock((current) => ({
                        ...current,
                        at: new Date().toISOString(),
                        axes: current.axes.map((old, j) =>
                          j === i ? value : old,
                        ),
                      }));
                    }}
                  />
                ) : (
                  <meter min={-1} max={1} value={axis} />
                )}
              </label>
            ))}
          </div>
          <div className="controller-buttons" aria-label="按钮状态">
            {selected.buttons.map((pressed, i) =>
              source === "mock" ? (
                <button
                  key={i}
                  aria-pressed={pressed}
                  onClick={() =>
                    setMock((current) => ({
                      ...current,
                      at: new Date().toISOString(),
                      buttons: current.buttons.map((old, j) =>
                        j === i ? !old : old,
                      ),
                    }))
                  }
                >
                  按钮 {i + 1}
                </button>
              ) : (
                <span key={i} className={pressed ? "on" : undefined}>
                  按钮 {i + 1} {pressed ? "按下" : "释放"}
                </span>
              ),
            )}
          </div>
        </>
      )}
      {operator && source !== "recorded" && (
        <fieldset className="controller-operation">
          <legend>Python 实验室单步 · 0.25 s</legend>
          <div className="research-actions">
            <label>
              活动实验{" "}
              <select
                value={experiment}
                onChange={(e) => setExperiment(e.target.value)}
              >
                <option value="">选择正在运行的实验</option>
                {experiments
                  .filter((item) => item.state === "running")
                  .map((item) => (
                    <option value={item.experiment_id} key={item.experiment_id}>
                      {item.name}
                    </option>
                  ))}
              </select>
            </label>
            <button onClick={() => void refreshExperiments()}>刷新实验</button>
            <label>
              授权虚拟设备{" "}
              <select
                value={device}
                onChange={(e) => setDevice(e.target.value)}
              >
                <option value="">选择设备</option>
                {operator.devices.map((id) => (
                  <option key={id}>{id}</option>
                ))}
              </select>
            </label>
            <button
              disabled={!experiment || !device || pending || !selected}
              onClick={() => void step()}
            >
              记录输入并单步
            </button>
          </div>
        </fieldset>
      )}
      {notice && <p aria-live="polite">{notice}</p>}
    </section>
  );
}
