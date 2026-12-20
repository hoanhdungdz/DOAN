import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { PassThrough } from "node:stream";
import {
  mkdtempSync,
  mkdirSync,
  writeFileSync,
  readFileSync,
  existsSync,
  rmSync,
} from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import {
  startVnpayIpn,
  ipnUrl,
  findTunnelOrigin,
  ipnReady,
} from "../scripts/start-vnpay-ipn.mjs";

const origin = "https://current-ipn-example.trycloudflare.com";
test("IPN probe distinguishes DNS, HTTP and unexpected response failures", async () => {
  const messages = [];
  const record = (message) => messages.push(message);
  const dnsFailure = async () => {
    throw new TypeError("fetch failed", { cause: { code: "ENOTFOUND" } });
  };
  assert.equal(
    await ipnReady(ipnUrl(origin), dnsFailure, undefined, record),
    false,
  );
  assert.match(messages.at(-1), /DNS ENOTFOUND/);
  assert.equal(
    await ipnReady(
      ipnUrl(origin),
      async () => new Response("", { status: 502 }),
      undefined,
      record,
    ),
    false,
  );
  assert.equal(messages.at(-1), "HTTP 502");
  assert.equal(
    await ipnReady(
      ipnUrl(origin),
      async () => Response.json({ RspCode: "00" }),
      undefined,
      record,
    ),
    false,
  );
  assert.match(messages.at(-1), /expected RspCode 97/);
  assert.equal(
    await ipnReady(
      ipnUrl(origin),
      async () => Response.json({ RspCode: "97" }),
      undefined,
      record,
    ),
    true,
  );
});
function fixture(t) {
  const root = mkdtempSync(path.join(tmpdir(), "retail-ipn-"));
  assert.equal(path.dirname(root), path.resolve(tmpdir()));
  const runtime = path.join(root, ".runtime/vnpay-ipn");
  mkdirSync(runtime, { recursive: true });
  mkdirSync(path.join(root, ".runtime/tools"));
  writeFileSync(
    path.join(
      root,
      ".runtime/tools",
      process.platform === "win32" ? "cloudflared.exe" : "cloudflared",
    ),
    "test fixture, never executed",
  );
  t.after(() => rmSync(root, { recursive: true, force: true }));
  let spawns = 0,
    kills = 0;
  let child;
  const spawnTunnel = (exe, args, options) => {
    spawns++;
    assert.equal(args.at(-1), "http://127.0.0.1:8010");
    assert.equal(options.windowsHide, true);
    child = Object.assign(new EventEmitter(), {
      stdout: new PassThrough(),
      stderr: new PassThrough(),
      pid: 999999,
      exitCode: null,
      signalCode: null,
    });
    child.kill = () => {
      kills++;
      child.signalCode = "SIGTERM";
      child.emit("exit", null, "SIGTERM");
    };
    queueMicrotask(() => {
      child.stderr.write("Your quick Tunnel " + origin.slice(0, 23));
      child.stderr.write(origin.slice(23) + " |\n");
    });
    return child;
  };
  const fetcher = async (url) =>
    new Response(
      JSON.stringify({ RspCode: "97", Message: "Invalid signature" }),
      { status: url.endsWith("/features/") ? 404 : 200 },
    );
  return {
    root,
    runtime,
    options: { root, spawnTunnel, fetcher, log: () => {}, timeoutMs: 2000 },
    get spawns() {
      return spawns;
    },
    get kills() {
      return kills;
    },
    get child() {
      return child;
    },
  };
}

test("Cloudflare parser accepts split log output and rejects unrelated or altered destinations", () => {
  assert.equal(findTunnelOrigin("Visit " + origin + " |"), origin);
  for (const url of [
    origin + ".evil.test",
    origin + ":443",
    origin + "/path",
    "http://demo.trycloudflare.com",
    "https://evil.test",
  ]) {
    assert.throws(() => ipnUrl(url));
    assert.equal(findTunnelOrigin(url + " |"), undefined);
  }
});

test("new verified URL replaces stale local state, repeat launch reuses it and shutdown removes current URL", async (t) => {
  const f = fixture(t);
  writeFileSync(
    path.join(f.runtime, "url.txt"),
    "https://old.trycloudflare.com/",
  );
  const session = await startVnpayIpn(f.options);
  t.after(() => session.stop());
  assert.equal(
    readFileSync(path.join(f.runtime, "url.txt"), "utf8").trim(),
    ipnUrl(origin),
  );
  assert.equal(
    JSON.parse(readFileSync(path.join(f.runtime, "current.json"))).owner_pid,
    process.pid,
  );
  const again = await startVnpayIpn(f.options);
  assert.equal(again.reused, true);
  assert.equal(f.spawns, 1);
  again.stop();
  assert.equal(f.kills, 0);
  session.stop();
  assert.equal(f.kills, 1);
  assert.equal(existsSync(path.join(f.runtime, "url.txt")), false);
  assert.equal(existsSync(path.join(f.runtime, "launcher.json")), false);
});

test("unreachable public tunnel never publishes a URL and cleans its own process", async (t) => {
  const f = fixture(t);
  const fetcher = async (url) =>
    url.startsWith("https:")
      ? new Response("Unavailable", { status: 502 })
      : f.options.fetcher(url);
  await assert.rejects(
    startVnpayIpn({ ...f.options, fetcher, timeoutMs: 150 }),
    /did not become reachable/,
  );
  assert.equal(f.kills, 1);
  assert.equal(existsSync(path.join(f.runtime, "url.txt")), false);
  assert.equal(existsSync(path.join(f.runtime, "launcher.json")), false);
});

test("tunnel exit invalidates cached URL and abort terminates only the managed child", async (t) => {
  const f = fixture(t);
  let stopped;
  const session = await startVnpayIpn({
    ...f.options,
    onExit: (error) => {
      stopped = error;
    },
  });
  t.after(() => session.stop());
  f.child.exitCode = 1;
  f.child.emit("exit", 1, null);
  assert.match(stopped.message, /tunnel stopped/);
  assert.equal(existsSync(path.join(f.runtime, "url.txt")), false);
  const abort = new AbortController();
  const next = await startVnpayIpn({ ...f.options, signal: abort.signal });
  t.after(() => next.stop());
  abort.abort();
  assert.equal(f.kills, 1);
  assert.equal(existsSync(path.join(f.runtime, "current.json")), false);
});
