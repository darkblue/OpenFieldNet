import { useMemo, useState } from "react";
import {
  axisLabel,
  buttonLabel,
  type TimedControllerSample,
} from "./controller";
import { Plot } from "./OfflineReview";

const axisDomain = [-1, 1] as const;
const buttonDomain = [0, 1] as const;

export function ControllerTrace({
  samples,
  cursor,
  origin,
  clock,
}: {
  samples: TimedControllerSample[];
  cursor?: number;
  origin: number;
  clock: string;
}) {
  const [device, setDevice] = useState("");
  const [selectedChannel, setSelectedChannel] = useState("");
  const devices = useMemo(
    () => [
      ...new Map(samples.map(({ sample }) => [sample.key, sample])).values(),
    ],
    [samples],
  );
  const current = devices.find((sample) => sample.key === device) ?? devices[0];
  const rows = samples.filter(({ sample }) => sample.key === current?.key);
  const channels = current
    ? [
        ...current.axes.map((_, index) => ({
          key: "axis-" + index,
          name: axisLabel(current.mapping, index) + " · 原始轴",
          get: ({ sample }: TimedControllerSample) => sample.axes[index],
        })),
        ...current.buttons.flatMap((_, index) => {
          const name = buttonLabel(current.mapping, index);
          return [
            {
              key: "button-" + index,
              name: name + " · 按下状态",
              get: ({ sample }: TimedControllerSample) =>
                sample.buttons[index]
                  ? Number(sample.buttons[index].pressed)
                  : undefined,
            },
            ...(rows.some(
              ({ sample }) => sample.buttons[index]?.value !== undefined,
            )
              ? [
                  {
                    key: "amplitude-" + index,
                    name: name + " · 模拟幅值",
                    get: ({ sample }: TimedControllerSample) =>
                      sample.buttons[index]?.value,
                  },
                ]
              : []),
          ];
        }),
      ]
    : [];
  const channel =
    channels.find(({ key }) => key === selectedChannel) ?? channels[0];
  const points = rows.flatMap((row): [number, number][] => {
    const value = channel?.get(row);
    return value === undefined ? [] : [[row.seconds - origin, value]];
  });
  const last = [...rows]
    .reverse()
    .find((row) => cursor !== undefined && row.seconds <= cursor);

  if (!current) return null;
  return (
    <div className="controller-trace">
      <div className="research-actions">
        <label>
          历史连接{" "}
          <select
            value={current.key}
            onChange={(e) => {
              setDevice(e.target.value);
              setSelectedChannel("");
            }}
          >
            {devices.map((sample, index) => (
              <option value={sample.key} key={sample.key}>
                {sample.name} · {sample.origin ?? "来源未记录"} · {index + 1}
              </option>
            ))}
          </select>
        </label>
        <label>
          历史输入通道{" "}
          <select
            value={channel?.key ?? ""}
            disabled={!channels.length}
            onChange={(e) => setSelectedChannel(e.target.value)}
          >
            {channels.map(({ key, name }) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p>
        {clock} · {rows.length} 条记录{" "}
        {last && (
          <>
            · 原始观测 UTC <time>{last.sample.observedAt}</time>
          </>
        )}
      </p>
      {points.length > 0 ? (
        <Plot
          points={points}
          label="历史输入曲线"
          valueRange={
            channel?.key.startsWith("axis-") ? axisDomain : buttonDomain
          }
          cursor={cursor === undefined ? undefined : cursor - origin}
        />
      ) : (
        <p>该连接没有可绘制的输入通道。</p>
      )}
    </div>
  );
}
