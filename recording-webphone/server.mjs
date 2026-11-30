import http from "node:http";
import { open, readdir, lstat } from "node:fs/promises";
import { constants } from "node:fs";
import path from "node:path";

const root = "/recordings";
const publicRoot = new URL("./public/", import.meta.url);
const password = process.env.SIP_PASSWORD;
if (!/^[a-zA-Z0-9]{24,}$/.test(password || "")) throw new Error("Valid SIP_PASSWORD required");
const clipPattern = /^rec-([0-9a-f]{32})-[A-Za-z0-9]{10}\.wav$/;
const allowedOrigins = new Set(["http://localhost:8081", "http://127.0.0.1:8081"]);

function allowed(req) {
  return /^(localhost|127\.0\.0\.1)(:8081)?$/.test(req.headers.host || "")
    && req.headers["sec-fetch-site"] !== "cross-site"
    && (!req.headers.origin || allowedOrigins.has(req.headers.origin));
}
function reply(res, status, value, type = "text/plain; charset=utf-8") {
  res.writeHead(status, { "Content-Type": type });
  res.end(value);
}
async function sendFile(req, res, filename, type) {
  const file = await open(filename, constants.O_RDONLY | constants.O_NOFOLLOW);
  const stat = await file.stat();
  if (!stat.isFile()) { await file.close(); return reply(res, 404, "Not found"); }
  let start = 0, end = stat.size - 1, status = 200;
  if (req.headers.range) {
    const match = /^bytes=(\d*)-(\d*)$/.exec(req.headers.range);
    if (match && (match[1] || match[2])) {
      start = match[1] ? Number(match[1]) : Math.max(0, stat.size - Number(match[2]));
      end = match[1] && match[2] ? Math.min(Number(match[2]), end) : end;
      status = 206;
    }
    if (!match || (!match[1] && !match[2]) || !Number.isSafeInteger(start) || !Number.isSafeInteger(end)
        || start < 0 || start > end || start >= stat.size) {
      await file.close();
      res.setHeader("Content-Range", `bytes */${stat.size}`);
      return reply(res, 416, "Invalid range");
    }
  }
  const headers = { "Content-Type": type, "Accept-Ranges": "bytes", "Content-Length": Math.max(0, end - start + 1) };
  if (status === 206) headers["Content-Range"] = `bytes ${start}-${end}/${stat.size}`;
  res.writeHead(status, headers);
  if (req.method === "HEAD" || stat.size === 0) { await file.close(); res.end(); return; }
  const stream = file.createReadStream({ start, end });
  stream.on("error", () => res.destroy());
  res.on("close", () => stream.destroy());
  stream.pipe(res);
}

const server = http.createServer(async (req, res) => {
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("X-Content-Type-Options", "nosniff");
  res.setHeader("Referrer-Policy", "no-referrer");
  res.setHeader("Permissions-Policy", "microphone=(self), camera=()");
  res.setHeader("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self' ws://localhost:8081 ws://127.0.0.1:8081; media-src 'self' blob:; img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'");
  if (!allowed(req)) return reply(res, 403, "Forbidden");
  if (!["GET", "HEAD"].includes(req.method)) return reply(res, 405, "Method not allowed");
  const pathname = new URL(req.url, "http://localhost:8081").pathname;
  try {
    if (pathname === "/health") return reply(res, 200, "ok\n");
    if (pathname === "/config.json") return reply(res, 200, JSON.stringify({ username: "1003", password }), "application/json");
    if (pathname === "/api/recordings") {
      const entries = await readdir(root, { withFileTypes: true });
      const clips = (await Promise.all(entries.filter(e => e.isFile() && clipPattern.test(e.name)).map(async e => {
        try {
          const stat = await lstat(path.join(root, e.name));
          if (!stat.isFile()) return null;
          return { name: e.name, key: clipPattern.exec(e.name)[1], bytes: stat.size,
            createdAt: stat.mtime.toISOString(), url: `/recordings/${e.name}` };
        } catch (error) { if (error.code === "ENOENT") return null; throw error; }
      }))).filter(Boolean).sort((a, b) => b.createdAt.localeCompare(a.createdAt));
      return reply(res, 200, JSON.stringify({ recordings: clips }), "application/json");
    }
    if (pathname.startsWith("/recordings/")) {
      const name = pathname.slice("/recordings/".length);
      if (!clipPattern.test(name)) return reply(res, 404, "Not found");
      return await sendFile(req, res, path.join(root, name), "audio/wav");
    }
    const assets = { "/": ["index.html", "text/html; charset=utf-8"], "/app.js": ["app.js", "text/javascript; charset=utf-8"], "/style.css": ["style.css", "text/css; charset=utf-8"] };
    if (!assets[pathname]) return reply(res, 404, "Not found");
    const [name, type] = assets[pathname];
    await sendFile(req, res, new URL(name, publicRoot), type);
  } catch (error) {
    if (res.headersSent) { res.destroy(); return; }
    reply(res, error.code === "ENOENT" || error.code === "ELOOP" ? 404 : 503, "File unavailable");
  }
});

// Same-origin SIP WebSocket proxy; never accept arbitrary upstream addresses.
server.on("upgrade", (req, socket, head) => {
  if (!allowed(req) || !allowedOrigins.has(req.headers.origin) || req.url !== "/ws") {
    socket.end("HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n"); return;
  }
  const upstream = http.request({ hostname: "asterisk", port: 8088, path: "/ws", headers: req.headers });
  upstream.setTimeout(10000, () => upstream.destroy());
  upstream.on("upgrade", (response, peer, peerHead) => {
    upstream.setTimeout(0);
    socket.write(`HTTP/1.1 101 Switching Protocols\r\n${response.rawHeaders.reduce((lines, item, i, all) => i % 2 ? lines : lines + `${item}: ${all[i + 1]}\r\n`, "")}\r\n`);
    if (peerHead.length) socket.write(peerHead);
    if (head.length) peer.write(head);
    socket.pipe(peer).pipe(socket);
    peer.on("error", () => socket.destroy());
    socket.on("error", () => peer.destroy());
    socket.on("close", () => peer.destroy());
    peer.on("close", () => socket.destroy());
  });
  upstream.on("response", () => socket.end("HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n"));
  upstream.on("error", () => socket.destroy());
  socket.on("error", () => upstream.destroy());
  socket.on("close", () => upstream.destroy());
  upstream.end();
});
server.listen(8081, "0.0.0.0", () => console.log("Recording phone listening on 8081"));
