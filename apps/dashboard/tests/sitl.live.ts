import { expect, test } from "@playwright/test";

test("PX4 frames reach the live Inspector and the separate hex replay", async ({
  page,
}) => {
  const viewer = process.env.OFN_VIEWER_TOKEN;
  if (!viewer) throw new Error("Missing viewer token");
  await page.goto("/");
  await page.getByLabel("访问令牌").fill(viewer);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page.getByRole("button", { name: "MAVLink Inspector" }).click();
  const panel = page.getByRole("region", { name: "MAVLink Inspector" });
  await expect(panel.getByRole("button", { name: "HEARTBEAT" })).toBeVisible();
  await panel.getByRole("button", { name: "ATTITUDE", exact: true }).click();
  await expect(panel.locator("pre")).toContainText("roll_deg");
  await panel.getByRole("button", { name: "历史回放" }).click();
  await expect(panel.getByText("REPLAY", { exact: true })).toBeVisible();
  await expect(panel.locator(".mavlink-bytes")).toHaveText(
    /^(fd|fe)( [0-9a-f]{2})+$/,
  );
  await expect(panel.getByRole("button", { name: "HEARTBEAT" })).toHaveCount(0);
  await panel.getByRole("button", { name: "下一帧" }).click();
  await expect(panel.locator(".mavlink-bytes")).toBeVisible();
});
