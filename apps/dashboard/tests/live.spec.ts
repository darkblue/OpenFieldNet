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
