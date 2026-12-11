import { expect, test, type Page } from "@playwright/test";

async function enter(page: Page, operator = false) {
  await page.goto("/");
  const ready = page.getByRole("button", { name: "进入监测台" });
  if (
    !operator &&
    (await page
      .getByRole("button", { name: "Flight Review", exact: true })
      .isVisible())
  )
    return;
  await expect(ready).toBeVisible();
  await page
    .getByLabel("访问令牌")
    .fill(
      (operator
        ? process.env.OFN_OPERATOR_TOKEN
        : process.env.OFN_VIEWER_TOKEN)!,
    );
  await ready.click();
}

test("shared timeline links real video, map readout and station events", async ({
  page,
}) => {
  await enter(page);
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  await expect(page.getByLabel("历史二维轨迹")).toBeVisible();
  await expect(page.getByLabel("离地高度 AGL m")).toBeVisible();
  await expect(page.getByLabel("速度 m/s")).toBeVisible();
  await expect(page.getByLabel("播放时间")).toContainText("0.00 / 8.00");
  const video = page.getByLabel("历史录像", { exact: true });
  await expect(page.getByText(/录像可播放/)).toBeVisible();
  await page.getByLabel("跳转秒数").fill("4");
  await page.getByRole("button", { name: "跳转", exact: true }).click();
  await expect(page.getByLabel("播放时间")).toContainText("4.00 / 8.00");
  await expect
    .poll(() =>
      video.evaluate((node) => (node as HTMLVideoElement).currentTime),
    )
    .toBeCloseTo(4, 0);
  await expect(page.getByLabel("历史拓扑")).toContainText(
    "station-mobile-01 · join",
  );
  await page.getByRole("button", { name: "下一帧" }).click();
  await expect(page.getByLabel("播放时间")).toContainText("4.25 / 8.00");
  await page.getByLabel("倍速").selectOption("2");
  await page.getByRole("button", { name: "播放回放" }).click();
  await expect
    .poll(() =>
      video.evaluate((node) => (node as HTMLVideoElement).playbackRate),
    )
    .toBe(2);
  await page.getByRole("button", { name: "暂停回放" }).click();
  await expect
    .poll(() => video.evaluate((node) => (node as HTMLVideoElement).paused))
    .toBe(true);
  await page.getByRole("button", { name: /移动站确认观测/ }).click();
  await expect(page.getByLabel("播放时间")).toContainText("4.00 / 8.00");
});

test("a missing recording leaves the historical timeline usable", async ({
  page,
}) => {
  await page.route(
    "**/api/v1/review/recordings/synthetic-flight-demo/content",
    (route) => route.fulfill({ status: 404 }),
  );
  await enter(page);
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  await expect(page.getByText(/录像文件缺失/)).toBeVisible();
  await page.getByLabel("多数据源时间轴").focus();
  await page.keyboard.press("End");
  await expect(page.getByLabel("播放时间")).toContainText("8.00 / 8.00");
});

test("browser gamepad diagnostics reconnect and stop sampling on blur", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const pad = {
      index: 0,
      id: "Chromium test flight stick",
      connected: true,
      axes: [0.5, -0.25],
      buttons: [{ pressed: true, touched: true, value: 1 }],
      mapping: "",
      timestamp: 1,
    };
    let available = false;
    Object.defineProperty(navigator, "getGamepads", {
      value: () => (available ? [pad] : [null]),
    });
    Object.defineProperty(document, "hasFocus", { value: () => true });
    window.addEventListener("mock-connect", () => {
      available = true;
      Object.assign(pad, { connected: true });
      window.dispatchEvent(
        Object.assign(new Event("gamepadconnected"), { gamepad: pad }),
      );
    });
    window.addEventListener("mock-disconnect", () => {
      available = false;
      window.dispatchEvent(
        Object.assign(new Event("gamepaddisconnected"), { gamepad: pad }),
      );
    });
  });
  await enter(page);
  const writes: string[] = [];
  page.on("request", (request) => {
    if (
      request.method() === "POST" &&
      request.url().endsWith("/controller-input")
    )
      writes.push(request.url());
  });
  await page
    .getByRole("button", { name: "Controller Inspector", exact: true })
    .click();
  await expect(page.getByLabel("输入设备状态")).toContainText("未连接");
  await page.evaluate(() => window.dispatchEvent(new Event("mock-connect")));
  await expect(page.getByLabel("输入设备状态")).toContainText(
    "Chromium test flight stick",
  );
  await expect(page.getByLabel("轴输入")).toContainText("0.500");
  await page.getByRole("button", { name: "记录中位" }).click();
  await expect(page.getByLabel("输入设备状态")).toContainText("已记录中位");
  await page.evaluate(() => window.dispatchEvent(new Event("mock-disconnect")));
  await expect(page.getByLabel("输入设备状态")).toContainText("未连接");
  await page.evaluate(() => window.dispatchEvent(new Event("mock-connect")));
  await expect(page.getByLabel("输入设备状态")).toContainText("未校准");
  await page.evaluate(() => window.dispatchEvent(new Event("blur")));
  await expect(page.getByLabel("输入设备状态")).toContainText("窗口失焦");
  await page.getByLabel("输入来源").selectOption("recorded");
  await page.getByLabel("历史输入 JSON").setInputFiles({
    name: "stick.json",
    mimeType: "application/json",
    buffer: Buffer.from(
      JSON.stringify([
        {
          id: "Archived pad",
          axes: [0.1],
          buttons: [],
          at: "2026-01-01T00:00:00Z",
        },
      ]),
    ),
  });
  await expect(page.getByLabel("输入设备状态")).toContainText("Archived pad");
  await expect(
    page.getByRole("button", { name: "记录输入并单步" }),
  ).toHaveCount(0);
  expect(writes).toEqual([]);
});

test("mock inputs record only an explicit virtual step", async ({ page }) => {
  await page.addInitScript(() =>
    Object.defineProperty(document, "hasFocus", { value: () => true }),
  );
  await enter(page, true);
  const state = await (await page.request.get("/api/v1/lab")).json();
  expect(
    (await page.request.post("/api/v1/lab/load", { data: state.config })).ok(),
  ).toBe(true);
  expect(
    (await page.request.post("/api/v1/lab/start", { data: {} })).ok(),
  ).toBe(true);
  await page
    .getByRole("button", { name: "Controller Inspector", exact: true })
    .click();
  await page.getByLabel("输入来源").selectOption("mock");
  await expect(page.getByLabel("输入设备状态")).toContainText("本地模拟手柄");
  await page.getByLabel("模拟轴 1").fill("0.45");
  await expect(page.getByLabel("轴输入")).toContainText("0.450");
  await page.getByRole("button", { name: "断开模拟设备" }).click();
  await expect(page.getByLabel("输入设备状态")).toContainText("未连接");
  await page.getByRole("button", { name: "重连模拟设备" }).click();
  const experiments = await (
    await page.request.get("/api/v1/lab/experiments")
  ).json();
  const active = experiments.experiments.find(
    (entry: { state: string }) => entry.state === "running",
  );
  expect(active).toBeTruthy();
  await page.getByLabel("活动实验").selectOption(active.experiment_id);
  await page.getByLabel("授权虚拟设备").selectOption("sim-01");
  await page.getByRole("button", { name: "记录输入并单步" }).click();
  await expect(page.getByText(/SIMULATION · 虚拟时钟/)).toBeVisible();
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  await page
    .getByLabel("回放来源")
    .selectOption("experiment:" + active.experiment_id);
  await expect(
    page.getByRole("button", { name: /controller-step|demo-operator/ }),
  ).toBeVisible();
});
