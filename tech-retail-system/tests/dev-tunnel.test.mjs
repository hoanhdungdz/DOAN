import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import http from "node:http";
import { once } from "node:events";
import { fileURLToPath } from "node:url";
import { configureTunnelProxy, tunnelOrigin } from "../scripts/dev-tunnel.mjs";

test("tunnel origin rejects credentials, paths, ports and insecure origins", () => {
  assert.equal(tunnelOrigin(), null);
  assert.equal(tunnelOrigin("https://localhost:5173").host, "localhost:5173");
  assert.equal(tunnelOrigin("https://127.0.0.1:5173").host, "127.0.0.1:5173");
  assert.equal(
    tunnelOrigin("https://demo.trycloudflare.com").host,
    "demo.trycloudflare.com",
  );
  for (const value of [
    "http://demo.example",
    "https://localhost",
    "https://localhost:5174",
    "https://127.0.0.1",
    "https://127.0.0.1:5174",
    "http://127.0.0.1:5173",
    "https://user:secret@demo.example",
    "https://demo.example/",
    "https://demo.example:443",
    "https://demo.example:5173",
    "https://demo.example/path",
    "https://demo.example?x=1",
    "https://demo.example#x",
    "https://demo.example\\evil",
    "https://demo.example\n",
  ]) {
    assert.throws(() => tunnelOrigin(value), undefined, value);
  }
});

test("local HTTPS scheme comes from the TLS socket, never a supplied header", () => {
  for (const configuredHost of ["localhost:5173", "127.0.0.1:5173"]) {
    const proxy = new EventEmitter();
    configureTunnelProxy(proxy, tunnelOrigin("https://" + configuredHost));
    for (const [host, encrypted, expected] of [
      [configuredHost, true, "https"],
      [configuredHost, false, undefined],
      ["localhost:5174", true, undefined],
      ["attacker.example", true, undefined],
      [
        configuredHost === "localhost:5173"
          ? "127.0.0.1:5173"
          : "localhost:5173",
        true,
        undefined,
      ],
    ]) {
      const headers = { "x-forwarded-proto": "https" };
      proxy.emit(
        "proxyReq",
        {
          removeHeader: (name) => delete headers[name.toLowerCase()],
          setHeader: (name, value) => {
            headers[name.toLowerCase()] = value;
          },
        },
        {
          headers: { host, "x-forwarded-proto": "https" },
          socket: { encrypted },
        },
      );
      assert.equal(headers["x-forwarded-proto"], expected);
    }
  }
});

test("HTTP/2 authority becomes upstream Host; conflicting authorities cannot claim HTTPS", () => {
  const proxy = new EventEmitter();
  configureTunnelProxy(proxy, tunnelOrigin("https://127.0.0.1:5173"));
  for (const [input, expected] of [
    [{ ":authority": "127.0.0.1:5173" }, "https"],
    [{ host: "127.0.0.1:5173", ":authority": "attacker.example" }, undefined],
    [{ host: "attacker.example", ":authority": "127.0.0.1:5173" }, undefined],
  ]) {
    const headers = {};
    proxy.emit(
      "proxyReq",
      {
        removeHeader: (name) => delete headers[name.toLowerCase()],
        setHeader: (name, value) => {
          headers[name.toLowerCase()] = value;
        },
      },
      { headers: input, socket: { encrypted: true } },
    );
    assert.equal(headers["x-forwarded-proto"], expected);
    if (expected) assert.equal(headers.host, "127.0.0.1:5173");
  }
});

test("actual Vite proxy preserves tunnel Host/HTTPS and blocks unregistered hosts", async (t) => {
  const { createServer } = await import("vite");
  const upstream = http.createServer((req, res) => {
    res.setHeader("Content-Type", "application/json");
    res.end(
      JSON.stringify({
        host: req.headers.host,
        scheme: req.headers["x-forwarded-proto"] || null,
      }),
    );
  });
  upstream.listen(0, "127.0.0.1");
  await once(upstream, "listening");
  const previous = {
    origin: process.env.DEV_PUBLIC_ORIGIN,
    upstream: process.env.API_PROXY_TARGET,
  };
  process.env.DEV_PUBLIC_ORIGIN = "https://demo.trycloudflare.com";
  process.env.API_PROXY_TARGET = `http://127.0.0.1:${upstream.address().port}`;
  let vite;
  t.after(async () => {
    if (vite) await vite.close();
    upstream.closeAllConnections();
    await new Promise((resolve) => upstream.close(resolve));
    for (const [name, value] of [
      ["DEV_PUBLIC_ORIGIN", previous.origin],
      ["API_PROXY_TARGET", previous.upstream],
    ]) {
      if (value === undefined) delete process.env[name];
      else process.env[name] = value;
    }
  });
  vite = await createServer({
    root: fileURLToPath(new URL("../fe", import.meta.url)),
    configFile: fileURLToPath(new URL("../fe/vite.config.js", import.meta.url)),
    server: {
      port: 0,
      host: "127.0.0.1",
      strictPort: true,
      hmr: false,
      watch: null,
    },
    logLevel: "error",
  });
  await vite.listen();
  const request = (host) =>
    new Promise((resolve, reject) => {
      const req = http.get(
        {
          hostname: "127.0.0.1",
          port: vite.httpServer.address().port,
          path: "/api/probe",
          headers: { host, "x-forwarded-proto": "https" },
        },
        (res) => {
          let body = "";
          res.on("data", (part) => {
            body += part;
          });
          res.on("end", () => resolve({ status: res.statusCode, body }));
        },
      );
      req.on("error", reject);
    });
  const publicResponse = await request("demo.trycloudflare.com");
  assert.equal(publicResponse.status, 200);
  assert.deepEqual(JSON.parse(publicResponse.body), {
    host: "demo.trycloudflare.com",
    scheme: "https",
  });
  const localResponse = await request("localhost:5173");
  assert.equal(localResponse.status, 200);
  assert.deepEqual(JSON.parse(localResponse.body), {
    host: "localhost:5173",
    scheme: null,
  });
  assert.equal((await request("attacker.example")).status, 403);
});

test("proxy strips forwarded identities and accepts HTTPS only on exact configured host", () => {
  const proxy = new EventEmitter();
  configureTunnelProxy(proxy, tunnelOrigin("https://demo.trycloudflare.com"));
  for (const [host, scheme, expected] of [
    ["demo.trycloudflare.com", "https", "https"],
    ["demo.trycloudflare.com", "http", undefined],
    ["demo.trycloudflare.com", "https,http", undefined],
    ["demo.trycloudflare.com.attacker.example", "https", undefined],
    ["demo.trycloudflare.com:5173", "https", undefined],
    ["localhost:5173", "https", undefined],
  ]) {
    const headers = {
      host,
      "x-forwarded-proto": scheme,
      "x-forwarded-host": "attacker.example",
      forwarded: "proto=https",
      "x-forwarded-for": "1.2.3.4",
      "x-real-ip": "1.2.3.4",
      cookie: "sessionid=example",
    };
    proxy.emit(
      "proxyReq",
      {
        removeHeader: (name) => delete headers[name.toLowerCase()],
        setHeader: (name, value) => {
          headers[name.toLowerCase()] = value;
        },
      },
      { headers: { ...headers } },
    );
    assert.equal(headers["x-forwarded-proto"], expected, host);
    assert.equal(headers["x-forwarded-host"], undefined);
    assert.equal(headers.forwarded, undefined);
    assert.equal(headers["x-forwarded-for"], undefined);
    assert.equal(headers["x-real-ip"], undefined);
    assert.equal(headers.cookie, "sessionid=example");
    assert.equal(headers.host, host);
  }
});
