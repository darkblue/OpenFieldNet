import { test, expect, type WebSocketRoute } from "@playwright/test";

test("authenticated live map shows aircraft and moving and fixed stations", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_VIEWER_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await expect(page.locator(".topstatus")).toContainText("实时连接");
  await expect(page.locator(".pin.aircraft")).toHaveCount(3);
  await expect(page.locator(".pin.fixed_station")).toHaveCount(2);
  await expect(page.locator(".pin.mobile_station")).toHaveCount(1);
  await page
    .locator(".device")
    .filter({ hasText: "station-mobile-01" })
    .click();
  await expect(page.locator(".detail")).toContainText("模拟站点自身");
  const first = await page.locator(".stamp").innerText();
  await expect(page.locator(".stamp")).not.toHaveText(first);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
});

test("center disconnect ages existing readings and reconnect restores fresh snapshots", async ({
  page,
  context,
}) => {
  let current: WebSocketRoute | undefined;
  let interrupted = false;
  await page.routeWebSocket("**/api/v1/live", (socket) => {
    if (interrupted) {
      socket.close();
      return;
    }
    current = socket;
    socket.connectToServer();
  });
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_VIEWER_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await expect(page.locator(".device")).toHaveCount(6);
  await context.setOffline(true);
  interrupted = true;
  current?.close();
  await expect(page.locator(".device").filter({ hasText: "陈旧" })).toHaveCount(
    6,
    { timeout: 15000 },
  );
  interrupted = false;
  await context.setOffline(false);
  await expect(page.locator(".device .fresh")).toHaveCount(6, {
    timeout: 15000,
  });
});

test("operator exercises a virtual link outage and explicitly resumes the selected patrol", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_OPERATOR_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page.locator(".device").filter({ hasText: "sim-03" }).click();
  const console = page.getByRole("region", { name: "模拟巡视操作" });
  const submit = console.getByRole("button", { name: "执行模拟操作" });
  const status = console.getByTestId("patrol-status");
  await expect(submit).toBeEnabled();
  async function apply(action: string, label: string) {
    await console.getByLabel("模拟操作", { exact: true }).selectOption(action);
    const response = page.waitForResponse(
      (r) =>
        r.url().endsWith("/simulation/requests") &&
        r.request().method() === "POST",
    );
    await submit.click();
    const body = await (await response).json();
    expect(body.outcome).toBe("pending");
    await expect(
      console
        .locator(".sim-audit li")
        .filter({ hasText: body.request_id.slice(0, 8) })
        .first(),
    ).toContainText(label + " · 已确认", { timeout: 10000 });
  }
  if (await console.locator(".sim-alert").count())
    await apply("clear_fault", "解除告警并保持暂停");
  await apply("inspection", "慢速观察");
  await expect(status).toContainText("慢速观察");
  await apply("link_outage", "链路中断 8 秒");
  await expect(
    page.locator(".device").filter({ hasText: "sim-03" }),
  ).toContainText("陈旧", { timeout: 8500 });
  await expect(
    page.locator(".device").filter({ hasText: "sim-01" }),
  ).toContainText("新鲜");
  await expect(console.locator(".sim-alert")).toContainText("通信路径中断", {
    timeout: 10000,
  });
  await expect(status).toContainText("已暂停");
  await apply("clear_fault", "解除告警并保持暂停");
  await expect(status).toContainText("已暂停");
  await apply("survey", "常速巡视");
  await apply("start", "启动 / 恢复巡视");
  await expect(status).toContainText("巡视中");
});

test("position and clock fixtures stop motion and expose uncertain telemetry", async ({
  request,
}) => {
  await request.post("/api/v1/session", {
    data: { token: process.env.OFN_OPERATOR_TOKEN },
  });
  async function snapshot() {
    return (await request.get("/api/v1/state")).json();
  }
  async function apply(action: string) {
    const data = await snapshot();
    const cmd = {
      action,
      device_id: "sim-02",
      epoch: data.simulation.devices["sim-02"].epoch,
      request_id: crypto.randomUUID(),
      expires_at: new Date(Date.parse(data.server_time) + 9000).toISOString(),
    };
    const result = await request.post("/api/v1/simulation/requests", {
      data: cmd,
    });
    expect(result.ok()).toBeTruthy();
    await expect
      .poll(
        async () =>
          (
            await (
              await request.get("/api/v1/simulation/requests/" + cmd.request_id)
            ).json()
          ).outcome,
      )
      .toBe("applied");
    const duplicate = await request.post("/api/v1/simulation/requests", {
      data: cmd,
    });
    expect((await duplicate.json()).outcome).toBe("applied");
  }
  const initial = (await snapshot()).simulation.devices["sim-02"];
  if (initial.fault) await apply("clear_fault");
  for (const fault of [
    "position_jump",
    "time_discontinuity",
    "missing_position",
  ]) {
    await apply(fault);
    await expect
      .poll(async () => {
        const data = await snapshot(),
          state = data.simulation.devices["sim-02"];
        const event = data.devices.find(
          (d: { device_id: string }) => d.device_id === "sim-02",
        );
        return (
          state.phase === "paused" &&
          state.fault === fault &&
          event.speed_mps === 0 &&
          (fault === "time_discontinuity"
            ? event.clock_quality === "unknown"
            : fault === "missing_position"
              ? event.position === null && !event.position_valid
              : event.position !== null && !event.position_valid)
        );
      })
      .toBeTruthy();
    await apply("clear_fault");
  }
  await apply("end");
  await apply("start");
});

test("research interfaces preserve evidence and run a synthetic experiment", async ({
  page,
  request,
}) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_OPERATOR_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await expect(page.getByLabel("导航完整性")).toBeVisible();
  await expect(page.locator("video")).toHaveAttribute(
    "src",
    "/fixtures/synthetic-video.webm",
  );

  const nav = page.getByRole("navigation", { name: "工作区页面" });
  await nav.getByRole("button", { name: "Terrain" }).click();
  await expect(
    page.getByRole("heading", { name: "合成地形与路线剖面" }),
  ).toBeVisible();
  await expect(page.getByText("地形净空不足", { exact: false })).toBeVisible();

  await nav.getByRole("button", { name: "Event Replay" }).click();
  await expect(
    page.getByText("synthetic_telemetry_reception", { exact: false }).first(),
  ).toBeVisible();
  await nav.getByRole("button", { name: "Simulation Lab" }).click();
  await page.getByRole("button", { name: "重置", exact: true }).click();
  await page.getByRole("button", { name: "启动 / 恢复", exact: true }).click();
  await page.getByRole("button", { name: "推进至结束", exact: true }).click();
  await expect(page.getByText("模拟时间 20 s", { exact: false })).toBeVisible();

  await request.post("/api/v1/session", {
    data: { token: process.env.OFN_OPERATOR_TOKEN },
  });
  const r = await request.post("/api/v1/observations", {
    data: {
      station_id: "station-fixed-01",
      device_id: "sim-01",
      note: "Synthetic review fixture",
    },
  });
  expect(r.ok()).toBeTruthy();
  expect((await r.json()).source).toBe("manual");
  const now = new Date();
  const earlier = new Date(now.getTime() - 2000);
  const video = await request.get("/api/v1/video/alignment", {
    params: {
      frame_at: now.toISOString(),
      telemetry_at: earlier.toISOString(),
    },
  });
  expect((await video.json()).state).toBe("MISALIGNED");
});

test("experiment archive exports evidence without exposing truth in Operations", async ({
  request,
}) => {
  const signed = await request.post("/api/v1/session", {
    data: { token: process.env.OFN_OPERATOR_TOKEN },
  });
  expect(signed.ok()).toBeTruthy();
  const load = await request.get("/api/v1/lab/fixtures");
  const fixtures = (await load.json()).fixtures;
  expect(fixtures).toHaveLength(12);
  const selected = fixtures.find(
    (x: { scenario_id: string }) => x.scenario_id === "S08",
  );
  const created = await request.post("/api/v1/lab/load", { data: selected });
  expect(created.ok()).toBeTruthy();
  const { experiment_id: id } = await created.json();
  expect(
    (await request.post("/api/v1/lab/start", { data: {} })).ok(),
  ).toBeTruthy();
  expect(
    (
      await request.post("/api/v1/lab/advance", { data: { target_s: 12 } })
    ).ok(),
  ).toBeTruthy();
  const report = await (
    await request.get("/api/v1/lab/experiments/" + id)
  ).json();
  expect(report.world.ground_truth).toHaveLength(3);
  expect(report.navigation["aircraft-one"].tp).toBeGreaterThan(0);
  const csv = await request.get("/api/v1/lab/experiments/" + id + "/csv");
  expect(await csv.text()).toContain("delay_p95_ms");
  expect(
    JSON.stringify(await (await request.get("/api/v1/state")).json()),
  ).not.toContain("ground_truth");
  const cloned = await request.post("/api/v1/lab/duplicate", {
    data: { experiment_id: id },
  });
  const copy = await cloned.json();
  expect(copy.experiment_id).not.toBe(id);
  expect(copy.simulation_time_s).toBe(0);
  const sources = await (await request.get("/api/v1/video/sources")).json();
  const mark = await request.post("/api/v1/video/landmarks", {
    data: {
      source_id: sources.sources[0].source_id,
      device_id: "sim-01",
      frame_at: new Date().toISOString(),
      seconds_in_clip: 2,
      note: "synthetic sample mark",
    },
  });
  expect((await mark.json()).provenance).toBe("manual_video_observation");
  const profile = await request.post("/api/v1/terrain/compare", {
    data: {
      candidates: [
        {
          name: "synthetic candidate",
          horizontal_crs: "synthetic-local-xy",
          vertical_datum: "unknown-datum",
          position_quality: "known_simulated",
          route: [
            { x_m: 100, y_m: 200, altitude_m: 120 },
            { x_m: 400, y_m: 500, altitude_m: 120 },
          ],
        },
      ],
    },
  });
  const evaluated = await profile.json();
  expect(evaluated.candidates[0].reasons).toContain("vertical_datum_mismatch");
});

test("telemetry and a simulated operation survive concurrent HTTP video reads", async ({
  request,
}) => {
  expect(
    (
      await request.post("/api/v1/session", {
        data: { token: process.env.OFN_OPERATOR_TOKEN },
      })
    ).ok(),
  ).toBeTruthy();
  const initial = await (await request.get("/api/v1/state")).json();
  const node = "sim-03",
    sequence = initial.devices.find(
      (d: { device_id: string }) => d.device_id === node,
    ).sequence;
  const epoch = initial.simulation.devices[node].epoch;
  const command = {
    action: "inspection",
    device_id: node,
    epoch,
    request_id: crypto.randomUUID(),
    expires_at: new Date(Date.parse(initial.server_time) + 9000).toISOString(),
  };
  const start = performance.now();
  const streams = Promise.all(
    Array.from({ length: 12 }, () =>
      request.get("/fixtures/synthetic-video.webm", {
        headers: { Range: "bytes=0-16383" },
      }),
    ),
  );
  const submitted = await request.post("/api/v1/simulation/requests", {
    data: command,
  });
  expect((await submitted.json()).outcome).toBe("pending");
  await expect
    .poll(async () => {
      const r = await request.get(
        "/api/v1/simulation/requests/" + command.request_id,
      );
      return (await r.json()).outcome;
    })
    .toBe("applied");
  const responseMs = performance.now() - start;
  const media = await streams;
  expect(media.every((r) => r.status() === 206)).toBeTruthy();
  await expect
    .poll(async () => {
      const current = await (await request.get("/api/v1/state")).json();
      return current.devices.find(
        (d: { device_id: string }) => d.device_id === node,
      ).sequence;
    })
    .toBeGreaterThan(sequence);
  console.log(
    JSON.stringify({
      workload: "12 concurrent WebM range reads",
      operation_response_ms: Math.round(responseMs),
      video_requests: media.length,
    }),
  );
});

test("MAVLink Inspector separates the inactive capture and archive views", async ({
  page,
}) => {
  const viewer = process.env.OFN_VIEWER_TOKEN;
  if (!viewer) throw new Error("Missing viewer token");
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(viewer);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page.getByRole("button", { name: "MAVLink Inspector" }).click();
  await expect(page.getByText(/SITL 未启用/)).toBeVisible();
  await page.getByRole("button", { name: "历史回放" }).click();
  await expect(page.getByText("暂无已记录的 MAVLink 报文。")).toBeVisible();
});

test("Protocol Lab shows archived Zenoh data and Network shows actual intake", async ({
  page,
}) => {
  const viewer = process.env.OFN_VIEWER_TOKEN;
  if (!viewer) throw new Error("Missing viewer token");
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(viewer);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page.getByRole("button", { name: "Protocol Lab" }).click();
  const lab = page.getByRole("region", { name: "Protocol Lab" });
  await expect(lab.getByRole("cell", { name: "zenoh-binary" })).toBeVisible();
  await lab.getByLabel("输入记录").selectOption("historical");
  await expect(
    lab.getByRole("cell", { name: "40 / 40" }).first(),
  ).toBeVisible();
  await page.getByRole("button", { name: "Network", exact: true }).click();
  const topology = page.getByRole("region", { name: "网络拓扑" });
  await expect(topology.getByText(/订阅已确认/)).toBeVisible();
  await expect(
    topology.getByRole("cell", { name: "station-fixed-01" }),
  ).toBeVisible();
});
