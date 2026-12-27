import { test, expect } from "@playwright/test";

test.beforeEach(async ({ context, page }) => {
  // Observe actual WebRTC stats without adding a debug API to the product.
  await context.addInitScript(() => {
    const Native = window.RTCPeerConnection;
    window.__testPeers = [];
    window.RTCPeerConnection = class extends Native {
      constructor(...args) { super(...args); window.__testPeers.push(this); }
    };
  });
  await page.goto("/");
});

async function register(page) {
  await page.getByRole("button", { name: "전화기 연결", exact: true }).click();
  await expect(page.locator("#status")).toHaveText("연결됨");
}

async function mediaStats(page) {
  return page.evaluate(async () => {
    const pc = window.__testPeers.at(-1);
    if (!pc) return { connected: false, sent: 0, received: 0, energy: 0 };
    const report = await pc.getStats();
    let sent = 0, received = 0, energy = 0;
    for (const stats of report.values()) {
      if (stats.kind !== "audio" && stats.mediaType !== "audio") continue;
      if (stats.type === "outbound-rtp") sent += stats.packetsSent || 0;
      if (stats.type === "inbound-rtp") { received += stats.packetsReceived || 0; energy += stats.totalAudioEnergy || 0; }
    }
    return { connected: pc.connectionState === "connected", sent, received, energy };
  });
}

test("initial controls and mobile layout", async ({ page }) => {
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(page.locator("#call-router")).toBeDisabled();
  await expect(page.locator("#hangup")).toBeDisabled();
  await page.setViewportSize({ width: 375, height: 812 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("inquiry registration, audio, mute and hangup", async ({ page }) => {
  await register(page);
  await page.locator("#call-router").click();
  await expect(page.locator("#status")).toHaveText("통화 중");
  await expect.poll(async () => {
    const stats = await mediaStats(page);
    return stats.connected && stats.sent > 10 && stats.received > 10 && stats.energy > 0;
  }).toBe(true);
  await expect.poll(() => page.locator("#mic-level").evaluate((meter) => meter.value)).toBeGreaterThan(0);
  expect(await page.locator("#remote-audio").evaluate((audio) => !audio.paused)).toBe(true);
  await page.locator("#mute").click();
  await expect(page.locator("#mute")).toHaveAttribute("aria-pressed", "true");
  await expect.poll(() => page.locator("#mic-level").evaluate((meter) => meter.value)).toBe(0);
  await page.locator("#mute").click();
  await expect(page.locator("#mute")).toHaveAttribute("aria-pressed", "false");
  await page.locator("#hangup").click();
  await expect(page.locator("#status")).toHaveText("연결됨");
  await expect(page.locator("#call-router")).toBeEnabled();
});

test("inquiry prompt, caller audio, silence and remote hangup", async ({ page }) => {
  await register(page);
  await page.locator("#call-router").click();
  await expect(page.locator("#status")).toHaveText("통화 중");
  await expect.poll(async () => (await mediaStats(page)).energy).toBeGreaterThan(0);
  const answeredAt = Date.now();
  // The fixture speaks a Korean repair inquiry, then falls silent.
  await expect(page.locator("#status")).toHaveText("연결됨", { timeout: 40000 });
  expect(Date.now() - answeredAt).toBeGreaterThan(28000);
  await expect(page.locator("#events")).toContainText("통화가 종료되었습니다.");
  const transcript = page.locator("#transcript");
  await expect(transcript).toContainText("세탁기");
  await expect(transcript).toContainText("수리");
  await expect(transcript).not.toContainText("상담사");
  const classification = page.locator("#classification");
  await expect(classification).toContainText("세탁기 :");
  await expect(classification).toContainText("청소기 :");
  await expect(classification).toContainText("에어컨 :");
  await expect(classification).toContainText("기타/알 수 없음 :");
  await expect(classification.locator("div")).toHaveCount(4);
});

test("hanging up during speech discards the partial inquiry", async ({ page }) => {
  await register(page);
  await page.locator("#call-router").click();
  await expect(page.locator("#status")).toHaveText("통화 중");
  // The greeting is 6.963s and the microphone starts its inquiry at 8s.
  await page.waitForTimeout(8800);
  await page.locator("#hangup").click();
  await expect(page.locator("#status")).toHaveText("연결됨");
  await expect(page.locator("#transcript")).toContainText("완료된 녹음이 없습니다");
});

test("microphone denial is recoverable", async ({ page, context }) => {
  await context.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => { throw new DOMException("Denied", "NotAllowedError"); };
  });
  await page.reload();
  await register(page);
  await page.locator("#call-router").click();
  await expect(page.locator("#error")).toContainText("마이크 권한이 거부되었습니다");
  await expect(page.locator("#status")).toHaveText("연결됨");
  await expect(page.locator("#call-router")).toBeEnabled();
});

test("local credentials are uncached and foreign hosts/origins are refused", async ({ request }) => {
  const config = await request.get("/config.json");
  expect(config.headers()["cache-control"]).toContain("no-store");
  expect((await config.json()).username).toBe("1002");
  expect((await request.get("/config.json", { headers: { Host: "foreign.example" } })).status()).toBe(403);
  expect((await request.get("/scenarios", { headers: { Host: "foreign.example" } })).status()).toBe(403);
  expect((await request.get("/ws", { headers: { Origin: "https://foreign.example" } })).status()).toBe(403);
});

test("cancel while microphone access is pending", async ({ page, context }) => {
  await context.addInitScript(() => {
    const original = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (...args) => {
      await new Promise((resolve) => { window.__allowTestMicrophone = resolve; });
      return original(...args);
    };
  });
  await page.reload();
  await register(page);
  await page.locator("#call-router").click();
  await expect.poll(() => page.evaluate(() => Boolean(window.__allowTestMicrophone))).toBe(true);
  await page.locator("#hangup").click();
  await page.evaluate(() => window.__allowTestMicrophone());
  await expect(page.locator("#status")).toHaveText("연결됨");
  await page.waitForTimeout(1500);
  await expect(page.locator("#status")).toHaveText("연결됨");
  expect(await page.evaluate(() => window.__testPeers.every((pc) => pc.connectionState === "closed"))).toBe(true);
});

test("classification lookup failure preserves the received transcript", async ({ page }) => {
  let requests = 0;
  await page.route("**/inquiries/*", route => {
    requests++;
    return requests === 1
      ? route.fulfill({ json: { status: "done", scenario: "appliances", text: "세탁기가 고장났어요", classification: { status: "pending" } } })
      : route.fulfill({ status: 404 });
  });
  await register(page);
  await page.locator("#call-router").click();
  await expect(page.locator("#status")).toHaveText("통화 중");
  await page.locator("#hangup").click();
  await expect(page.locator("#classification")).toContainText("분류 결과가 만료");
  await expect(page.locator("#transcript")).toHaveText("세탁기가 고장났어요");
});

test("switching scenarios updates UI copy and renders dynamic category probabilities", async ({ page }) => {
  await page.route("**/scenarios", route => route.fulfill({
    json: {
      default: "appliances",
      scenarios: [
        {
          id: "appliances",
          name: "가전제품 고객센터",
          description: "가전 문의 안내",
          ui: { call_label: "문의 안내 테스트", call_hint: "제품과 문의를 말해 보세요.", example_inquiry: "세탁기 수리" },
          categories: [{ id: "washer", label: "세탁기", extension: "7101" }],
          unknown: { id: "unknown", label: "기타/알 수 없음" },
        },
        {
          id: "banking",
          name: "은행 고객센터",
          description: "카드·계좌 문의를 연결합니다.",
          ui: { call_label: "은행 문의 테스트", call_hint: "카드나 계좌 문의를 말해 보세요.", example_inquiry: "카드를 분실했어요." },
          categories: [
            { id: "card", label: "카드", extension: "7111" },
            { id: "account", label: "계좌", extension: "7112" },
          ],
          unknown: { id: "unknown", label: "기타/알 수 없음" },
        },
      ],
    },
  }));
  await page.route("**/inquiries/*", route => route.fulfill({
    json: {
      status: "done",
      scenario: "banking",
      text: "카드를 분실했어요",
      classification: {
        status: "done",
        category: "card",
        probabilities: { card: 0.92, account: 0.05, unknown: 0.03 },
      },
    },
  }));
  await page.reload();
  await expect(page.locator("#scenario")).toHaveValue("appliances");
  await page.locator("#scenario").selectOption("banking");
  await expect(page.locator("#scenario-description")).toHaveText("카드·계좌 문의를 연결합니다.");
  await expect(page.locator("#call-router-title")).toHaveText("은행 문의 테스트");
  await expect(page.locator("#example-inquiry")).toContainText("카드를 분실했어요.");

  await register(page);
  await page.locator("#call-router").click();
  await expect(page.locator("#status")).toHaveText("통화 중");
  await page.locator("#hangup").click();
  const classification = page.locator("#classification");
  await expect(classification).toContainText("카드 : 92%");
  await expect(classification).toContainText("계좌 : 5%");
  await expect(classification).toContainText("기타/알 수 없음 : 3%");
  await expect(classification.locator("div")).toHaveCount(3);
});
