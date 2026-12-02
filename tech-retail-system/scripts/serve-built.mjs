import http from "node:http";
import path from "node:path";
import { readdir, readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { parseArgs } from "node:util";
import { pathToFileURL } from "node:url";
import cluster from "node:cluster";

const types = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
};
const hopByHop = ["connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"];

function cleanHeaders(input) {
  const headers = { ...input };
  const named = String(headers.connection || "").split(",").map((x) => x.trim().toLowerCase());
  for (const name of [...hopByHop, ...named]) delete headers[name];
  return headers;
}

export async function createBuiltServer({ root, upstream = "http://127.0.0.1:8000", proxySockets = 16 }) {
  const target = new URL(upstream);
  if (target.protocol !== "http:") throw new Error("The local API upstream must use http://");
  const assets = new Map();
  async function load(directory, prefix = "") {
    for (const entry of await readdir(directory, { withFileTypes: true })) {
      const name = `${prefix}/${entry.name}`;
      if (entry.isDirectory()) await load(path.join(directory, entry.name), name);
      else if (entry.isFile()) {
        const buffer = await readFile(path.join(directory, entry.name));
        const type = types[path.extname(entry.name)] || "application/octet-stream";
        const variants = { identity: buffer };
        if (/text|javascript|json|svg/.test(type) && buffer.length > 256) {
          variants.br = brotliCompressSync(buffer);
          variants.gzip = gzipSync(buffer);
        }
        assets.set(name, { type, variants: Object.fromEntries(Object.entries(variants).map(([encoding, body]) =>
          [encoding, { body, etag: '"' + createHash("sha256").update(body).digest("hex").slice(0, 24) + '"' }])) });
      }
    }
  }
  await load(path.resolve(root));
  if (!assets.has("/index.html")) throw new Error("Missing index.html. Run npm run build first.");
  const agent = new http.Agent({ keepAlive: true, maxSockets: proxySockets, maxFreeSockets: proxySockets });
  const server = http.createServer((request, response) => {
    let pathname;
    try { pathname = decodeURIComponent(new URL(request.url, "http://localhost").pathname); }
    catch { response.writeHead(400).end(); return; }
    if (pathname === "/api" || pathname.startsWith("/api/")) {
      const headers = cleanHeaders(request.headers);
      // Keep Host/Origin/Cookie for the existing customer/staff session routing.
      // Do not accept a browser-supplied proxy identity.
      for (const name of ["forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip"]) delete headers[name];
      const proxy = http.request({ hostname: target.hostname, port: target.port || 80,
        path: target.pathname.replace(/\/$/, "") + request.url,
        method: request.method, headers, agent }, (upstreamResponse) => {
        response.writeHead(upstreamResponse.statusCode, cleanHeaders(upstreamResponse.headers));
        upstreamResponse.on("error", () => response.destroy());
        upstreamResponse.pipe(response);
      });
      proxy.setTimeout(90000, () => proxy.destroy(new Error("API response timeout")));
      proxy.on("error", () => {
        if (!response.headersSent) response.writeHead(502, { "Content-Type": "application/json" }).end(JSON.stringify({ code: "API_UNAVAILABLE", message: "API chưa phản hồi. Vui lòng thử lại." }));
        else response.destroy();
      });
      request.on("aborted", () => proxy.destroy());
      request.pipe(proxy);
      return;
    }
    if (request.method !== "GET" && request.method !== "HEAD") {
      response.writeHead(405, { Allow: "GET, HEAD" }).end(); return;
    }
    let asset = assets.get(pathname);
    if (!asset && (pathname === "/" || !path.posix.extname(pathname))) asset = assets.get("/index.html");
    if (!asset) { response.writeHead(404).end(); return; }
    const accepted = new Map(String(request.headers["accept-encoding"] || "").split(",").map((part) => {
      const [name, ...parameters] = part.trim().toLowerCase().split(";");
      const value = parameters.find((p) => p.trim().startsWith("q="));
      const quality = value ? Number(value.trim().slice(2)) : 1;
      return [name, Number.isFinite(quality) ? Math.max(0, Math.min(1, quality)) : 0];
    }));
    const quality = (encoding) => accepted.get(encoding) ?? accepted.get("*") ?? 0;
    const compressed = ["br", "gzip"].filter((name) => asset.variants[name] && quality(name) > 0)
      .sort((a, b) => quality(b) - quality(a));
    const encoding = compressed[0] || "identity";
    if (encoding === "identity" && accepted.get("identity") === 0) { response.writeHead(406).end(); return; }
    const { body, etag } = asset.variants[encoding];
    const headers = { "Content-Type": asset.type, ETag: etag, Vary: "Accept-Encoding",
      "Cache-Control": pathname.startsWith("/assets/") ? "public, max-age=31536000, immutable" : "no-cache" };
    if (encoding !== "identity") headers["Content-Encoding"] = encoding;
    if (request.headers["if-none-match"] === etag) { response.writeHead(304, headers).end(); return; }
    response.writeHead(200, { ...headers, "Content-Length": body.length });
    response.end(request.method === "HEAD" ? undefined : body);
  });
  server.on("close", () => agent.destroy());
  return server;
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  const { values } = parseArgs({ options: {
    root: { type: "string", default: "fe/dist" },
    port: { type: "string", default: "5173" },
    upstream: { type: "string", default: process.env.API_PROXY_TARGET || "http://127.0.0.1:8000" },
    workers: { type: "string", default: "2" },
  } });
  const port = Number(values.port);
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error("Invalid port");
  const workers = Number(values.workers);
  if (!Number.isInteger(workers) || workers < 1 || workers > 4) throw new Error("Use 1–4 frontend workers");
  if (workers > 1 && cluster.isPrimary) {
    // Keep accepting connections while workers write/compress HTTP responses.
    cluster.schedulingPolicy = cluster.SCHED_RR;
    for (let index = 0; index < workers; index++) cluster.fork();
    cluster.on("exit", (worker, code, signal) => {
      if (worker.exitedAfterDisconnect) return;
      console.error(`Frontend worker exited (${signal || code}). Stopping this frontend.`);
      for (const sibling of Object.values(cluster.workers)) sibling?.kill();
      process.exitCode = code || 1;
    });
  } else {
    if (cluster.isWorker) process.on("disconnect", () => process.exit(0));
    const server = await createBuiltServer(values);
    server.listen({ host: "127.0.0.1", port, backlog: 4096 }, () => console.log(`Built frontend: http://localhost:${port}`));
  }
}
