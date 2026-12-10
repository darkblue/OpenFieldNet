import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const root = fileURLToPath(new URL("../../..", import.meta.url));

function mediaService(action: "stop" | "start") {
  execFileSync(
    "docker",
    [
      "compose",
      "-f",
      "compose.yaml",
      "-f",
      "compose.media.yaml",
      "--profile",
      "media",
      action,
      "media-server",
      "media-source",
    ],
    { cwd: root, stdio: "pipe", timeout: 15000 },
  );
}

test("authenticated H.264 WebRTC playback and telemetry during a media outage", async ({
  page,
  request,
}) => {
  const viewer = process.env.OFN_VIEWER_TOKEN;
  if (!viewer) throw new Error("Missing viewer token");
  expect((await request.get("/api/v1/media/source")).status()).toBe(401);
  expect(
    (
      await request.post("/api/v1/media/whep", {
        headers: { "Content-Type": "application/sdp" },
        data: "v=0",
      })
    ).status(),
  ).toBe(401);

  await page.goto("/");
  await page.getByLabel("访问令牌").fill(viewer);
  await page.getByRole("button", { name: "进入监测台" }).click();
  await page.getByRole("button", { name: "Live Video" }).click();
  const panel = page.getByRole("region", { name: "实时视频" });
  await panel.getByRole("button", { name: "播放实时视频" }).click({
    timeout: 15000,
  });
  await expect(panel.getByRole("status")).toHaveText("正在播放", {
    timeout: 18000,
  });
  const video = panel.getByLabel("合成实时画面");
  await expect
    .poll(() =>
      video.evaluate((element: HTMLVideoElement) => ({
        width: element.videoWidth,
        decoded: element.getVideoPlaybackQuality().totalVideoFrames,
      })),
    )
    .toMatchObject({ width: 640, decoded: expect.any(Number) });
  await expect
    .poll(() =>
      video.evaluate(
        (element: HTMLVideoElement) =>
          element.getVideoPlaybackQuality().totalVideoFrames,
      ),
    )
    .toBeGreaterThan(10);
  await expect(panel.getByLabel("接收统计")).toContainText("640 × 360");

  const sequence = async () => {
    const response = await page.request.get("/api/v1/state");
    expect(response.ok()).toBe(true);
    const snapshot = await response.json();
    expect(snapshot.broker_connected).toBe(true);
    return snapshot.devices.find(
      (device: { device_id: string }) => device.device_id === "sim-01",
    ).sequence;
  };
  const before = await sequence();
  try {
    mediaService("stop");
    await expect(panel.getByRole("status")).toHaveText("流已中断", {
      timeout: 10000,
    });
    await expect.poll(sequence).toBeGreaterThan(before);
    expect((await page.request.get("/healthz")).ok()).toBe(true);
  } finally {
    mediaService("start");
  }
});
