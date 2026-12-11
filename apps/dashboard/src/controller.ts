export type InputMapping = "standard" | "generic" | "unknown";
export type ControlButton = { pressed: boolean; value?: number };
export type ControllerSample = {
  key: string;
  name: string;
  mapping: InputMapping;
  axes: number[];
  buttons: ControlButton[];
  observedAt: string;
  slot?: number;
  provider: "gamepad" | "mock" | "recorded";
  archivedCalibration?: { deadzone: number; axes: AxisRange[] };
  origin?: string;
};
export type ControllerReading = {
  status: "ready" | "unsupported" | "unavailable";
  samples: ControllerSample[];
};
export interface ControllerProvider {
  read(): ControllerReading;
}

const standardAxes = ["左摇杆 X", "左摇杆 Y", "右摇杆 X", "右摇杆 Y"];
const standardButtons = [
  "A · 下",
  "B · 右",
  "X · 左",
  "Y · 上",
  "LB · 左肩键",
  "RB · 右肩键",
  "LT · 左扳机",
  "RT · 右扳机",
  "视图",
  "菜单",
  "左摇杆按键",
  "右摇杆按键",
  "方向键上",
  "方向键下",
  "方向键左",
  "方向键右",
  "主键",
];
// The browser's W3C standard mapping, independent of the controller brand.
export const standardSticks = [
  { name: "左摇杆", x: 0, y: 1 },
  { name: "右摇杆", x: 2, y: 3 },
] as const;
export const standardTriggers = [6, 7] as const;

export function mappingLabel(mapping: InputMapping) {
  if (mapping === "standard") return "标准映射";
  return mapping === "generic" ? "非标准映射" : "映射未记录";
}

export function axisLabel(mapping: InputMapping, index: number) {
  return (mapping === "standard" && standardAxes[index]) || "轴 " + (index + 1);
}

export function buttonLabel(mapping: InputMapping, index: number) {
  return (
    (mapping === "standard" && standardButtons[index]) || "按钮 " + (index + 1)
  );
}

function newConnection() {
  return (
    crypto.randomUUID?.() ??
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
      byte.toString(16).padStart(2, "0"),
    ).join("")
  );
}

export const nowUTC = () => new Date().toISOString();

export class BrowserControllerProvider implements ControllerProvider {
  private readonly slots = new Map<number, { profile: string; key: string }>();

  retire(slot?: number) {
    if (slot === undefined) this.slots.clear();
    else this.slots.delete(slot);
  }

  read(): ControllerReading {
    if (typeof navigator.getGamepads !== "function")
      return { status: "unsupported", samples: [] };
    let detected: (Gamepad | null)[];
    try {
      detected = Array.from(navigator.getGamepads());
    } catch {
      this.retire();
      return { status: "unavailable", samples: [] };
    }
    const at = nowUTC();
    const samples = detected.flatMap((pad): ControllerSample[] => {
      if (!pad?.connected) return [];
      const profile = JSON.stringify([
        pad.id,
        pad.mapping,
        pad.axes.length,
        pad.buttons.length,
      ]);
      let identity = this.slots.get(pad.index);
      if (identity?.profile !== profile) {
        identity = { profile, key: newConnection() };
        this.slots.set(pad.index, identity);
      }
      return [
        {
          key: identity.key,
          slot: pad.index,
          name: pad.id.trim().slice(0, 100) || "浏览器输入设备",
          mapping: pad.mapping === "standard" ? "standard" : "generic",
          axes: Array.from(pad.axes),
          buttons: Array.from(pad.buttons, ({ pressed, value }) => ({
            pressed,
            value,
          })),
          observedAt: at,
          provider: "gamepad",
        },
      ];
    });
    const activeSlots = new Set(samples.map((sample) => sample.slot));
    for (const slot of this.slots.keys()) {
      if (!activeSlots.has(slot)) this.retire(slot);
    }
    return { status: "ready", samples };
  }
}

export class MockControllerProvider implements ControllerProvider {
  connected = true;
  private key = newConnection();
  private axes = standardAxes.map(() => 0);
  private buttons = standardButtons.map(() => ({ pressed: false, value: 0 }));

  setConnected(connected: boolean) {
    if (connected && !this.connected) this.key = newConnection();
    this.connected = connected;
  }

  setAxis(index: number, value: number) {
    this.axes[index] = value;
  }

  setButton(index: number, value: number) {
    this.buttons[index] = { pressed: value >= 0.5, value };
  }

  read(): ControllerReading {
    return {
      status: "ready",
      samples: this.connected
        ? [
            {
              key: this.key,
              name: "本地模拟手柄",
              mapping: "standard",
              axes: [...this.axes],
              buttons: [...this.buttons],
              observedAt: nowUTC(),
              provider: "mock",
            },
          ]
        : [],
    };
  }
}

export type TimedControllerSample = {
  sample: ControllerSample;
  seconds: number;
};

export function within(
  value: unknown,
  low: number,
  high: number,
): value is number {
  return (
    typeof value === "number" &&
    Number.isFinite(value) &&
    value >= low &&
    value <= high
  );
}

export function recordedSample(value: unknown): ControllerSample | undefined {
  if (!value || typeof value !== "object") return;
  const row = value as Record<string, unknown>;
  const observedAt = row.observed_at ?? row.at;
  if (
    typeof observedAt !== "string" ||
    !Number.isFinite(Date.parse(observedAt)) ||
    !Array.isArray(row.axes) ||
    row.axes.length > 16 ||
    !row.axes.every((axis) => within(axis, -1, 1)) ||
    !Array.isArray(row.buttons) ||
    row.buttons.length > 32 ||
    !row.buttons.every((pressed) => typeof pressed === "boolean")
  )
    return;
  const evidence = row.input as Record<string, unknown> | undefined;
  const values = evidence?.button_values;
  if (
    values !== undefined &&
    (!Array.isArray(values) ||
      values.length !== row.buttons.length ||
      !values.every((amplitude) => within(amplitude, 0, 1)))
  )
    return;
  const recordedName = row.controller ?? row.id;
  const name =
    typeof recordedName === "string" ? recordedName.slice(0, 100) : "历史输入";
  const origin =
    row.source === "gamepad" || row.source === "mock" ? row.source : undefined;
  const mapping = evidence?.mapping;
  const calibration =
    evidence?.calibration as ControllerSample["archivedCalibration"];
  const archivedCalibration =
    calibration &&
    within(calibration.deadzone, 0, 0.3) &&
    Array.isArray(calibration.axes) &&
    calibration.axes.length === row.axes.length &&
    calibration.axes.every(
      (range) =>
        range &&
        within(range.minimum, -1, 1) &&
        within(range.maximum, -1, 1) &&
        within(range.center, range.minimum, range.maximum),
    )
      ? calibration
      : undefined;
  const device =
    typeof row.device_id === "string" ? row.device_id.slice(0, 48) : "";
  return {
    key:
      typeof evidence?.connection_id === "string" &&
      /^[a-zA-Z0-9_-]{1,64}$/.test(evidence.connection_id)
        ? evidence.connection_id
        : JSON.stringify([device, origin ?? "", name]),
    name,
    mapping:
      mapping === "standard" || mapping === "generic" ? mapping : "unknown",
    axes: row.axes,
    buttons: row.buttons.map((pressed, index) => ({
      pressed,
      value: Array.isArray(values) ? values[index] : undefined,
    })),
    observedAt,
    provider: "recorded",
    origin,
    archivedCalibration,
  };
}

export class RecordedControllerProvider implements ControllerProvider {
  readonly history: TimedControllerSample[];
  index = 0;

  constructor(text: string) {
    const document = JSON.parse(text);
    const rows = Array.isArray(document)
      ? document
      : document?.controller_inputs;
    if (!Array.isArray(rows) || !rows.length || rows.length > 2048)
      throw Error("Invalid recording");
    this.history = rows
      .map((row) => {
        const sample = recordedSample(row);
        if (!sample) throw Error("Invalid input sample");
        return { sample, seconds: Date.parse(sample.observedAt) / 1000 };
      })
      .sort((a, b) => a.seconds - b.seconds);
  }

  read(): ControllerReading {
    const entry = this.history[this.index];
    return { status: "ready", samples: entry ? [entry.sample] : [] };
  }
}

export type AxisRange = { center: number; minimum: number; maximum: number };
export type Calibration = { key: string; axes: AxisRange[]; finished: boolean };
export const usableRange = ({ center, minimum, maximum }: AxisRange) =>
  center - minimum >= 0.4 && maximum - center >= 0.4;

export function extendRange(
  calibration: Calibration,
  axes: number[],
): Calibration {
  return {
    ...calibration,
    axes: calibration.axes.map((range, index) => {
      const value = axes[index];
      if (!within(value, -1, 1)) return range;
      return {
        ...range,
        minimum: Math.min(range.minimum, value),
        maximum: Math.max(range.maximum, value),
      };
    }),
  };
}

export function calibratedAxis(
  value: number,
  range: AxisRange,
  deadzone: number,
) {
  if (!within(value, -1, 1)) return undefined;
  const offset = value - range.center;
  if (!usableRange(range)) return undefined;
  const excursion =
    offset >= 0 ? range.maximum - range.center : range.center - range.minimum;
  const magnitude = Math.min(1, Math.abs(offset) / excursion);
  return magnitude <= deadzone
    ? 0
    : (Math.sign(offset) * (magnitude - deadzone)) / (1 - deadzone);
}
