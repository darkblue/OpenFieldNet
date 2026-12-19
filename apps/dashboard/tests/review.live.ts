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

test("align two imported logs independently and hide out-of-window pose readings", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_OPERATOR_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await expect(page.getByRole("button", { name: "Flight Review" })).toBeVisible();

  const imports: string[] = [];
  for (const name of ["anchor-one", "anchor-two"]) {
    const query = new URLSearchParams({ source: name, experiment: "bounded clocks", vehicle: "sim-01" });
    const result = await page.request.post("/api/v1/review/logs/event?" + query, {
      data: JSON.stringify([100, 101, 105].map((time_s) => ({
        time_s,
        position_valid: true,
        position: { latitude_deg: 1, longitude_deg: 2, altitude_m: 10 },
      }))),
    });
    expect(result.status()).toBe(201);
    imports.push((await result.json()).log_id);
  }

  await page.getByRole("button", { name: "Flight Review" }).click();
  const additional = page.getByRole("combobox", { name: /^附加日志/ });
  await additional.selectOption(imports[0]);
  await additional.selectOption(imports[1]);
  const form = page.locator("details").filter({ has: page.getByText("为附加日志设置时间锚点", { exact: true }) });
  for (const [index, id] of imports.entries()) {
    await form.locator("summary").click();
    await form.getByLabel("锚点日志").selectOption(id);
    await form.getByLabel("附加日志原始秒数").fill("100");
    await form.getByLabel("主来源起点相对秒数").fill(String(index + 2));
    await form.getByLabel("有效半径 s").fill("1");
    await form.getByLabel("不确定度 s").fill("0.05");
    await form.getByLabel("锚点依据").fill("synthetic shared event");
    await form.getByRole("button", { name: "应用日志锚点" }).click();
    await expect(page.getByText(new RegExp("anchor-" + (index ? "two" : "one") + ".*显式锚点"))).toBeVisible();
  }
  await expect(page.getByText(/anchor-one.*显式锚点/)).toBeVisible();
  await page.getByLabel("轨迹来源").selectOption(imports[0]);
  await expect(page.getByText("播放头超出该轨迹可同步区间。")).toBeVisible();
  await page.getByLabel("跳转秒数").fill("2.5");
  await page.getByRole("button", { name: "跳转", exact: true }).click();
  await expect(page.getByText("播放头超出该轨迹可同步区间。")).toHaveCount(0);
});
