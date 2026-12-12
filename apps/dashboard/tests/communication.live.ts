import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { writeFile } from "node:fs/promises";

async function enter(page: Page) {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_VIEWER_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await expect(
    page.getByRole("button", { name: "Command Consistency Lab", exact: true }),
  ).toBeVisible();
}

test("inspect multi-path transaction evidence, coverage and read-only unified replay", async ({
  page,
}) => {
  await enter(page);
  let writes = 0;
  page.on("request", (request) => {
    if (
      request.method() === "POST" &&
      /\/(simulation\/requests|lab\/controller-input)/.test(request.url())
    )
      writes++;
  });
  await page
    .getByRole("button", { name: "Command Consistency Lab", exact: true })
    .click();
  const deliveries = page.getByRole("table", { name: "事务交付记录" });
  await expect(
    deliveries.getByRole("row").filter({ hasText: "CONFLICT" }),
  ).toBeVisible();
  await expect(
    deliveries.getByRole("row").filter({ hasText: "DUPLICATE" }),
  ).toHaveCount(4);
  await expect(
    page.getByText(/SQLite 写入回滚 true · 进程退出码 71/),
  ).toBeVisible();
  await page.getByRole("button", { name: "在 Flight Review 中回放" }).click();
  await expect(page.getByLabel("回放来源")).toHaveValue("comm:multipath");
  await expect(page.getByText(/事务与冲突 · 参考时钟/)).toBeVisible();
  await page.getByRole("button", { name: "下一帧" }).click();
  await page.getByRole("button", { name: "Coverage Lab", exact: true }).click();
  await expect(page.getByLabel("中心观测状态")).toContainText("UNKNOWN");
  await expect(
    page.getByRole("region", { name: "合成覆盖证据地图" }),
  ).toBeVisible();
  await expect(page.getByRole("table", { name: "历史覆盖证据" })).toContainText(
    "OUTAGE",
  );
  await page.getByLabel("历史证据时间").fill("1");
  await expect(page.getByRole("table", { name: "历史覆盖证据" })).toContainText(
    "COVERED",
  );
  await page
    .getByRole("button", { name: "Communication Quality", exact: true })
    .click();
  await page.getByLabel("实验场景").selectOption("unknown-clock");
  await expect(
    page.getByRole("table", { name: "分路径通信质量" }),
  ).toContainText("未知 / 未知 / 未知");
  await page.getByRole("button", { name: "在 Flight Review 中回放" }).click();
  await expect(page.getByText(/站点原始时钟未关联 · 未同步/)).toBeVisible();
  await page
    .getByRole("button", { name: "Latency & Deadline Lab", exact: true })
    .click();
  await expect(
    page.getByRole("table", { name: "延迟与截止期限" }),
  ).toContainText("history-competition");
  expect(writes).toBe(0);
});

test("record local browser display timing with and without event-loop workload", async ({
  page,
  browser,
}, testInfo) => {
  await page.addInitScript(() =>
    Object.defineProperty(document, "hasFocus", { value: () => true }),
  );
  await enter(page);
  const samples = [];
  for (const mode of ["normal", "event-loop-work"]) {
    for (let i = 0; i < 3; i++) {
      await page
        .getByRole("button", { name: "Operations", exact: true })
        .click();
      const event = await page.evaluate(async (work) => {
        performance.clearResourceTimings();
        const begin = performance.now();
        return await new Promise<{
          interaction_ms: number;
          response_to_dom_ms: number | null;
        }>((resolve, reject) => {
          const busy = work
            ? window.setInterval(() => {
                const until = performance.now() + 12;
                while (performance.now() < until) {
                  /* bounded synthetic browser work */
                }
              }, 24)
            : undefined;
          const observer = new MutationObserver(() => {
            if (
              !document.querySelector(
                'table[aria-label="分路径通信质量"] tbody tr',
              )
            )
              return;
            window.clearTimeout(deadline);
            window.clearInterval(busy);
            observer.disconnect();
            const displayed = performance.now();
            const request = performance
              .getEntriesByName(
                location.origin + "/api/v1/review/communication",
              )
              .at(-1) as PerformanceResourceTiming | undefined;
            resolve({
              interaction_ms: displayed - begin,
              response_to_dom_ms: request
                ? displayed - request.responseEnd
                : null,
            });
          });
          const deadline = window.setTimeout(() => {
            window.clearInterval(busy);
            observer.disconnect();
            reject(Error("communication table not displayed"));
          }, 5000);
          observer.observe(document.body, { childList: true, subtree: true });
          const button = [...document.querySelectorAll("nav button")].find(
            (b) => b.textContent === "Communication Quality",
          );
          (button as HTMLButtonElement).click();
        });
      }, mode !== "normal");
      samples.push({ mode, ...event });
    }
  }
  await page
    .getByRole("button", { name: "Controller Inspector", exact: true })
    .click();
  await page.getByLabel("输入来源").selectOption("mock");
  const slider = page.getByLabel("模拟轴 1");
  const mockInput = [];
  for (const axis of [0.2, -0.4, 0.6, -0.8, 1]) {
    await slider.evaluate((input) => {
      const trace = document.querySelector('[aria-label="轴输入"]')!;
      input.addEventListener(
        "input",
        () => {
          const begin = performance.now();
          const observer = new MutationObserver(() => {
            observer.disconnect();
            trace.setAttribute(
              "data-mock-input-duration",
              String(performance.now() - begin),
            );
          });
          trace.removeAttribute("data-mock-input-duration");
          observer.observe(trace, {
            childList: true,
            subtree: true,
            characterData: true,
          });
        },
        { once: true, capture: true },
      );
    });
    await slider.fill(String(axis));
    const trace = page.getByLabel("轴输入");
    await expect(trace).toHaveAttribute("data-mock-input-duration", /\d/);
    mockInput.push({
      axis,
      input_to_dom_ms: Number(
        await trace.getAttribute("data-mock-input-duration"),
      ),
    });
  }
  const report = {
    mock_input: mockInput,
    mock_input_method:
      "local mock slider input event to first observed controller DOM change",
    method:
      "local Chromium performance.now from lab-tab activation/resource responseEnd to first observed DOM update",
    browser: browser.version(),
    clock: "one browser monotonic timeline",
    source: "synthetic archived samples",
    samples,
  };
  await writeFile(
    testInfo.outputPath("phase-07-4-browser.json"),
    JSON.stringify(report, null, 2),
  );
  expect(samples).toHaveLength(6);
  expect(samples.every((row) => row.interaction_ms > 0)).toBe(true);
});

test("an operator imports real archive bytes and opens an unsynchronized bench track", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(process.env.OFN_OPERATOR_TOKEN!);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page
    .getByRole("button", { name: "Communication Quality", exact: true })
    .click();
  await page.getByLabel("证据视图").selectOption("bench");
  const experiment = randomUUID();
  const at = "2026-12-11T00:00:00Z";
  const report = {
    schema_version: 1,
    experiment,
    node: "bench-pub",
    node_session: randomUUID(),
    role: "publisher",
    transport: "mqtt",
    source_session: randomUUID(),
    source: "SYNTHETIC_SOFTWARE_ONLY",
    status: "OBSERVED",
    payload: "synthetic-temperature",
    clock_quality: "UNVERIFIED_ACROSS_NODES",
    device_model: "UNKNOWN",
    system_version: "Linux browser regression",
    interface: "eth0",
    build: {
      git_commit: "1".repeat(40),
      manifest_sha256: "2".repeat(64),
      build_id: "chromium-test",
      architecture: "x86_64",
      python: "3.12.0",
      software_version: "0.1.0",
      signature: "UNSIGNED",
    },
    started_at: at,
    ended_at: at,
    seconds: 0.1,
    sequence_map: "01" + "00".repeat(7499),
    connection_events: [{ at, ready: true }],
    metrics: { offered: 1, accepted_by_adapter: 1, cpu_seconds: 0.01 },
  };
  await page.getByLabel("台架报告", { exact: true }).setInputFiles({
    name: "bench-browser.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(report)),
  });
  const [importResponse] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().endsWith("/api/v1/review/physical-bench") &&
        response.request().method() === "POST",
    ),
    page.getByRole("button", { name: "导入报告" }).click(),
  ]);
  expect(importResponse.status(), await importResponse.text()).toBe(201);
  await expect(page.getByText("报告已归档。")).toBeVisible();
  await expect(page.getByLabel("台架实验")).toHaveValue(experiment);
  await expect(
    page.getByText(/SYNTHETIC_SOFTWARE_ONLY · OBSERVED · MQTT/),
  ).toBeVisible();
  await expect(page.getByText(/账本验收 BLOCKED/)).toBeVisible();
  await page.getByLabel("台架协议").selectOption("zenoh");
  const experimentList = page.getByLabel("台架实验");
  await expect(
    experimentList.getByRole("option", { name: experiment }),
  ).toHaveCount(0);
  await page.getByLabel("台架协议").selectOption("mqtt");
  await page.getByLabel("证据来源").selectOption("SYNTHETIC_SOFTWARE_ONLY");
  await experimentList.selectOption(experiment);
  await page.getByRole("button", { name: "打开台架回放" }).click();
  await expect(page.getByLabel("回放来源")).toHaveValue("bench:" + experiment);
  await expect(page.getByText(/bench-pub · 未同步/)).toBeVisible();
});
