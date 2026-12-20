import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, openSync, closeSync } from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { startVnpayIpn } from "./start-vnpay-ipn.mjs";
import { jsonReady } from "./startup-probe.mjs";

const root = fileURLToPath(new URL("../", import.meta.url));
const backend = path.join(root, "be");
const python = path.join(
  root,
  ".venv",
  process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
);
const vite = path.join(root, "node_modules/vite/bin/vite.js");
const env = {
  ...process.env,
  PYTHONIOENCODING: "utf-8",
  PYTHONUNBUFFERED: "1",
};
const children = [];
let stopping = false;
let ipnSession;
const startupAbort = new AbortController();

function stop(code) {
  if (stopping) return;
  stopping = true;
  startupAbort.abort();
  ipnSession?.stop();
  for (const child of children) {
    if (child.exitCode === null && child.signalCode === null)
      child.kill("SIGTERM");
  }
  process.exitCode = code;
}

process.on("SIGINT", () => stop(0));
process.on("SIGTERM", () => stop(0));

function portOpen(host, port) {
  return new Promise((resolve) => {
    const socket = net.createConnection({ host, port });
    const finish = (ready) => {
      socket.destroy();
      resolve(ready);
    };
    socket.setTimeout(500);
    socket.once("connect", () => finish(true));
    socket.once("error", () => finish(false));
    socket.once("timeout", () => finish(false));
  });
}

async function waitReady(name, probe, child) {
  const deadline = Date.now() + 45000;
  while (!stopping && Date.now() < deadline) {
    if (child?.startupError) throw child.startupError;
    if (child && (child.exitCode !== null || child.signalCode !== null)) {
      throw new Error(`${name} exited. Check the terminal output.`);
    }
    if (await probe()) {
      console.log(`${name} is ready.`);
      return;
    }
    await delay(300);
  }
  if (!stopping) throw new Error(`${name} was not ready after 45 seconds.`);
  throw new Error("Startup stopped.");
}

function start(name, command, args, cwd) {
  console.log(`Starting ${name}...`);
  const child = spawn(command, args, {
    cwd,
    env,
    stdio: "inherit",
    windowsHide: true,
  });
  children.push(child);
  child.on("error", (error) => {
    child.startupError = error;
    console.error(`${name}: ${error.message}`);
    stop(1);
  });
  child.on("exit", (code, signal) => {
    if (!stopping) {
      console.error(
        `${name} exited (${signal || code}). Stopping services started by this command.`,
      );
      stop(code || 1);
    }
  });
  return child;
}

async function main() {
  for (const [file, help] of [
    [python, "Create .venv and install Python requirements (README.md)."],
    [path.join(backend, ".env"), "Configure be/.env first (README.md)."],
    [vite, "Run npm install or npm ci from tech-retail-system first."],
  ]) {
    if (!existsSync(file)) throw new Error(help);
  }

  // Load exactly the Django database configuration; never print credentials.
  const config = spawnSync(
    python,
    [
      "-c",
      [
        "import os, json, django",
        "os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')",
        "django.setup()",
        "from django.conf import settings",
        "d = settings.DATABASES['default']",
        "print(json.dumps({'host': d['HOST'], 'port': int(d['PORT'] or 3306), 'customer': settings.CUSTOMER_FRONTEND_URL, 'auto_ipn': settings.APP_ENV == 'development' and settings.VNPAY_SANDBOX_ENABLED and os.getenv('VNPAY_AUTO_IPN', 'true').lower() == 'true'}))",
      ].join("\n"),
    ],
    { cwd: backend, env, encoding: "utf8", windowsHide: true, timeout: 15000 },
  );
  if (config.error || config.status !== 0) {
    throw new Error(
      "Cannot load Django configuration. Check be/.env and Python requirements.",
    );
  }
  const db = JSON.parse(config.stdout.trim());
  let mysql;
  if (!(await portOpen(db.host, db.port))) {
    if (
      process.platform === "win32" &&
      ["127.0.0.1", "localhost"].includes(db.host) &&
      db.port === 3307
    ) {
      const data = path.join(
        process.env.LOCALAPPDATA,
        "TechRetailRuntime/mysql",
      );
      const executable =
        "C:/Program Files/MySQL/MySQL Server 8.0/bin/mysqld.exe";
      if (!existsSync(data) || !existsSync(executable)) {
        throw new Error(
          "Local MySQL installation/data not found. Follow README.md or start the database configured in be/.env.",
        );
      }
      const logs = path.join(root, ".runtime");
      mkdirSync(logs, { recursive: true });
      const log = openSync(path.join(logs, "mysql.log"), "a");
      try {
        // Keep MySQL running across dev sessions; never terminate the database on Ctrl+C.
        mysql = spawn(
          executable,
          [
            "--no-defaults",
            `--datadir=${data}`,
            "--port=3307",
            "--bind-address=127.0.0.1",
            "--mysqlx=OFF",
          ],
          {
            cwd: process.env.LOCALAPPDATA,
            detached: true,
            windowsHide: true,
            stdio: ["ignore", "ignore", log],
          },
        );
        mysql.on("error", (error) => {
          mysql.startupError = error;
        });
        mysql.unref();
      } finally {
        closeSync(log);
      }
      console.log(
        "Starting isolated MySQL on 3307 (log: .runtime/mysql.log)...",
      );
    }
  }
  await waitReady(
    `MySQL ${db.host}:${db.port}`,
    () => portOpen(db.host, db.port),
    mysql,
  );

  const django = (await portOpen("127.0.0.1", 8000))
    ? null
    : start(
        "Django backend",
        python,
        ["manage.py", "runserver", "127.0.0.1:8000", "--noreload"],
        backend,
      );
  await waitReady(
    "Backend API",
    () =>
      jsonReady(
        "http://127.0.0.1:8000/api/v1/products/?page_size=1",
        "results",
      ),
    django,
  );

  for (const [app, port] of [
    ["fe", 5173],
    ["admin", 5174],
  ]) {
    const child = (await portOpen("127.0.0.1", port))
      ? null
      : start(
          app,
          process.execPath,
          [vite, "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
          path.join(root, app),
        );
    await waitReady(
      `${app} frontend and API proxy`,
      () =>
        jsonReady(
          `${app === "fe" ? db.customer : "http://127.0.0.1:" + port}/api/v1/auth/me/`,
          "user",
        ),
      child,
    );
  }
  console.log("Ready: all services and API proxies responded successfully.");
  console.log(`Customer: ${db.customer} | Staff: http://localhost:5174/login`);
  console.log("API docs: http://localhost:8000/api/docs/");
  console.log(
    "Ctrl+C stops Django/Vite and the IPN tunnel started here. Existing services and MySQL keep running.",
  );
  if (db.auto_ipn && !stopping) {
    try {
      ipnSession = await startVnpayIpn({
        root,
        signal: startupAbort.signal,
        onExit: (error) => console.error(error.message),
      });
    } catch (error) {
      if (!stopping)
        console.error(
          "VNPay IPN startup: " +
            error.message +
            " Web services remain running. Retry with npm run ipn.",
        );
    }
  }
}

main().catch((error) => {
  if (!stopping) console.error(error.message);
  stop(1);
});
