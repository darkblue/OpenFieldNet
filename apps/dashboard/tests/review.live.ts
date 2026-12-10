import { test, expect } from "@playwright/test";

test("browse archived log samples and register the synthetic scene without live writes", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_OPERATOR_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page.getByRole("button", { name: "GCS Compatibility" }).click();
  await expect(page.getByRole("row").filter({ hasText: "ArduCopter 4.6.3" }).first()).toBeVisible();
  await page.getByRole("button", { name: "Station Observation" }).click();
  await expect(page.getByText("station-mobile-c").first()).toBeVisible();
  await page.getByRole("button", { name: "Log Review" }).click();
  await page.getByLabel("格式").selectOption("event");
  await page.getByLabel("仿真实验").fill("CI synthetic review");
  await page.getByLabel("虚拟设备").fill("sim-01");
  await page.getByLabel("日志来源").fill("browser-fixture");
  await page.getByLabel("日志文件").setInputFiles({
    name: "review.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify([
      { topic: "browser validation", time_s: 1, value: 22 },
      { topic: "browser validation", time_s: 2, value: 23 },
    ])),
  });
  await page.getByRole("button", { name: "导入仿真日志" }).click();
  await expect(page.getByText("IMPORTED_EVENT", { exact: false })).toBeVisible();
  await page.getByLabel("数值字段").selectOption("value");
  await expect(page.getByLabel("value 时间序列")).toBeVisible();
  await expect(page.getByRole("link", { name: "导出 CSV" })).toBeVisible();
  await page.getByRole("button", { name: "Scene Registration" }).click();
  await page.getByRole("button", { name: "配准基准点" }).click();
  await expect(page.getByRole("status").getByText("已配准")).toBeVisible();
  await expect(page.getByText("10.000000, 20.000000, 5.000000")).toBeVisible();
  await expect(page.getByLabel("合成模型坐标轴预览")).toBeVisible();
  await page.getByLabel("高程基准").selectOption("ORTHOMETRIC");
  await page.getByRole("button", { name: "配准基准点" }).click();
  await expect(page.getByRole("status").getByText("无法配准", { exact: false })).toBeVisible();
});

test("replay actual SITL membership changes and label last known positions", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_VIEWER_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  const [topology] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/v1/sitl-topology")),
    page.getByRole("button", { name: "Dynamic Topology" }).click(),
  ]);
  expect(topology.status()).toBe(200);
  expect((await topology.json()).nodes).toEqual(expect.arrayContaining([
    expect.objectContaining({ station_id: "station-lab-fixed" }),
  ]));
  await page.getByRole("combobox", { name: "站点", exact: true }).selectOption("station-lab-fixed");
  await expect(page.getByText(/最后已知位置 · ENU/)).toBeVisible();
  await expect(page.getByRole("row").filter({ hasText: "进程健康" })).toContainText("UNKNOWN");
  await page.getByRole("button", { name: "leave", exact: true }).last().click();
  await expect(page.getByLabel("历史事件详情")).toContainText('"event": "leave"');
  await expect(page.getByText(/REPLAY · 合成拓扑/)).toBeVisible();
  await page.getByRole("button", { name: "返回实时拓扑" }).click();
  await page.getByRole("combobox", { name: "站点", exact: true }).selectOption("station-lab-vehicle");
  await expect(page.getByRole("row").filter({ hasText: "成员身份" })).toContainText("REVOKED");
});
