import { type ChangeEvent, useEffect, useRef, useState } from "react";
import { ControllerTrace } from "./ControllerTrace";
import type { Snapshot } from "./feed";
import {
  axisLabel,
  BrowserControllerProvider,
  buttonLabel,
  calibratedAxis,
  type Calibration,
  type ControllerReading,
  type ControllerSample,
  extendRange,
  mappingLabel,
  MockControllerProvider,
  RecordedControllerProvider,
  standardSticks,
  standardTriggers,
  usableRange,
  within,
} from "./controller";

type Source = ControllerSample["provider"];
type Experiment = { experiment_id: string; name: string; state: string };
const paused: ControllerReading = { status: "ready", samples: [] };
const readingText = (value: number | undefined) =>
  value !== undefined && Number.isFinite(value) ? value.toFixed(3) : "不可用";

function StandardControls({
  sample,
  mock,
  onButton,
}: {
  sample: ControllerSample;
  mock: boolean;
  onButton: (index: number, value: number) => void;
}) {
  return (
    <div className="controller-visuals" aria-label="标准手柄控件">
      {standardSticks.map(({ name, x, y }) => {
        const horizontal = sample.axes[x],
          vertical = sample.axes[y];
        return (
          <div className="controller-visual" key={name} aria-label={name}>
            <strong>{name}</strong>
            <div className="controller-stick" aria-hidden="true">
              {within(horizontal, -1, 1) && within(vertical, -1, 1) && (
                <span
                  style={{
                    left: 50 + 43 * horizontal + "%",
                    top: 50 + 43 * vertical + "%",
                  }}
                />
              )}
            </div>
            <output>
              X {readingText(horizontal)} · Y {readingText(vertical)}
            </output>
          </div>
        );
      })}
      {standardTriggers.map((index) => {
        const name = buttonLabel("standard", index);
        const value = sample.buttons[index]?.value;
        return (
          <div className="controller-visual" key={index} aria-label={name}>
            <strong>{name}</strong>
            <output>{readingText(value)}</output>
            {mock ? (
              <input
                type="range"
                aria-label={"模拟 " + name}
                min={0}
                max={1}
                step={0.01}
                value={value ?? 0}
                onChange={(e) => onButton(index, Number(e.target.value))}
              />
            ) : within(value, 0, 1) ? (
              <meter min={0} max={1} value={value} />
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

export function ControllerInspector({
  operator,
}: {
  operator: Snapshot["operator"];
}) {
  const [source, setSource] = useState<Source>("gamepad");
  const [browserProvider] = useState(() => new BrowserControllerProvider());
  const [mockProvider] = useState(() => new MockControllerProvider());
  const focus = useRef(document.hasFocus() && !document.hidden);
  const [focused, setFocused] = useState(focus.current);
  const [reading, setReading] = useState(paused);
  const [choice, setChoice] = useState<{ key: string; name: string }>();
  const [calibration, setCalibration] = useState<Calibration>();
  const [deadzone, setDeadzone] = useState(0.08);
  const [recorded, setRecorded] = useState<RecordedControllerProvider>();
  const [recordAt, setRecordAt] = useState(0);
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [experiment, setExperiment] = useState("");
  const [device, setDevice] = useState("");
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    const blur = () => {
      focus.current = false;
      setFocused(false);
      setReading(paused);
      setCalibration(undefined);
      browserProvider.retire();
    };
    const sync = () => {
      if (document.hasFocus() && !document.hidden) {
        focus.current = true;
        setFocused(true);
      } else blur();
    };
    window.addEventListener("focus", sync);
    window.addEventListener("blur", blur);
    document.addEventListener("visibilitychange", sync);
    return () => {
      window.removeEventListener("focus", sync);
      window.removeEventListener("blur", blur);
      document.removeEventListener("visibilitychange", sync);
    };
  }, [browserProvider]);

  useEffect(() => {
    if (!focused || source === "recorded") return;
    const read = () => {
      if (focus.current)
        setReading(
          (source === "gamepad" ? browserProvider : mockProvider).read(),
        );
    };
    read();
    if (source === "mock" || typeof navigator.getGamepads !== "function")
      return;
    const change = (event: GamepadEvent) => {
      browserProvider.retire(event.gamepad.index);
      read();
    };
    const timer = window.setInterval(read, 100);
    window.addEventListener("gamepadconnected", change);
    window.addEventListener("gamepaddisconnected", change);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("gamepadconnected", change);
      window.removeEventListener("gamepaddisconnected", change);
    };
  }, [browserProvider, focused, mockProvider, source]);

  const samples = focused
    ? reading.samples.filter((sample) => sample.provider === source)
    : [];
  const selected =
    source === "recorded"
      ? recorded?.read().samples[0]
      : source === "gamepad" && choice
        ? samples.find((sample) => sample.key === choice.key)
        : samples[0];
  const selectedCalibration =
    calibration?.key === selected?.key ? calibration : undefined;

  useEffect(() => {
    if (source === "recorded") return;
    setCalibration((current) => {
      if (!current || !selected || current.key !== selected.key)
        return undefined;
      return current.finished ? current : extendRange(current, selected.axes);
    });
  }, [selected, source]);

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

  const state =
    source === "recorded"
      ? selected
        ? "历史样本"
        : "等待导入"
      : !focused
        ? "输入采样暂停 · 窗口失焦"
        : reading.status === "unsupported"
          ? "浏览器不支持 Gamepad API"
          : reading.status === "unavailable"
            ? "浏览器暂无法读取输入设备"
            : selected
              ? "已连接"
              : "未连接";
  const validAxes = !!selected?.axes.every((axis) => within(axis, -1, 1));
  const channelLimits =
    !!selected && selected.axes.length <= 16 && selected.buttons.length <= 32;
  const validLive =
    validAxes &&
    channelLimits &&
    !!selected?.buttons.every(({ value }) => within(value, 0, 1));
  const rangeCount = selectedCalibration?.axes.filter(usableRange).length ?? 0;

  function refreshMock(change: () => void) {
    change();
    if (focus.current) setReading(mockProvider.read());
  }

  async function load(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    try {
      if (!file || file.size > 1024 * 1024) throw Error();
      setRecorded(new RecordedControllerProvider(await file.text()));
      setRecordAt(0);
      setNotice("");
    } catch {
      setRecorded(undefined);
      setNotice("无法读取历史输入文件。");
    }
  }

  async function step() {
    if (
      !operator ||
      !selected ||
      !focus.current ||
      document.hidden ||
      !document.hasFocus() ||
      source === "recorded" ||
      !experiment ||
      !device ||
      pending
    )
      return;
    const provider = source === "gamepad" ? browserProvider : mockProvider;
    const latest = provider.read();
    const fresh = latest.samples.find((sample) => sample.key === selected.key);
    if (!fresh) {
      setReading(latest);
      return setNotice("所选输入连接已断开，请检查设备。");
    }
    const amplitudes = fresh.buttons.map(({ value }) => value);
    if (
      fresh.axes.length > 16 ||
      amplitudes.length > 32 ||
      !fresh.axes.every((axis) => within(axis, -1, 1)) ||
      !amplitudes.every((value) => within(value, 0, 1))
    )
      return setNotice("输入样本超出允许范围。");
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
          controller: fresh.name,
          axes: fresh.axes,
          buttons: fresh.buttons.map(({ pressed }) => pressed),
          input: {
            connection_id: fresh.key,
            mapping: fresh.mapping,
            button_values: amplitudes,
            calibration: selectedCalibration?.finished
              ? { deadzone, axes: selectedCalibration.axes }
              : undefined,
          },
          observed_at: fresh.observedAt,
          expires_at: new Date(Date.now() + 5000).toISOString(),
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
      setNotice("未应用。请确认活动实验、虚拟设备授权及输入时效。");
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
              browserProvider.retire();
              setChoice(undefined);
              setReading(paused);
              setCalibration(undefined);
              setNotice("");
            }}
          >
            <option value="gamepad">浏览器 Gamepad</option>
            <option value="mock">Mock 输入</option>
            <option value="recorded">历史输入</option>
          </select>
        </label>
        {source === "mock" && (
          <button
            onClick={() =>
              refreshMock(() =>
                mockProvider.setConnected(!mockProvider.connected),
              )
            }
          >
            {mockProvider.connected ? "断开模拟设备" : "重连模拟设备"}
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
            {recorded && (
              <label>
                历史样本{" "}
                <input
                  type="range"
                  min={0}
                  max={recorded.history.length - 1}
                  value={recordAt}
                  onChange={(e) => {
                    recorded.index = Number(e.target.value);
                    setRecordAt(recorded.index);
                  }}
                />
              </label>
            )}
          </>
        )}
      </div>

      {source === "gamepad" && focused && (
        <div className="controller-devices" aria-label="已检测输入设备">
          <p>{samples.length} 个已连接设备</p>
          {samples.length > 0 && (
            <label>
              连接设备{" "}
              <select
                aria-label="连接设备"
                value={selected?.key ?? ""}
                onChange={(e) => {
                  const option = samples.find(
                    ({ key }) => key === e.target.value,
                  );
                  if (option) setChoice({ key: option.key, name: option.name });
                  setCalibration(undefined);
                }}
              >
                {!selected && <option value="">重新选择设备</option>}
                {samples.map((sample) => (
                  <option key={sample.key} value={sample.key}>
                    {sample.name} · 槽位 {sample.slot} ·{" "}
                    {mappingLabel(sample.mapping)}
                  </option>
                ))}
              </select>
            </label>
          )}
          {samples.length > 0 && (
            <ul>
              {samples.map((sample) => (
                <li key={sample.key}>
                  {sample.name} · {mappingLabel(sample.mapping)} ·{" "}
                  {sample.axes.length} 轴 / {sample.buttons.length} 按钮
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <p role="status" aria-label="输入设备状态">
        {state} ·{" "}
        {selected?.name ??
          (source === "gamepad" && choice ? choice.name : "无设备")}
        {selected && " · " + mappingLabel(selected.mapping)}
        {source !== "recorded" &&
          (selectedCalibration ? " · 已记录中位" : " · 未校准")}
      </p>
      {selected && (
        <>
          <p>
            样本 UTC <time>{selected.observedAt}</time>
          </p>
          {source !== "recorded" && (
            <div className="research-actions">
              <button
                disabled={!validAxes || !selected.axes.length}
                onClick={() =>
                  setCalibration({
                    key: selected.key,
                    axes: selected.axes.map((center) => ({
                      center,
                      minimum: center,
                      maximum: center,
                    })),
                    finished: false,
                  })
                }
              >
                记录中位
              </button>
              {selectedCalibration && !selectedCalibration.finished && (
                <button
                  onClick={() =>
                    setCalibration({ ...selectedCalibration, finished: true })
                  }
                >
                  结束范围检查
                </button>
              )}
              <label>
                死区比例{" "}
                <input
                  type="range"
                  min={0}
                  aria-label="死区比例"
                  max={0.3}
                  step={0.01}
                  value={deadzone}
                  onChange={(e) => setDeadzone(Number(e.target.value))}
                />{" "}
                <output>{Math.round(deadzone * 100)}%</output>
              </label>
              {selectedCalibration && (
                <span aria-label="校准结果">
                  {selectedCalibration.finished
                    ? rangeCount + " / " + selected.axes.length + " 轴范围通过"
                    : "将轴移到两端后回中"}
                </span>
              )}
            </div>
          )}
          {selected.archivedCalibration && (
            <p>
              历史校准 · 死区{" "}
              {Math.round(selected.archivedCalibration.deadzone * 100)}% ·{" "}
              {selected.archivedCalibration.axes.filter(usableRange).length}{" "}
              轴范围通过
            </p>
          )}
          {selected.mapping === "standard" && (
            <StandardControls
              sample={selected}
              mock={source === "mock"}
              onButton={(index, value) =>
                refreshMock(() => mockProvider.setButton(index, value))
              }
            />
          )}
          {selected.mapping === "generic" && (
            <p>按浏览器报告的通道编号显示。</p>
          )}
          {!channelLimits && (
            <p>当前连接超出单步归档上限。诊断数据仍可查看。</p>
          )}
          <div className="controller-grid" aria-label="轴输入">
            {selected.axes.map((axis, index) => {
              const range = selectedCalibration?.axes[index];
              const adjusted =
                range && selectedCalibration?.finished
                  ? calibratedAxis(axis, range, deadzone)
                  : undefined;
              return (
                <label key={index}>
                  {axisLabel(selected.mapping, index)}{" "}
                  <output>
                    {readingText(axis)}
                    {!within(axis, -1, 1) ? " · 输入超出范围" : ""}
                    {adjusted !== undefined
                      ? " · 校准值 " +
                        readingText(adjusted) +
                        (adjusted === 0 ? " · 死区内" : "")
                      : ""}
                  </output>
                  {source === "mock" ? (
                    <input
                      aria-label={"模拟轴 " + (index + 1)}
                      type="range"
                      min={-1}
                      max={1}
                      step={0.01}
                      value={axis}
                      onChange={(e) => {
                        const value = Number(e.target.value);
                        refreshMock(() => mockProvider.setAxis(index, value));
                      }}
                    />
                  ) : within(axis, -1, 1) ? (
                    <meter min={-1} max={1} value={axis} />
                  ) : null}
                  {range && (
                    <small>
                      中位 {readingText(range.center)} · 范围{" "}
                      {readingText(range.minimum)} 至{" "}
                      {readingText(range.maximum)}
                      {selectedCalibration?.finished && !usableRange(range)
                        ? " · 范围不足"
                        : ""}
                      {selectedCalibration?.finished &&
                      (axis < range.minimum || axis > range.maximum)
                        ? " · 超出已测范围"
                        : ""}
                    </small>
                  )}
                </label>
              );
            })}
          </div>
          <div className="controller-buttons" aria-label="按钮状态">
            {selected.buttons.map(({ pressed, value }, index) => {
              const name = buttonLabel(selected.mapping, index);
              return source === "mock" ? (
                <button
                  key={index}
                  aria-pressed={pressed}
                  onClick={() =>
                    refreshMock(() =>
                      mockProvider.setButton(index, pressed ? 0 : 1),
                    )
                  }
                >
                  {name}
                </button>
              ) : (
                <span key={index} className={pressed ? "on" : undefined}>
                  {name} {pressed ? "按下" : "释放"}{" "}
                  {value === undefined ? "" : readingText(value)}
                </span>
              );
            })}
          </div>
        </>
      )}
      {source === "recorded" && recorded && (
        <ControllerTrace
          samples={recorded.history}
          origin={recorded.history[0].seconds}
          cursor={recorded.history[recordAt]?.seconds}
          clock="浏览器观测时间 · 相对秒"
        />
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
              disabled={!experiment || !device || pending || !validLive}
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
