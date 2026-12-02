import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import path from "node:path";
import { mkdtemp, mkdir, writeFile, rm } from "node:fs/promises";
import { once } from "node:events";
import { gunzipSync } from "node:zlib";
import { createBuiltServer } from "../scripts/serve-built.mjs";

async function listen(server, t) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(async () => { server.closeAllConnections(); await new Promise((resolve) => server.close(resolve)); });
  return `http://127.0.0.1:${server.address().port}`;
}

function request(url, { method = "GET", headers = {}, body } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request(url, { method, headers, agent: false }, (res) => {
      const chunks = [];
      res.on("data", (chunk) => chunks.push(chunk));
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks) }));
    });
    req.on("error", reject);
    req.end(body);
  });
}

async function fixture(t, upstream) {
  const base = path.resolve(".runtime/tests");
  await mkdir(base, { recursive: true });
  const directory = await mkdtemp(path.join(base, "built-"));
  t.after(async () => {
    assert.ok(directory.startsWith(base + path.sep));
    await rm(directory, { recursive: true, force: true });
  });
  const root = path.join(directory, "dist");
  await mkdir(path.join(root, "assets"), { recursive: true });
  await writeFile(path.join(directory, "private.json"), '{"secret":"outside-root"}');
  const html = '<html><div id="root"></div>' + "content ".repeat(100) + "</html>";
  await writeFile(path.join(root, "index.html"), html);
  await writeFile(path.join(root, "assets", "index-hash.js"), 'export const value="built";');
  const server = await createBuiltServer({ root, upstream });
  return { base: await listen(server, t), html };
}

test("built frontend: SPA navigation, cache validation, compression and HEAD", async (t) => {
  const f = await fixture(t);
  const page = await request(f.base + "/products/example");
  assert.equal(page.status, 200);
  assert.equal(page.body.toString(), f.html);
  assert.equal(page.headers["cache-control"], "no-cache");
  const cached = await request(f.base + "/products/example", { headers: { "if-none-match": page.headers.etag } });
  assert.equal(cached.status, 304);
  const compressed = await request(f.base + "/", { headers: { "accept-encoding": "gzip" } });
  assert.equal(compressed.headers["content-encoding"], "gzip");
  assert.equal(gunzipSync(compressed.body).toString(), f.html);
  const identity = await request(f.base + "/", { headers: { "accept-encoding": "br;q=0,gzip;q=0" } });
  assert.equal(identity.headers["content-encoding"], undefined);
  assert.equal(identity.body.toString(), f.html);
  const head = await request(f.base + "/", { method: "HEAD" });
  assert.equal(head.status, 200);
  assert.equal(head.body.length, 0);
  assert.equal(Number(head.headers["content-length"]), Buffer.byteLength(f.html));
});

test("built frontend: missing assets and path traversal never return private files", async (t) => {
  const f = await fixture(t);
  for (const route of ["/assets/missing.js", "/..%2fprivate.json", "/assets/..%2f..%2fprivate.json"]) {
    const response = await request(f.base + route);
    assert.equal(response.status, 404, route);
    assert.ok(!response.body.includes("outside-root"));
  }
  const asset = await request(f.base + "/assets/index-hash.js");
  assert.equal(asset.status, 200);
  assert.match(asset.headers["cache-control"], /immutable/);
});

test("built frontend: API proxy retains session routing, CSRF and error status", async (t) => {
  let received;
  const api = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    received = { headers: req.headers, url: req.url, method: req.method, body: Buffer.concat(chunks).toString() };
    res.writeHead(409, { "Content-Type": "application/json", "Set-Cookie": ["sessionid_staff=rotated; HttpOnly", "csrftoken_staff=next"] });
    res.end('{"code":"PRICE_CHANGED"}');
  });
  const upstream = await listen(api, t);
  const f = await fixture(t, upstream);
  const response = await request(f.base + "/api/v1/orders/?store=1", { method: "POST", body: '{"items":[]}', headers: {
    host: "localhost:5174", origin: "http://localhost:5174", cookie: "sessionid_staff=existing",
    "x-csrftoken": "csrf", "content-type": "application/json", "x-forwarded-for": "untrusted",
  } });
  assert.equal(response.status, 409);
  assert.equal(received.url, "/api/v1/orders/?store=1");
  assert.equal(received.headers.host, "localhost:5174");
  assert.equal(received.headers.origin, "http://localhost:5174");
  assert.equal(received.headers.cookie, "sessionid_staff=existing");
  assert.equal(received.headers["x-csrftoken"], "csrf");
  assert.equal(received.headers["x-forwarded-for"], undefined);
  assert.equal(received.body, '{"items":[]}');
  assert.equal(response.headers["set-cookie"].length, 2);
  assert.equal(JSON.parse(response.body).code, "PRICE_CHANGED");
});
