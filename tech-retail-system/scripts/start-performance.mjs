import { spawn, spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const root = fileURLToPath(new URL("../", import.meta.url));
const python = path.join(root, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const env = { ...process.env, PYTHONIOENCODING: "utf-8", PYTHONUNBUFFERED: "1", DJANGO_DEBUG: "false", DB_CONN_MAX_AGE: "60" };
const children = [];
let stopping = false;

function stop(code) {
  if (stopping) return;
  stopping = true;
  for (const child of children) {
    if (child.exitCode !== null || child.signalCode !== null) continue;
    if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
    else child.kill("SIGTERM");
  }
  process.exitCode = code;
}
process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));

function start(name, command, args, cwd = root) {
  console.log(`Starting ${name}...`);
  const child = spawn(command, args, { cwd, env, stdio: "inherit", windowsHide: true });
  children.push(child);
  child.on("error", (error) => { console.error(`${name}: ${error.message}`); stop(1); });
  child.on("exit", (code, signal) => {
    if (!stopping) { console.error(`${name} exited (${signal || code}).`); stop(code || 1); }
  });
  return child;
}

function portOpen(port) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host: "127.0.0.1", port });
    const finish = (value) => { socket.destroy(); resolve(value); };
    socket.setTimeout(500);
    socket.once("connect", () => finish(true));
    socket.once("error", () => finish(false));
    socket.once("timeout", () => finish(false));
  });
}

async function waitReady(url) {
  const deadline = Date.now() + 60000;
  while (!stopping && Date.now() < deadline) {
    try {
      const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
      if (response.ok) return;
    } catch { /* Wait for the child to finish loading. */ }
    await delay(500);
  }
  throw new Error(`Service not ready: ${url}. Check the output above and the configured MySQL service.`);
}

async function main() {
  if (!existsSync(python)) throw new Error("Create .venv and install be/requirements.lock.txt first.");
  for (const port of [8000, 5173, 5174]) {
    if (await portOpen(port)) throw new Error(`Port ${port} is busy. Stop the existing dev server before npm start.`);
  }
  const dependency = spawnSync(python, ["-c", "import waitress"], { cwd: root, env, windowsHide: true, stdio: "ignore" });
  if (dependency.status !== 0) throw new Error("Install Python requirements first: .venv\\Scripts\\python.exe -m pip install -r be/requirements.lock.txt");
  if (!process.argv.includes("--skip-build")) {
    const npm = process.env.npm_execpath || path.join(path.dirname(process.execPath), "node_modules/npm/bin/npm-cli.js");
    const build = spawn(process.execPath, [npm, "run", "build"], { cwd: root, env, stdio: "inherit", windowsHide: true });
    children.push(build);
    const code = await new Promise((resolve, reject) => { build.on("error", reject); build.on("exit", resolve); });
    if (stopping) return;
    if (code !== 0) throw new Error("Frontend build failed.");
  }
  if (stopping) return;
  start("bounded WSGI API", python, ["run_wsgi.py"], path.join(root, "be"));
  await waitReady("http://127.0.0.1:8000/api/v1/products/?page_size=1");
  for (const [app, port] of [["fe", 5173], ["admin", 5174]]) {
    start(`${app} built frontend`, process.execPath, ["scripts/serve-built.mjs", "--root", `${app}/dist`, "--port", String(port)]);
    await waitReady(`http://127.0.0.1:${port}/api/v1/auth/me/`);
  }
  console.log("Ready: customer http://localhost:5173 | staff http://localhost:5174/login");
  console.log("Built assets + bounded WSGI workers. MySQL must already be running. Ctrl+C stops only these app processes.");
}

main().catch((error) => { console.error(error.message); stop(1); });
