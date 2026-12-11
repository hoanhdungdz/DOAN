import { defineConfig, loadEnv } from "vite";
import { fileURLToPath } from "node:url";
import { readFileSync } from "node:fs";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import {
  configureTunnelProxy,
  isLocalHttpsOrigin,
  tunnelOrigin,
} from "../scripts/dev-tunnel.mjs";
export default defineConfig(({ mode, command }) => {
  const env = loadEnv(
    mode,
    fileURLToPath(new URL(".", import.meta.url)),
    "DEV_PUBLIC_ORIGIN",
  );
  const origin = tunnelOrigin(
    process.env.DEV_PUBLIC_ORIGIN || env.DEV_PUBLIC_ORIGIN,
  );
  const localHttps = isLocalHttpsOrigin(origin?.origin);
  const https =
    localHttps && command === "serve"
      ? {
          cert: readFileSync(
            new URL("../.runtime/local-https/localhost.pem", import.meta.url),
          ),
          key: readFileSync(
            new URL(
              "../.runtime/local-https/localhost-key.pem",
              import.meta.url,
            ),
          ),
        }
      : undefined;
  return {
    publicDir: fileURLToPath(new URL("../shared/public", import.meta.url)),
    plugins: [react(), tailwind()],
    server: {
      host: "127.0.0.1",
      ...(localHttps ? { port: 5173, strictPort: true, https } : {}),
      allowedHosts: origin ? [origin.hostname] : [],
      fs: {
        strict: true,
        allow: [".", "../shared", "../node_modules"].map((path) =>
          fileURLToPath(new URL(path, import.meta.url)),
        ),
      },
      proxy: {
        "/api": {
          target: process.env.API_PROXY_TARGET || "http://127.0.0.1:8000",
          changeOrigin: false,
          configure: (proxy) => configureTunnelProxy(proxy, origin),
        },
      },
    },
  };
});
