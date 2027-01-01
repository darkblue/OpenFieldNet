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
  // API requests below share the browser cookie, which arrives after the click.
  await expect(
    page.getByRole("button", { name: "Flight Review", exact: true }),
  ).toBeVisible();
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
  await page.getByLabel("模拟 LT · 左扳机").fill("0.42");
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
  await page.getByLabel("历史输入通道").selectOption("amplitude-6");
  await expect(page.getByLabel("历史输入曲线")).toBeVisible();
  const archiveResponse = await page.request.post("/api/v1/review/flight", {
    data: { source: "experiment:" + active.experiment_id },
  });
  const replay = await archiveResponse.json();
  const record = replay.tracks.find(
    (track: { key: string }) => track.key === "experiment-input",
  ).rows[0];
  expect(record.fields.input.button_values[6]).toBeCloseTo(0.42);
  expect(record.fields.input.mapping).toBe("standard");
  expect(record.original_at).toBe(record.fields.observed_at);
});

test("standard mapping, two devices and calibration are scoped to the browser connection", async ({
  page,
}) => {
  await page.addInitScript(() => {
    const standard = {
      id: "Reference controller via browser",
      index: 0,
      connected: true,
      mapping: "standard",
      axes: [0, 0, 0, 0],
      buttons: Array.from({ length: 17 }, (_, index) => ({
        pressed: index === 7,
        touched: index === 6 || index === 7,
        value: index === 6 ? 0.38 : index === 7 ? 0.83 : 0,
      })),
    };
    const generic = {
      id: "Non-standard device labelled Xbox",
      index: 2,
      connected: true,
      mapping: "",
      axes: [0.25, 0.3, -0.65],
      buttons: [{ pressed: false, value: 0.22 }],
    };
    Object.defineProperty(document, "hasFocus", { value: () => true });
    Object.defineProperty(navigator, "getGamepads", {
      value: () => [standard.connected ? standard : null, null, generic],
    });
    window.addEventListener("controller-axes", (event) => {
      standard.axes = (event as CustomEvent<number[]>).detail;
    });
    window.addEventListener("controller-connection", (event) => {
      standard.connected = (event as CustomEvent<boolean>).detail;
      window.dispatchEvent(
        Object.assign(
          new Event(
            standard.connected ? "gamepadconnected" : "gamepaddisconnected",
          ),
          { gamepad: standard },
        ),
      );
    });
  });
  await enter(page, true);
  await page
    .getByRole("button", { name: "Controller Inspector", exact: true })
    .click();
  const devices = page.getByLabel("已检测输入设备");
  const picker = page.getByLabel("连接设备", { exact: true });
  const status = page.getByLabel("输入设备状态");
  const axes = page.getByLabel("轴输入");
  const setAxes = (axes: number[]) =>
    page.evaluate(
      (values) =>
        window.dispatchEvent(
          new CustomEvent("controller-axes", { detail: values }),
        ),
      axes,
    );
  await expect(devices).toContainText("2 个已连接设备");
  await expect(page.getByLabel("LT · 左扳机", { exact: true })).toContainText(
    "0.380",
  );
  await expect(page.getByLabel("RT · 右扳机", { exact: true })).toContainText(
    "0.830",
  );
  await expect(page.getByLabel("右摇杆", { exact: true })).toBeVisible();

  await picker.selectOption({
    label: "Non-standard device labelled Xbox · 槽位 2 · 非标准映射",
  });
  await expect(status).toContainText("非标准映射");
  await expect(page.getByLabel("标准手柄控件")).toHaveCount(0);
  await expect(page.getByLabel("按钮状态")).toContainText("0.220");
  await picker.selectOption({
    label: "Reference controller via browser · 槽位 0 · 标准映射",
  });
  const originalConnection = await picker.inputValue();
  await page.getByRole("button", { name: "记录中位" }).click();
  await setAxes([-0.9, -0.8, -0.7, 0]);
  await expect(axes).toContainText("范围 -0.900 至 0.000");
  await setAxes([0.91, 0.82, 0.73, 0]);
  await expect(axes).toContainText("范围 -0.900 至 0.910");
  await page.getByRole("button", { name: "结束范围检查" }).click();
  await expect(page.getByLabel("校准结果")).toContainText("3 / 4 轴范围通过");
  await expect(axes).toContainText("范围不足");
  await setAxes([0.04, 0.45, 1.02, 0]);
  await expect(axes).toContainText("0.040 · 校准值 0.000 · 死区内");
  await expect(axes).toContainText("输入超出范围");
  await page.getByLabel("死区比例", { exact: true }).fill("0.01");
  await expect(axes).toContainText("0.040 · 校准值 0.034");

  for (const connected of [false, true]) {
    await page.evaluate(
      (detail) =>
        window.dispatchEvent(
          new CustomEvent("controller-connection", { detail }),
        ),
      connected,
    );
    await expect(devices).toContainText(
      connected ? "2 个已连接设备" : "1 个已连接设备",
    );
    await expect(status).toContainText("未连接");
  }
  await picker.selectOption({
    label: "Reference controller via browser · 槽位 0 · 标准映射",
  });
  const reconnected = await picker.inputValue();
  expect(reconnected).not.toBe(originalConnection);
  await expect(status).toContainText("未校准");
  await page.evaluate(() => window.dispatchEvent(new Event("blur")));
  await expect(status).toContainText("窗口失焦");
  await expect(axes).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "记录输入并单步" }),
  ).toBeDisabled();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await expect(devices).toContainText("2 个已连接设备");
  await expect(status).toContainText("未连接");
  await picker.selectOption({
    label: "Reference controller via browser · 槽位 0 · 标准映射",
  });
  expect(await picker.inputValue()).not.toBe(reconnected);
  await expect(status).toContainText("已连接");

  await page.setViewportSize({ width: 390, height: 840 });
  await expect(picker).toBeVisible();
  expect(
    await page
      .locator(".controller-inspector")
      .evaluate((panel) => panel.scrollWidth <= panel.clientWidth + 1),
  ).toBe(true);
});

test("ground trajectory, timeline, independent statistics and offline export", async ({
  page,
}) => {
  await enter(page, true);
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  await page.getByText("Ground Test Review · 导入地面试验").click();
  await page.getByRole("button", { name: "载入两组合成轨迹" }).click();
  const ground = page.getByRole("region", {
    name: "Ground Test Review",
    exact: true,
  });
  await expect(ground).toContainText("SYNTHETIC_SOFTWARE_ONLY");
  await expect(ground.locator(".ground-key i")).toHaveCSS(
    "background-image",
    /linear-gradient/,
  );
  await expect(ground.locator(".ground-tag").first()).toBeVisible({
    timeout: 15000,
  });
  await expect(
    ground.locator('.ground-tag[data-seconds="18"]'),
  ).toHaveAttribute("data-tone", "rgb(27,98,177)");
  const canvas = ground.locator(".maplibregl-canvas");
  await canvas.scrollIntoViewIfNeeded();
  await expect(async () => {
    const tag = (await ground
      .locator('.ground-tag[data-seconds="9"]')
      .boundingBox())!;
    const box = (await canvas.boundingBox())!;
    await canvas.click({
      position: {
        x: tag.x + tag.width / 2 - box.x,
        y: tag.y + tag.height / 2 + 17 - box.y,
      },
      timeout: 1500,
    });
    await expect(page.getByLabel("播放时间")).toContainText("9.00 / 80.00", {
      timeout: 750,
    });
  }).toPass({ timeout: 12000 });
  await ground.getByLabel("轨迹着色").selectOption("altitude_m");
  await expect(ground.locator(".ground-key")).toContainText("Synthetic MSL");
  await ground.getByRole("button", { name: /31 s · NO_POSITION/ }).click();
  await expect(page.getByLabel("播放时间")).toContainText("31.00 / 80.00");
  await expect(ground.getByLabel("地面观测详情")).toContainText("NO_POSITION");
  await ground.getByLabel("对照 Virtual logger b").click();
  await expect(ground.locator("tbody tr")).toHaveCount(2);
  await ground.getByLabel("比较指标").selectOption("receiver_rssi");
  await expect(ground.locator("tbody")).toContainText("dBm");
  await expect(ground.getByLabel("receiver_rssi 独立趋势与分布")).toHaveCount(
    2,
  );
  await ground.getByText("Clock Quality · 历史时钟证据").click();
  await expect(ground.locator(".clock-node")).toHaveCount(2);
  await expect(ground.locator(".clock-node").first()).toContainText("精度未知");
  await ground.locator("canvas[aria-label]").last().click();
  await expect(page.getByLabel("播放时间")).not.toContainText("31.00 /");
  const download = page.waitForEvent("download");
  await ground.getByText("trajectory.geojson", { exact: true }).click();
  expect((await download).suggestedFilename()).toBe("trajectory.geojson");
  const png = page.waitForEvent("download");
  await ground.getByRole("button", { name: /统计 PNG/ }).click();
  expect((await png).suggestedFilename()).toBe("historical-review.png");
  await ground.getByLabel("对照 Virtual logger b").uncheck();
  await expect(ground.locator("tbody tr")).toHaveCount(1);
});

test("monitor masks stale and restarted recorders, interrupted viewer and unverified clocks", async ({
  page,
}) => {
  await page.addInitScript(() => {
    Object.assign(window, {
      showDirectoryPicker: async () => ({
        getFileHandle: async () => ({
          getFile: async () =>
            new File([sessionStorage.getItem("mock-status")!], "status.json"),
        }),
      }),
    });
  });
  await page.route("**/api/v1/media/source", (r) =>
    r.fulfill({
      json: {
        camera_id: "test-camera",
        source_type: "synthetic",
        stream_status: "ready",
      },
    }),
  );
  await page.route("**/api/v1/media/whep", (r) => r.fulfill({ status: 503 }));
  await enter(page, true);
  await page
    .getByRole("button", { name: "Ground Test Monitor", exact: true })
    .click();
  const osd = page.getByLabel("视频信息叠加");
  await expect(osd).toContainText("节点 UNKNOWN");
  await page.getByLabel("Viewer OSD").uncheck();
  await expect(osd).toHaveCount(0);
  await page.getByLabel("Viewer OSD").check();
  await page.getByRole("button", { name: "播放实时视频" }).click();
  await expect(osd).toContainText("流已中断", { timeout: 15000 });
  const exp = "ba170001-b507-4b1b-8cb7-3c872f000044";
  const update = (actual: number, boot_session = "one", state = "RECORDING") =>
    page.evaluate(
      (s) => sessionStorage.setItem("mock-status", JSON.stringify(s)),
      {
        state,
        experiment: exp,
        device: "test-observer",
        source: "LINUX_READ_ONLY",
        session: exp,
        boot_session,
        interval_s: 1,
        actual,
        cpu_pct: 7,
        at: new Date().toISOString(),
      },
    );
  await update(1);
  await page.getByText("选择目录").first().click();
  await expect(osd).toContainText("等待连续样本");
  await update(2);
  await expect(osd).toContainText("CPU 7.0%");
  await expect(osd).toContainText("STALE", { timeout: 6000 });
  await expect(osd).not.toContainText("CPU 7.0%");
  await update(1, "two");
  await expect(page.getByText(/重启或会话变化/)).toBeVisible();
  await expect(osd).toContainText("等待连续样本");
  await update(2, "two", "FAILED");
  await expect(osd).toContainText("FAILED");
  await page.getByText("查看本次历史归档").click();
  await expect(page.getByText("下载实验清单")).toBeVisible();
  await page.getByText("打开历史回放 · 合成样例").click();
  await expect(page.getByText(/录像可播放/)).toBeVisible();
  await expect(page.getByText("历史元数据", { exact: true })).toBeVisible();
  await expect(page.getByText("时间锚点字幕 VTT")).toHaveCount(0);
});

test("history traverses two archived parts with the same clock", async ({
  page,
}) => {
  await enter(page, true);
  const series = await page.evaluate(async () => {
    const id = crypto.randomUUID(),
      experiment = crypto.randomUUID();
    for (let part = 0; part < 2; part++) {
      const run = {
        experiment,
        session: crypto.randomUUID(),
        kind: "SYNTHETIC_SOFTWARE_ONLY",
        hardware: "Test logger",
        source: "synthetic",
        environment: "bench",
        basis: "simulation",
        clock_quality: "VIRTUAL",
        series_id: id,
        schema_version: 1,
        gap_s: 2,
        part,
        part_count: 2,
        log_sha256: "a".repeat(64),
        config_sha256: "b".repeat(64),
        topic: "test",
        converter: "fixture",
        observations: [0, 1].map((i) => ({
          t: part * 2 + i,
          temperature_c: 10 + part,
        })),
      };
      const r = await fetch("/api/v1/review/ground", {
        method: "POST",
        body: JSON.stringify(run),
      });
      if (!r.ok) throw Error(await r.text());
    }
    return id;
  });
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  await page.getByLabel("回放来源").selectOption("series:" + series);
  const section = page.getByLabel("Series Review");
  await expect(section).toContainText("10.500");
  await page.getByLabel("跳转秒数").fill("2.5");
  await page.getByRole("button", { name: "跳转", exact: true }).click();
  await expect(section.locator("option:checked").first()).toContainText("卷 2");
  await expect(page.getByLabel("地面观测详情")).toContainText("11");
});

test("viewer exports an independent subtitle only within an accepted video anchor", async ({
  page,
}) => {
  await enter(page);
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  const panel = page.locator(".flight-media");
  const catalogue = await page.request.get("/api/v1/review/recordings", {
    maxRedirects: 0,
  });
  expect(catalogue.status()).toBe(200);
  expect((await catalogue.json()).recordings).toContainEqual(
    expect.objectContaining({
      id: "synthetic-flight-demo",
      availability: "available",
    }),
  );
  await panel.locator("select").first().selectOption("synthetic-flight-demo");
  await panel.getByText("设置录像时间锚点").click();
  await panel.locator('[name="media"]').fill("2");
  await panel.locator('[name="primary"]').fill("2");
  await panel.locator('[name="radius"]').fill("1");
  await panel.locator('[name="proof"]').fill("test reference");
  await panel.locator('[name="error"]').fill("9");
  await panel.getByRole("button", { name: "应用录像锚点" }).click();
  const captions = panel.getByText("时间锚点字幕 VTT");
  await expect(captions).toHaveCount(0);
  await panel.locator('[name="error"]').fill("0.1");
  await panel.getByRole("button", { name: "应用录像锚点" }).click();
  await expect(captions).toBeVisible();
  expect(decodeURIComponent((await captions.getAttribute("href"))!)).toContain(
    "00:00:01.000 --> 00:00:03.000",
  );
  await expect(panel.getByText(/播放头在录像有效区间外/)).toBeVisible();
  await page.getByLabel("跳转秒数").fill("2");
  await page.getByRole("button", { name: "跳转", exact: true }).click();
  await expect(panel.getByText(/随时间轴播放/)).toBeVisible();
});

test("authorized video import preserves the file and metadata without automatic alignment", async ({
  page,
}) => {
  const { readFile } = await import("node:fs/promises");
  const { createHash, randomUUID } = await import("node:crypto");
  const bytes = await readFile(
    new URL("../../../fixtures/flight-review/clock.webm", import.meta.url),
  );
  const experiment = randomUUID();
  await enter(page, true);
  await page
    .getByRole("button", { name: "Flight Review", exact: true })
    .click();
  const panel = page.locator(".flight-media");
  await panel.getByText("导入授权录像").click();
  await panel.locator('input[name="file"]').setInputFiles({
    name: "clock.webm",
    mimeType: "video/webm",
    buffer: bytes,
  });
  const fields = {
    source: "fixture-clock",
    device: "cloud-test",
    experiment,
    series: randomUUID(),
    segment: "1",
    width: "512",
    height: "288",
    frame_rate: "15",
    duration_s: "8",
    original_start_s: "120",
  };
  for (const [name, value] of Object.entries(fields))
    await panel.locator('input[name="' + name + '"]').fill(value);
  await panel.getByRole("button", { name: "保存录像" }).click();
  await expect(panel.getByText(/录像已入库/)).toBeVisible();
  await expect(panel.getByText(/录像未同步/)).toBeVisible();
  await expect(panel.getByText(/前缺 1 卷/)).toBeVisible();
  const sidecar = await panel.getByText("历史元数据").getAttribute("href");
  const metadata = JSON.parse(decodeURIComponent(sidecar!.split(",")[1]));
  expect(metadata.anchor).toBeNull();
  expect(metadata.clip).toMatchObject({
    experiment,
    segment: 1,
    original_start_s: 120,
    original_end_s: 128,
    frame_rate: 15,
    sha256: createHash("sha256").update(bytes).digest("hex"),
  });
  const url = await panel.getByText("原始视频").getAttribute("href");
  const response = await page.request.get(url!, {
    headers: { Range: "bytes=0-31" },
  });
  expect(response.status()).toBe(206);
  expect((await response.body()).equals(bytes.subarray(0, 32))).toBeTruthy();
  expect(
    (
      await (
        await page.request.get("/api/v1/review/acceptance/" + experiment)
      ).json()
    ).media[0].id,
  ).toBe(metadata.clip.id);
});

test("device software inventory separates installed from running build", async ({
  page,
}) => {
  const { randomUUID } = await import("node:crypto");
  await enter(page, true);
  await page
    .getByRole("button", { name: "Ground Test Monitor", exact: true })
    .click();
  await page.getByPlaceholder("UUID", { exact: true }).fill(randomUUID());
  const pkg = {
    version: "0.7.7",
    stage: "7.7",
    git_commit: "a".repeat(40),
    architecture: "aarch64",
  };
  const data = {
    kind: "inventory",
    device: "pi4-mobile",
    hardware: "Software fixture",
    architecture: "aarch64",
    configuration_sha256: "c".repeat(64),
    observed_at: "2026-12-01T00:00:00Z",
    verification: "MATCH",
    running_package: {
      ...pkg,
      build_id: "prior",
      manifest_sha256: "e".repeat(64),
    },
    installed_package: {
      ...pkg,
      build_id: "next",
      manifest_sha256: "f".repeat(64),
    },
  };
  await page.getByLabel("导入脱敏验收 JSON").setInputFiles({
    name: "inventory.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(data)),
  });
  await expect(
    page.getByText("RESTART_REQUIRED", { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(/磁盘安装.*next/)).toBeVisible();
  await expect(page.getByText(/进程运行.*prior/)).toBeVisible();
});

test("maintenance plans and upgrade history stay local", async ({ page }) => {
  await enter(page, true);
  await page
    .getByRole("button", { name: "Ground Test Monitor", exact: true })
    .click();
  const file = page.getByLabel("载入维护 JSON");
  const load = async (x: unknown) =>
    file.setInputFiles({
      name: "test.json",
      mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(x)),
    });
  await load({
    current: { package: { version: "0.7.7", build_id: "previous" } },
    protected: true,
    architecture: "arm64",
    restart_required: true,
  });
  await page.getByRole("checkbox", { name: /pi4-mobile/ }).check();
  const build = {
    manifest_sha256: "a".repeat(64),
    version: "0.8.0",
    development_phase: "8.0.1",
    feature_manifest: { gnss_passive: "INCLUDED" },
  };
  await load({
    kind: "inventory",
    device: "bench-801",
    installed_package: build,
    running_package: build,
    gnss_recording: "WAITING_DEVICE",
  });
  await expect(page.getByText(/INCLUDED.*WAITING_DEVICE/)).toBeVisible();
  const report = {
    kind: "gnss_acceptance",
    level: 3,
    device: "bench-801",
    result: "NOT_RUN",
    build_verification: "MATCH",
    build,
    installed_build: build,
    finished_at: "2026-01-01T00:00:00Z",
  };
  await load({ ...report, device: "other" });
  await expect(page.getByText(/L3 NOT_RUN/)).toHaveCount(0);
  await load(report);
  await expect(page.getByText(/L3 NOT_RUN/)).toBeVisible();
  await load({
    repository: "darkblue/OpenFieldNet",
    channel: "candidate",
    version: "0.7.8",
    tag: "v0.7.8",
    build_id: "artifact",
    assets: { amd64: {}, arm64: {} },
  });
  await expect(page.getByText(/pi4-mobile → 0.7.8 · BLOCKED/)).toBeVisible();
  await load([
    {
      transaction: "x",
      device: "testPi",
      state: "ROLLED_BACK",
      target: "0.7.8",
    },
  ]);
  await expect(page.getByText(/testPi · ROLLED_BACK/)).toBeVisible();
  await page.getByLabel("筛选升级历史").fill("unrelated");
  await expect(page.getByText(/testPi · ROLLED_BACK/)).toHaveCount(0);
});

test("GNSS history separates unknown time and local playback", async ({ page }) => {
  await enter(page);
  await page.getByRole("button", { name: "GNSS Observation", exact: true }).click();
  const file = page.getByLabel("导入 GNSS 历史");
  const sample = { session_id: "session-test", receiver_id: "Synthetic",
    summary: {}, segments: [], events: [],
    records: [0, 1].map(i => ({ topic: "GSV", sequence_number: i,
      checksum_status: "OK", satellites: [{ constellation: "GPS", satellite: 5 }]})) };
  for (const source_mode of ["LIVE", "RECORDED", "SYNTHETIC"]) {
    await file.setInputFiles({name:"test.json",mimeType:"application/json",
      buffer: Buffer.from(JSON.stringify({...sample,source_mode}))});
    if (source_mode === "LIVE") await expect(page.getByText(/文件错误、空记录/)).toBeVisible();
  }
  await expect(page.getByText(/SYNTHETIC · 2 帧/)).toBeVisible();
  await expect(page.getByLabel("选择卫星")).toContainText("GPS/5/?");
  await page.getByRole("button", { name: "播放帧" }).click();
  await expect(page.getByLabel("GNSS 帧")).toHaveValue("1");
});

test("CRSF history labels synthetic input and aligns matching boot evidence", async ({ page }) => {
  await enter(page, true);
  await page.getByRole("button", { name: "CRSF Observation", exact: true }).click();
  const meta = { node_id: "bench", receiver_id: "rx", session_id: "capture", boot_id: "boot-81" };
  const crsf = { ...meta, protocol: "crsf", source_mode: "SYNTHETIC", next_start: 61,
    records: [
      { sequence_number: 0, host_monotonic_ns: "1010000000", checksum_status: "OK", uplink_lq_percent: 91 },
      { sequence_number: 60, host_monotonic_ns: "1020000000", checksum_status: "OK", active_antenna: 1 },
    ],
  };
  const file = (data: unknown) => ({ name: "history.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(data)) });
  await page.getByLabel("导入 CRSF 历史").setInputFiles(file(crsf));
  await expect(page.getByText(/SYNTHETIC · bench/)).toBeVisible();
  await expect(page.getByText(/下一页 --start 61/)).toBeVisible();
  const gnss = { ...meta, records: [{ sequence_number: 4, monotonic_timestamp_ns: "1015000000" }] };
  await page.getByLabel("关联 GNSS 历史").setInputFiles(file({ ...gnss, boot_id: "different" }));
  await expect(page.getByText(/时间对齐 UNKNOWN/)).toBeVisible();
  await page.getByLabel("关联 GNSS 历史").setInputFiles(file(gnss));
  await expect(page.getByText(/同机同次启动/)).toBeVisible();
});

test("Telemetry Observation loads three local protocols and guards clock alignment", async ({ page }) => {
  const denied = await page.request.get("/api/v1/telemetry-observation/history?node_id=bench");
  expect(denied.status()).toBe(401);
  await page.goto("/");
  await page.getByRole("button", { name: "打开离线观测" }).click();
  const record = (i: number, t: string) => ({ topic: "ATTITUDE", sequence_number: i, checksum_status: "OK", host_monotonic_ns: t });
  const meta = {node_id:"bench", session_id:"experiment", source_mode:"SYNTHETIC"};
  await page.getByLabel("导入协议历史").setInputFiles([
    {name:"mav.json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify({...meta, protocol:"mavlink", boot_id:"one", records:[record(1,"20")]}))},
    {name:"gnss.json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify({...meta, protocol:"gnss", boot_id:"one", records:[record(0,"10"), record(1,"30")]}))},
    {name:"crsf.json", mimeType:"application/json", buffer:Buffer.from(JSON.stringify({...meta, protocol:"crsf", boot_id:"other", records:[record(1,"20")]}))},
  ]);
  await expect(page.getByText(/gnss · experiment · 同机同次启动/)).toBeVisible();
  await expect(page.getByText(/crsf · experiment · 对齐 UNKNOWN/)).toBeVisible();
  await expect(page.getByRole("button", {name:"导出筛选 JSON"})).toBeEnabled();
});

test("Link health distinguishes stale telemetry, backhaul failure, and archived evidence", async ({ page }) => {
  await enter(page);
  const at = "2026-01-02T00:00:00Z";
  const base = { source: "LOCAL_INTERFACE", mode: "UNKNOWN", observed_at: at, samples: 1, measurements: {} };
  await page.route("**/api/v1/telemetry-observation/live?**", (route) => route.fulfill({ json: {
    collectors: {},
    link_health: {
      source: "MOCK", session_id: "fixture-session", at, time_basis: "SOURCE_UTC_UNVERIFIED", fault_domains: "UNKNOWN",
      evidence: [
        { ...base, channel: "wifi", state: "OBSERVED_OK" },
        { ...base, channel: "center", source: "HTTPS_PROBE", state: "UNAVAILABLE" },
        { ...base, channel: "mavlink", source: "COLLECTOR", state: "STALE" },
      ],
    },
    link_history: [{ id: "old-report", source: "MOCK", at, data: { evidence: [{channel: "center", state: "OBSERVED_OK"}] } }],
  }}));
  await page.getByRole("button", { name: "Telemetry Observation", exact: true }).click();
  await page.getByRole("button", { name: "刷新状态", exact: true }).click();
  const health = page.getByRole("region", { name: "链路健康" });
  await expect(health.getByText("wifi · OBSERVED_OK")).toBeVisible();
  await expect(health.getByText("center · UNAVAILABLE")).toBeVisible();
  await expect(health.getByText("mavlink · STALE")).toBeVisible();
  await health.getByText("历史链路证据").click();
  await expect(health.getByText(/RECORDED.*center=OBSERVED_OK/)).toBeVisible();
  await expect(health.getByRole("button")).toHaveCount(0);
});

test("Data Center distinguishes verified archives from sampled history and loads consecutive pages", async ({
  page,
}) => {
  const digest = "a".repeat(64);
  const entry = {
    digest,
    node: "fixture-node",
    device: "fixture-receiver",
    session: "fixture-session",
    state: "ARCHIVED_VERIFIED",
    protocol: "gnss",
    bytes: 1024,
    start: "2026-01-02T00:00:00Z",
    end: "2026-01-02T00:00:17Z",
    metadata: {
      rows: 2,
      source: "SYNTHETIC_PTY",
      boot_id: "test-boot",
      version: "0.8.3",
      raw_bytes: 64,
      time_index_bytes: 64,
    },
  };
  await page.route("**/api/v1/data-center/catalogue?**", (route) =>
    route.fulfill({
      json: {
        entries: [entry],
        count: 1,
        bytes: 1024,
        earliest: entry.start,
        latest: entry.end,
      },
    }),
  );
  await page.route("**/api/v1/data-center/sample-sessions?**", (route) =>
    route.fulfill({
      json: {
        entries: [],
        scope: "CENTER_SAMPLES",
        archive_state: "PARTIAL_ARCHIVE",
      },
    }),
  );
  await page.route("**/api/v1/data-center/archives/*/rows?**", (route) => {
    const first =
      new URL(route.request().url()).searchParams.get("after") === "-1";
    return route.fulfill({
      json: {
        rows: [
          {
            sequence_number: first ? 1 : 2,
            topic: first ? "GGA" : "GSV",
            host_utc: first ? entry.start : entry.end,
            monotonic_timestamp_ns: first ? "1000000000" : "18000000000",
          },
        ],
        next_after: first ? 1 : null,
      },
    });
  });
  await enter(page);
  await page.getByRole("button", { name: "Data Center", exact: true }).click();
  await expect(
    page.getByText("ARCHIVED_VERIFIED", { exact: true }).last(),
  ).toBeVisible();
  await expect(page.getByText(/中心采样会话 · PARTIAL_ARCHIVE/)).toBeVisible();
  await page.getByRole("button", { name: "回放", exact: true }).click();
  await expect(page.getByText(/采集 UTC.*GGA/)).toBeVisible();
  await page.getByRole("button", { name: "播放", exact: true }).click();
  await expect(page.getByText(/上一页边界间隔 17.00 秒/)).toBeVisible();
  await expect(page.getByText(/等待下一条记录/)).toBeVisible();
  await page
    .getByRole("button", { name: "Export Center", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "ZIP", exact: true }),
  ).toHaveAttribute("href", new RegExp(digest + "/export"));
});

test("traffic absence remains unknown and approach research remains synthetic", async ({ page }) => {
  await enter(page);
  await page.getByRole("button", { name: "Traffic Observation", exact: true }).click();
  await page.getByLabel("授权观测节点").fill("bench-private");
  await page.getByRole("button", { name: "查询节点" }).click();
  await expect(page.getByRole("status")).toContainText("UNKNOWN");
  await expect(page.getByText("短期广播观测", { exact: false })).toHaveCount(0);
  await page.getByRole("button", { name: "Risk Advisory Lab", exact: true }).click();
  await expect(page.getByRole("status")).toHaveText("PROXIMITY_IN_WINDOW");
  await page.getByLabel("实验场景").selectOption("height_unknown");
  await expect(page.getByRole("status")).toHaveText("INSUFFICIENT_DATA");
  await expect(page.getByText("SYNTHETIC", { exact: false }).last()).toBeVisible();
});
