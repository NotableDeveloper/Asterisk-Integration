import { test, expect } from "@playwright/test";
import fs from "node:fs/promises";

const recordingRoot = new URL("../../recordings/", import.meta.url);
test.use({ baseURL: "http://localhost:8081" });

test("record through Asterisk, publish WAV, replay and persist", async ({ page, request }) => {
  let key;
  let saved;
  page.on("websocket", socket => socket.on("framesent", frame => {
    const match = String(frame.payload).match(/X-Recording-Key: ([0-9a-f]{32})/i);
    if (match) key = match[1];
  }));
  try {
    await page.goto("/");
    await page.getByRole("button", { name: "녹음 시작", exact: true }).click();
    await expect(page.locator("#status")).toHaveText("녹음 중");
    await expect.poll(() => page.locator("#mic-level").evaluate(el => el.value)).toBeGreaterThan(0);
    // Real synthetic microphone RTP, not a browser upload or API fixture.
    await page.waitForTimeout(2500);
    const during = await (await request.get("/api/recordings")).json();
    expect(during.recordings.some(clip => clip.key === key)).toBe(false);
    await page.getByRole("button", { name: "녹음 종료 및 저장" }).click();
    await expect(page.locator("#notice")).toContainText("저장했습니다");
    expect(key).toMatch(/^[0-9a-f]{32}$/);
    const list = await (await request.get("/api/recordings")).json();
    saved = list.recordings.find(clip => clip.key === key);
    expect(saved).toBeTruthy();
    const response = await request.get(saved.url);
    expect(response.status()).toBe(200);
    const wav = await response.body();
    expect(wav.subarray(0, 4).toString()).toBe("RIFF");
    const fmt = wav.indexOf(Buffer.from("fmt "));
    expect(wav.readUInt16LE(fmt + 8)).toBe(1); // PCM
    expect(wav.readUInt16LE(fmt + 10)).toBe(1); // mono
    expect(wav.readUInt32LE(fmt + 12)).toBe(8000);
    expect(wav.readUInt16LE(fmt + 22)).toBe(16);
    const data = wav.indexOf(Buffer.from("data"));
    const pcm = wav.subarray(data + 8);
    expect(pcm.length).toBeGreaterThan(16000);
    expect(pcm.some(value => value !== 0)).toBe(true);
    const disk = await fs.readFile(new URL(saved.name, recordingRoot));
    expect(disk.equals(wav)).toBe(true);
    const range = await request.get(saved.url, { headers: { Range: "bytes=0-43" } });
    expect(range.status()).toBe(206);
    expect((await range.body()).equals(wav.subarray(0, 44))).toBe(true);
    await page.reload();
    const player = page.locator(`li[data-name="${saved.name}"] audio`);
    await player.evaluate(el => el.play());
    await expect.poll(() => player.evaluate(el => el.currentTime)).toBeGreaterThan(0);
    await player.evaluate(el => el.pause());
    await page.screenshot({ path: "/tmp/fcr-recording-webphone.png", fullPage: true });
    await page.setViewportSize({ width: 375, height: 812 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  } finally {
    // Delete only this test's recording, never other users' clips.
    if (saved) await fs.unlink(new URL(saved.name, recordingRoot));
  }
});

test("recorder rejects foreign origins, paths and writes", async ({ request }) => {
  expect((await request.get("/config.json", { headers: { Origin: "https://example.com" } })).status()).toBe(403);
  expect((await request.get("/api/recordings", { headers: { Host: "attacker.example" } })).status()).toBe(403);
  expect((await request.get("/recordings/.pending/secret.wav")).status()).toBe(404);
  expect((await request.get("/recordings/%2e%2e%2f.env")).status()).toBe(404);
  expect((await request.post("/api/recordings", { data: "no writes" })).status()).toBe(405);
});
