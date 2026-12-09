import { test, expect, type WebSocketRoute } from "@playwright/test";

test("authenticated live map shows aircraft and moving and fixed stations", async ({
  page,
}) => {
  await page.goto("/");
  await page.getByLabel("只读令牌").fill(process.env.OFN_VIEWER_TOKEN!);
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
  await page.getByLabel("只读令牌").fill(process.env.OFN_VIEWER_TOKEN!);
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
