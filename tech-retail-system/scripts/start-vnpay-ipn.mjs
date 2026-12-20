import { spawn, spawnSync } from "node:child_process";
import {
  existsSync,
  mkdirSync,
  readFileSync,
  writeFileSync,
  appendFileSync,
  renameSync,
  unlinkSync,
} from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { ipnServer } from "./vnpay-ipn.mjs";

export const IPN_PATH = "/api/v1/payments/vnpay/ipn/";
const projectRoot = fileURLToPath(new URL("../", import.meta.url));

export function ipnUrl(origin) {
  if (!/^https:\/\/[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com$/.test(origin))
    throw new Error("Invalid Cloudflare Quick Tunnel origin.");
  return origin + IPN_PATH;
}

export function findTunnelOrigin(output) {
  return output.match(
    /https:\/\/[a-z0-9]+(?:-[a-z0-9]+)*\.trycloudflare\.com(?![a-z0-9.:/-])/i,
  )?.[0];
}

export function localConfig(root = projectRoot) {
  const python = path.join(
    root,
    ".venv",
    process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
  );
  const result = spawnSync(
    python,
    [
      "-c",
      [
        "import os, json, django",
        "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')",
        "django.setup()",
        "from django.conf import settings",
        "print(json.dumps({'development': settings.APP_ENV == 'development', 'sandbox': settings.VNPAY_SANDBOX_ENABLED, 'auto_ipn': os.getenv('VNPAY_AUTO_IPN', 'true').lower() == 'true'}))",
      ].join("\n"),
    ],
    {
      cwd: path.join(root, "be"),
      encoding: "utf8",
      windowsHide: true,
      timeout: 15000,
    },
  );
  if (result.error || result.status !== 0)
    throw new Error(
      "Cannot read VNPay development configuration. Check be/.env.",
    );
  return JSON.parse(result.stdout.trim());
}

export async function ipnReady(
  url,
  fetcher = fetch,
  signal,
  onFailure = () => {},
) {
  try {
    const timeout = url.startsWith("https:") ? 12000 : 3000;
    const response = await fetcher(url, {
      redirect: "error",
      signal: signal
        ? AbortSignal.any([signal, AbortSignal.timeout(timeout)])
        : AbortSignal.timeout(timeout),
    });
    if (response.status !== 200) {
      onFailure(`HTTP ${response.status}`);
      return false;
    }
    if ((await response.json()).RspCode !== "97") {
      onFailure("Unexpected IPN response (expected RspCode 97)");
      return false;
    }
    return true;
  } catch (error) {
    const code = error.cause?.code || error.code;
    onFailure(
      ["ENOTFOUND", "EAI_AGAIN"].includes(code)
        ? `DNS ${code}: the tunnel hostname cannot be resolved`
        : error.name === "TimeoutError"
          ? "HTTPS probe timed out"
          : "HTTPS probe failed" +
            (typeof code === "string" ? ` (${code})` : ""),
    );
    return false;
  }
}

function alive(pid) {
  if (!Number.isInteger(pid) || pid <= 0) return false;
  try {
    process.kill(pid, 0);
    return true;
  } catch {
    return false;
  }
}

function jsonFile(file) {
  try {
    return JSON.parse(readFileSync(file, "utf8"));
  } catch {
    return null;
  }
}

function cachedUrl(state, owner) {
  try {
    return state?.owner_pid === owner.pid && state.url === ipnUrl(state.origin)
      ? state.url
      : null;
  } catch {
    return null;
  }
}

function atomicWrite(file, contents) {
  const temporary = file + "." + process.pid + ".tmp";
  writeFileSync(temporary, contents, { mode: 0o600 });
  renameSync(temporary, file);
}

// A lease prevents two launch commands from creating competing tunnels.
// Never terminate an existing relay or a tunnel owned by another launch command.
export async function startVnpayIpn({
  root = projectRoot,
  log = console.log,
  fetcher = fetch,
  spawnTunnel = spawn,
  timeoutMs = 180000,
  signal,
  onExit = () => {},
} = {}) {
  const executable = path.join(
    root,
    ".runtime/tools",
    process.platform === "win32" ? "cloudflared.exe" : "cloudflared",
  );
  if (!existsSync(executable))
    throw new Error(
      "Cloudflared not found in .runtime/tools. Install it before starting IPN.",
    );
  const directory = path.join(root, ".runtime/vnpay-ipn");
  mkdirSync(directory, { recursive: true });
  const leaseFile = path.join(directory, "launcher.json");
  const stateFile = path.join(directory, "current.json");
  const urlFile = path.join(directory, "url.txt");
  const deadline = Date.now() + timeoutMs;
  const abort = new AbortController();
  const taskSignal = signal
    ? AbortSignal.any([signal, abort.signal])
    : abort.signal;
  let relay,
    child,
    output = "",
    origin,
    lastProbeFailure = "No tunnel URL received",
    failure,
    stopped = false,
    leased = false;
  const stop = () => {
    if (stopped) return;
    stopped = true;
    abort.abort();
    if (child && child.exitCode === null && child.signalCode === null)
      child.kill();
    relay?.close();
    if (leased && jsonFile(leaseFile)?.pid === process.pid) {
      for (const file of [stateFile, urlFile]) {
        try {
          unlinkSync(file);
        } catch {}
      }
      try {
        unlinkSync(leaseFile);
      } catch {}
    }
  };
  taskSignal.addEventListener("abort", stop, { once: true });
  try {
    taskSignal.throwIfAborted();
    for (;;) {
      try {
        writeFileSync(leaseFile, JSON.stringify({ pid: process.pid }), {
          flag: "wx",
          mode: 0o600,
        });
        leased = true;
        break;
      } catch (error) {
        if (error.code !== "EEXIST") throw error;
        const owner = jsonFile(leaseFile);
        if (!alive(owner?.pid)) {
          try {
            unlinkSync(leaseFile);
          } catch {}
          continue;
        }
        const state = jsonFile(stateFile);
        const existingUrl = cachedUrl(state, owner);
        if (existingUrl && (await ipnReady(existingUrl, fetcher, taskSignal))) {
          taskSignal.removeEventListener("abort", stop);
          log("VNPay IPN tunnel already running: " + state.url);
          return { url: state.url, reused: true, stop: () => {} };
        }
        taskSignal.throwIfAborted();
        if (Date.now() >= deadline)
          throw new Error(
            "Another IPN launcher is running but its URL is not ready. Check its terminal.",
          );
        await delay(
          Math.max(1, Math.min(500, deadline - Date.now())),
          undefined,
          { signal: taskSignal },
        );
      }
    }
    // Remove an old saved URL before startup, so failures never advertise it as current.
    for (const file of [stateFile, urlFile]) {
      try {
        unlinkSync(file);
      } catch {}
    }
    relay = ipnServer();
    try {
      await new Promise((resolve, reject) => {
        relay.once("error", reject);
        relay.listen(8010, "127.0.0.1", resolve);
      });
    } catch (error) {
      if (error.code !== "EADDRINUSE") throw error;
      relay = null;
      if (
        !(await ipnReady(
          "http://127.0.0.1:8010" + IPN_PATH,
          fetcher,
          taskSignal,
        ))
      )
        throw new Error(
          "Port 8010 is in use and does not respond as the VNPay IPN relay.",
        );
      const otherRoute = await fetcher(
        "http://127.0.0.1:8010/api/v1/features/",
        { signal: AbortSignal.timeout(3000), redirect: "error" },
      );
      if (otherRoute.status !== 404)
        throw new Error(
          "Port 8010 exposes other API routes. Stop it and retry IPN startup.",
        );
    }
    if (
      !(await ipnReady("http://127.0.0.1:8010" + IPN_PATH, fetcher, taskSignal))
    )
      throw new Error(
        "IPN relay cannot reach Django on port 8000. Start the backend first.",
      );
    log("Starting HTTPS tunnel for the VNPay IPN route...");
    const tunnelLog = path.join(directory, "cloudflared.log");
    writeFileSync(tunnelLog, "", { mode: 0o600 });
    child = spawnTunnel(
      executable,
      [
        "tunnel",
        "--protocol",
        "http2",
        "--edge-ip-version",
        "4",
        "--url",
        "http://127.0.0.1:8010",
      ],
      { cwd: root, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
    );
    const read = (chunk) => {
      appendFileSync(tunnelLog, chunk);
      output = (output + chunk.toString()).slice(-16384);
      const discovered = findTunnelOrigin(output);
      if (discovered && discovered !== origin) {
        origin = discovered;
        log(
          "Cloudflare assigned " + origin + ". Checking public IPN access...",
        );
      }
    };
    child.stdout.on("data", read);
    child.stderr.on("data", read);
    child.once("error", () => {
      failure = new Error(
        "Cannot start Cloudflared. Check the installed executable.",
      );
    });
    child.once("exit", () => {
      if (stopped) return;
      failure = new Error(
        output.includes("status 429")
          ? "Cloudflare temporarily refused a new tunnel (HTTP 429). Retry npm run ipn later. Details: .runtime/vnpay-ipn/cloudflared.log."
          : "Cloudflare IPN tunnel stopped. See .runtime/vnpay-ipn/cloudflared.log and run npm run ipn to obtain a new URL.",
      );
      stop();
      onExit(failure);
    });
    while (Date.now() < deadline) {
      if (failure) throw failure;
      taskSignal.throwIfAborted();
      if (
        origin &&
        (await ipnReady(ipnUrl(origin), fetcher, taskSignal, (reason) => {
          if (reason !== lastProbeFailure)
            log("Waiting for public IPN: " + reason);
          lastProbeFailure = reason;
        }))
      ) {
        if (failure) throw failure;
        taskSignal.throwIfAborted();
        const url = ipnUrl(origin);
        atomicWrite(urlFile, url + "\n");
        atomicWrite(
          stateFile,
          JSON.stringify(
            {
              origin,
              url,
              owner_pid: process.pid,
              tunnel_pid: child.pid,
              verified_at: new Date().toISOString(),
            },
            null,
            2,
          ) + "\n",
        );
        log("VNPay IPN URL: " + url);
        log(
          "Saved .runtime/vnpay-ipn/url.txt. Update the IPN URL in VNPay SIT and keep this terminal open.",
        );
        return { url, reused: false, stop };
      }
      await delay(
        Math.max(1, Math.min(1000, deadline - Date.now())),
        undefined,
        { signal: taskSignal },
      );
    }
    throw new Error(
      `Cloudflare public IPN did not become reachable within ${Math.ceil(timeoutMs / 1000)} seconds. Last check: ${lastProbeFailure}. Check .runtime/vnpay-ipn/cloudflared.log. No URL is marked as current.`,
    );
  } catch (error) {
    stop();
    throw failure || error;
  }
}

async function main() {
  const config = localConfig();
  if (!config.development || !config.sandbox)
    throw new Error(
      "Automatic IPN is available only for development with VNPay sandbox enabled.",
    );
  const abort = new AbortController();
  let session;
  for (const event of ["SIGINT", "SIGTERM"])
    process.on(event, () => {
      abort.abort();
      session?.stop();
    });
  session = await startVnpayIpn({
    signal: abort.signal,
    onExit: (error) => {
      console.error(error.message);
      process.exitCode = 1;
    },
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href)
  main().catch((error) => {
    if (error.name !== "AbortError") {
      console.error(error.message);
      process.exitCode = 1;
    }
  });
