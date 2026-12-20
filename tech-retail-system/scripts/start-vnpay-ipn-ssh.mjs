import { spawn, spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdirSync, writeFileSync, renameSync, rmSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { ipnServer } from "./vnpay-ipn.mjs";
import { ipnReady, localConfig, IPN_PATH } from "./start-vnpay-ipn.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const directory = path.join(root, ".runtime/vnpay-ipn");
const file = path.join(directory, "ssh-url.txt");
const knownHosts = path.join(directory, "ssh-known_hosts");
let relay,
  child,
  timer,
  checking = false,
  origin,
  published,
  stopped = false;
const controller = new AbortController();
function stop() {
  if (stopped) return;
  stopped = true;
  controller.abort();
  clearInterval(timer);
  child?.kill();
  relay?.close();
  rmSync(file, { force: true });
}
for (const event of ["SIGINT", "SIGTERM"]) process.on(event, stop);

async function main() {
  const config = localConfig();
  if (!config.development || !config.sandbox)
    throw new Error("Enable development VNPay sandbox first.");
  mkdirSync(directory, { recursive: true });
  // Check against the fingerprint published at https://localhost.run/docs/security.
  // Store trust only for this tool. Never disable SSH host key verification.
  const scan = spawnSync(
    "ssh-keyscan",
    ["-T", "5", "-t", "ed25519", "localhost.run"],
    { encoding: "utf8", timeout: 15000, windowsHide: true },
  );
  if (scan.error)
    throw new Error("Cannot run ssh-keyscan. Install OpenSSH Client.");
  const keys = scan.stdout
    .split(/\r?\n/)
    .filter((line) => line.startsWith("localhost.run ssh-ed25519 "));
  const expected = "pG6qrBxubYfWa1Zadu/V0NUgjEDiBds/7e2xzte/QNM";
  if (
    !keys.length ||
    keys.some(
      (line) =>
        createHash("sha256")
          .update(Buffer.from(line.split(" ")[2], "base64"))
          .digest("base64")
          .replace(/=+$/, "") !== expected,
    )
  )
    throw new Error(
      "SSH host key could not be verified against the official fingerprint.",
    );
  writeFileSync(knownHosts, keys.join("\n") + "\n");
  relay = ipnServer();
  try {
    await new Promise((resolve, reject) => {
      relay.once("error", reject);
      relay.listen(8010, "127.0.0.1", resolve);
    });
  } catch (error) {
    if (error.code !== "EADDRINUSE") throw error;
    relay = null;
    const response = await fetch("http://127.0.0.1:8010/api/v1/features/", {
      redirect: "error",
      signal: AbortSignal.timeout(4000),
    });
    if (response.status !== 404)
      throw new Error("Port 8010 exposes other API routes.");
  }
  if (!(await ipnReady("http://127.0.0.1:8010" + IPN_PATH)))
    throw new Error("Start the backend on port 8000 first.");
  rmSync(file, { force: true });
  child = spawn(
    "ssh",
    [
      "-T",
      "-o",
      "BatchMode=yes",
      "-o",
      "IdentitiesOnly=yes",
      "-o",
      "IdentityAgent=none",
      "-o",
      "IdentityFile=none",
      "-o",
      "StrictHostKeyChecking=yes",
      "-o",
      "UserKnownHostsFile=.runtime/vnpay-ipn/ssh-known_hosts",
      "-o",
      "HostKeyAlgorithms=ssh-ed25519",
      "-o",
      "ConnectTimeout=10",
      "-o",
      "ServerAliveInterval=15",
      "-o",
      "ServerAliveCountMax=3",
      "-o",
      "ExitOnForwardFailure=yes",
      "-R",
      "80:127.0.0.1:8010",
      "nokey@localhost.run",
    ],
    { cwd: root, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] },
  );
  const logfile = path.join(directory, "ssh.log");
  const { appendFileSync } = await import("node:fs");
  writeFileSync(logfile, "");
  let output = "";
  function read(chunk) {
    appendFileSync(logfile, chunk);
    output = (output + chunk.toString()).slice(-16384);
    const matches = [
      ...output.matchAll(
        /https:\/\/[a-z0-9-]+(?:\.app)?\.lhr\.life(?![a-z0-9.:/-])/g,
      ),
    ];
    const next = matches.at(-1)?.[0];
    if (next && next !== origin) {
      origin = next;
      rmSync(file, { force: true });
      console.log("Checking IPN at " + origin);
    }
  }
  child.stdout.on("data", read);
  child.stderr.on("data", read);
  child.once("error", (error) => {
    console.error(error.message);
    process.exitCode = 1;
    stop();
  });
  child.once("exit", () => {
    if (!stopped) {
      console.error("SSH tunnel stopped. Run npm run ipn:ssh again.");
      process.exitCode = 1;
      stop();
    }
  });
  let deadline = Date.now() + 90000;
  timer = setInterval(async () => {
    if (checking || stopped) return;
    checking = true;
    try {
      const current = origin;
      if (
        current &&
        current !== published &&
        (await ipnReady(current + IPN_PATH, fetch, controller.signal))
      ) {
        if (stopped || current !== origin) return;
        const url = current + IPN_PATH;
        writeFileSync(file + ".tmp", url + "\n");
        renameSync(file + ".tmp", file);
        published = current;
        console.log("VNPay IPN URL: " + url);
        console.log(
          "Saved .runtime/vnpay-ipn/ssh-url.txt. Update VNPay SIT. Keep this terminal open.",
        );
      } else if (!published && Date.now() > deadline) {
        console.error(
          "Public SSH IPN did not become reachable. See .runtime/vnpay-ipn/ssh.log.",
        );
        process.exitCode = 1;
        stop();
      }
    } finally {
      checking = false;
    }
  }, 1500);
}
main().catch((error) => {
  console.error(error.message);
  process.exitCode = 1;
  stop();
});
