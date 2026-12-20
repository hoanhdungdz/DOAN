import { get } from "node:https";
import { rootCertificates } from "node:tls";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";

// Vite's mkcert CA is a local trust anchor, never disable TLS verification.
export async function jsonReady(url, property) {
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== "https:") {
      const response = await fetch(url, { signal: AbortSignal.timeout(2000) });
      return response.ok && Object.hasOwn(await response.json(), property);
    }
    const local = ["localhost", "127.0.0.1"].includes(parsed.hostname);
    const caFile = process.env.CAROOT
      ? path.join(process.env.CAROOT, "rootCA.pem")
      : path.join(process.env.LOCALAPPDATA || "", "mkcert/rootCA.pem");
    const ca =
      local && existsSync(caFile)
        ? [...rootCertificates, readFileSync(caFile)]
        : undefined;
    return await new Promise((resolve) => {
      const request = get(url, { ca }, (response) => {
        let body = "";
        response.on("error", () => resolve(false));
        response.on("data", (chunk) => {
          body += chunk;
          if (body.length > 1048576) request.destroy();
        });
        response.on("end", () => {
          try {
            resolve(
              response.statusCode === 200 &&
                Object.hasOwn(JSON.parse(body), property),
            );
          } catch {
            resolve(false);
          }
        });
      });
      request.on("error", () => resolve(false));
      request.setTimeout(2000, () => request.destroy());
    });
  } catch {
    return false;
  }
}
