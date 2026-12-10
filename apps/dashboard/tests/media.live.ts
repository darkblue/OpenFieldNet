import { execFileSync } from "node:child_process";
import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

const root = fileURLToPath(new URL("../../..", import.meta.url));

function mediaService(
  action: "stop" | "start",
  services = ["media-server", "media-source"],
) {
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
      ...services,
    ],
    { cwd: root, stdio: "pipe", timeout: 15000 },
  );
}

test("authenticated H.264 WebRTC playback and telemetry during a media outage", async ({
  page,
  request,
}, testInfo) => {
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
  async function snapshot() {
    const begin = performance.now();
    const response = await page.request.get("/api/v1/state");
    const dashboardRttMs = performance.now() - begin;
    expect(response.ok()).toBe(true);
    const snapshot = await response.json();
    expect(snapshot.broker_connected).toBe(true);
    const device = snapshot.devices.find(
      (entry: { device_id: string }) => entry.device_id === "sim-01",
    );
    return {
      sequence: device.sequence as number,
      dashboardRttMs,
      receiveAgeMs:
        Date.parse(snapshot.server_time) - Date.parse(device.received_at),
      observationAgeMs:
        Date.parse(snapshot.server_time) - Date.parse(device.captured_at),
    };
  }

  async function sample() {
    const samples = [];
    for (let i = 0; i < 8; i++) {
      samples.push(await snapshot());
      await new Promise((resolve) => setTimeout(resolve, 400));
    }
    return samples;
  }

  function resources() {
    return execFileSync(
      "docker",
      [
        "stats",
        "--no-stream",
        "--format",
        "{{json .}}",
        "openfieldnet-api-1",
        "openfieldnet-broker-1",
        "openfieldnet-media-server-1",
      ],
      { cwd: root, encoding: "utf8", timeout: 7000 },
    )
      .trim()
      .split("\n")
      .map((row) => JSON.parse(row));
  }

  let baseline, baselineResources;
  try {
    mediaService("stop", ["media-source"]);
    await expect(panel.getByText(/来源不可用/)).toBeVisible();
    baseline = await sample();
    baselineResources = resources();
  } finally {
    mediaService("start", ["media-source"]);
  }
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

  const statistics = panel.getByLabel("接收统计");
  const readReceiver = () =>
    statistics.evaluate((element: HTMLElement) => ({
      bytes: Number(element.dataset.bytes),
      frames: Number(element.dataset.frames),
      at: Number(element.dataset.statsTime),
      lost:
        element.dataset.lost === undefined
          ? null
          : Number(element.dataset.lost),
      dropped:
        element.dataset.dropped === undefined
          ? null
          : Number(element.dataset.dropped),
    }));
  const start = await readReceiver();
  const concurrent = await sample();
  const end = await readReceiver();
  const seconds = (end.at - start.at) / 1000;
  const byteDelta = end.bytes - start.bytes;
  const frameDelta = end.frames - start.frames;
  expect(seconds).toBeGreaterThan(0);
  expect(byteDelta).toBeGreaterThan(0);
  expect(frameDelta).toBeGreaterThan(0);
  const media = {
    seconds,
    byteDelta,
    frameDelta,
    bitrate_bps: (byteDelta * 8) / seconds,
    frames_per_second: frameDelta / seconds,
    rtp_packets_lost:
      end.lost === null || start.lost === null ? null : end.lost - start.lost,
    receiver_frames_dropped:
      end.dropped === null || start.dropped === null
        ? null
        : end.dropped - start.dropped,
    capture_to_display_ms: null,
  };
  const activeResources = resources();
  const before = (await snapshot()).sequence;
  const outageStarted = performance.now();
  let interruptionMs: number;
  try {
    mediaService("stop");
    await expect(panel.getByRole("status")).toHaveText("流已中断", {
      timeout: 10000,
    });
    interruptionMs = performance.now() - outageStarted;
    await expect
      .poll(async () => (await snapshot()).sequence)
      .toBeGreaterThan(before);
    expect((await page.request.get("/healthz")).ok()).toBe(true);
  } finally {
    mediaService("start");
  }
  const report = {
    provenance: "measured on one isolated GitHub Actions Linux runner",
    telemetry_only: baseline,
    telemetry_with_video: concurrent,
    baseline_resources: baselineResources,
    active_resources: activeResources,
    presentation_interruption_observed_ms: interruptionMs,
    media,
  };
  writeFileSync(
    testInfo.outputPath("media-competition.json"),
    JSON.stringify(report, null, 2),
  );
  console.log("MEDIA_COMPETITION " + JSON.stringify(report));
});
