import { SimpleUser } from "sip.js/lib/platform/web/index.js";

const $ = id => document.getElementById(id);
let phase = "idle";
let active;
let audioContext;
let meterSource;
let meterFrame;
let timer;
let listVersion = 0;

function setPhase(value) {
  phase = value;
  $("start").disabled = value !== "idle";
  $("stop").disabled = value !== "recording";
  $("status").textContent = { idle: "준비됨", connecting: "연결 중", recording: "녹음 중", saving: "저장 확인 중" }[value];
  $("record-dot").classList.toggle("active", value === "recording");
  $("instruction").textContent = { idle: "시작 버튼을 누르면 마이크에 연결합니다.", connecting: "마이크를 허용하고 잠시 기다려 주세요.", recording: "지금 말씀해 주세요.", saving: "녹음을 마무리하고 있습니다." }[value];
}
function error(message = "") { $("error").textContent = message; $("error").hidden = !message; }
function stopMeter() {
  clearInterval(timer);
  cancelAnimationFrame(meterFrame);
  meterSource?.disconnect(); meterSource = undefined;
  $("mic-level").value = 0;
}
function startMeter(session) {
  session.started = Date.now();
  timer = setInterval(() => {
    const seconds = Math.floor((Date.now() - session.started) / 1000);
    $("timer").value = `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
  }, 250);
  const stream = session.user.localMediaStream;
  if (!stream) return;
  const analyser = audioContext.createAnalyser();
  analyser.fftSize = 256;
  meterSource = audioContext.createMediaStreamSource(stream);
  meterSource.connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  function draw() {
    analyser.getFloatTimeDomainData(samples);
    $("mic-level").value = Math.min(1, Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length) * 6);
    meterFrame = requestAnimationFrame(draw);
  }
  draw();
}

async function refresh() {
  const version = ++listVersion;
  try {
    const response = await fetch("/api/recordings", { cache: "no-store", signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error("녹음 목록을 가져오지 못했습니다. 새로고침을 눌러 주세요.");
    const { recordings } = await response.json();
    if (version !== listVersion) return recordings;
    $("list-error").hidden = true;
    $("empty").hidden = recordings.length > 0;
    $("count").textContent = recordings.length;
    const list = $("recordings");
    // Preserve existing audio elements so refreshing does not interrupt playback.
    const existing = new Map([...list.children].map(item => [item.dataset.name, item]));
    const names = new Set(recordings.map(clip => clip.name));
    for (const item of [...list.children]) if (!names.has(item.dataset.name)) item.remove();
    for (const [index, clip] of recordings.entries()) {
      let item = existing.get(clip.name);
      if (!item) {
        item = document.createElement("li"); item.className = "clip"; item.dataset.name = clip.name;
        const top = document.createElement("div"); top.className = "clip-top";
        const time = document.createElement("time"); time.dateTime = clip.createdAt;
        time.textContent = new Date(clip.createdAt).toLocaleString("ko-KR", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
        const link = document.createElement("a"); link.href = clip.url; link.download = clip.name; link.textContent = "WAV 저장";
        top.append(time, link);
        const filename = document.createElement("p"); filename.className = "filename";
        filename.textContent = `${clip.name} · ${(clip.bytes / 1024).toFixed(1)} KB`;
        const player = document.createElement("audio"); player.controls = true; player.preload = "none"; player.src = clip.url;
        player.setAttribute("aria-label", `${time.textContent} 녹음 재생`);
        player.addEventListener("play", () => {
          if (phase !== "idle") { player.pause(); return; }
          document.querySelectorAll(".clip audio").forEach(other => { if (other !== player) other.pause(); });
        });
        item.append(top, filename, player);
      }
      if (list.children[index] !== item) list.insertBefore(item, list.children[index] || null);
    }
    return recordings;
  } catch (e) {
    $("list-error").textContent = e.message || "녹음 목록을 가져오지 못했습니다.";
    $("list-error").hidden = false;
    throw e;
  }
}

async function finish(session) {
  if (session.finished) return;
  session.finished = true;
  stopMeter();
  setPhase(session.answered ? "saving" : "idle");
  void session.user?.disconnect().catch(() => {});
  if (!session.answered) {
    error("녹음을 시작하지 못했습니다. 마이크 권한과 전화 서버 연결을 확인해 주세요.");
    return;
  }
  $("notice").textContent = "녹음 파일의 저장을 확인하고 있습니다…";
  // Abrupt WebSocket loss may need Asterisk's RTP timeout before the WAV is finalized.
  for (let attempt = 0; attempt < 45; attempt++) {
    try {
      const clips = await refresh();
      if (clips.some(clip => clip.key === session.key)) {
        $("notice").textContent = "저장했습니다. 오른쪽 녹음 목록에서 다시 들어보세요.";
        setPhase("idle"); return;
      }
    } catch { /* Keep waiting for finalization; the list exposes its own error. */ }
    await new Promise(resolve => setTimeout(resolve, 1000));
  }
  error("저장을 확인하지 못했습니다. 잠시 후 목록을 새로고침해 주세요.");
  $("notice").textContent = "통화는 종료되었습니다.";
  setPhase("idle");
}

$("start").addEventListener("click", async () => {
  if (phase !== "idle") return;
  error();
  document.querySelectorAll(".clip audio").forEach(player => player.pause());
  $("timer").value = "00:00";
  $("notice").textContent = "한 번에 최대 2분까지 녹음할 수 있습니다.";
  setPhase("connecting");
  const session = { key: crypto.randomUUID().replaceAll("-", ""), answered: false, finished: false };
  active = session;
  let registrationTimer;
  try {
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) throw new Error("이 컴퓨터의 http://localhost:8081에서 열어 주세요.");
    audioContext ??= new AudioContext(); await audioContext.resume();
    const response = await fetch("/config.json", { signal: AbortSignal.timeout(5000) });
    if (!response.ok) throw new Error("전화 설정을 가져오지 못했습니다.");
    const config = await response.json();
    let registered, registrationFailed;
    const registration = new Promise((resolve, reject) => { registered = resolve; registrationFailed = reject; });
    // Attach rejection handling before starting network operations.
    registration.catch(() => {});
    session.user = new SimpleUser(`ws://${location.host}/ws`, {
      aor: `sip:${config.username}@localhost`,
      media: { constraints: { audio: true, video: false }, remote: { audio: $("remote-audio") } },
      reconnectionAttempts: 0,
      userAgentOptions: {
        authorizationUsername: config.username, authorizationPassword: config.password,
        displayName: "Recording Phone", logBuiltinEnabled: false,
        sessionDescriptionHandlerFactoryOptions: { peerConnectionConfiguration: { iceServers: [] } },
      },
      delegate: {
        onRegistered() { registered(); },
        onServerDisconnect() { registrationFailed(new Error("전화 서버 연결이 끊어졌습니다.")); if (!session.finished) void finish(session); },
        onCallAnswered() {
          if (session.finished) { void session.user.hangup().catch(() => {}); return; }
          session.answered = true; setPhase("recording"); startMeter(session);
        },
        onCallHangup() { void finish(session); },
        onCallReceived() { void session.user.decline(); },
      },
    });
    registrationTimer = setTimeout(() => registrationFailed(new Error("전화기 연결 시간이 초과되었습니다.")), 10000);
    await session.user.connect(); await session.user.register(); await registration;
    clearTimeout(registrationTimer);
    if (session.finished) return;
    await session.user.call("sip:7200@localhost", { extraHeaders: [`X-Recording-Key: ${session.key}`] });
  } catch (e) {
    session.finished = true;
    await session.user?.disconnect().catch(() => {});
    stopMeter(); setPhase("idle");
    error(e.name === "NotAllowedError" ? "마이크 권한을 허용한 뒤 다시 시작해 주세요." : e.message || "녹음을 시작하지 못했습니다.");
  } finally { clearTimeout(registrationTimer); }
});
$("stop").addEventListener("click", async () => {
  if (phase !== "recording") return;
  const session = active;
  setPhase("saving");
  try { await session.user.hangup(); }
  catch { error("통화 종료 응답을 받지 못했습니다. 저장 상태를 확인합니다."); }
  finally { void finish(session); }
});
$("refresh").addEventListener("click", () => { void refresh().catch(() => {}); });
window.addEventListener("pagehide", () => { void active?.user?.hangup().catch(() => {}); void active?.user?.disconnect().catch(() => {}); });
void refresh().catch(() => {});
