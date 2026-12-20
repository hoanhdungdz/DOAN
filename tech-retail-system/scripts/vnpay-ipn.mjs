// Local sandbox relay. Forward only the VNPay notification route, never the store.
import { createServer } from "node:http";
import { pathToFileURL } from "node:url";

const path = "/api/v1/payments/vnpay/ipn/";

export function ipnServer(backendPort = 8000) {
  return createServer(async (req, res) => {
    res.setHeader("Cache-Control", "no-store");
    if (
      req.method !== "GET" ||
      req.url.split("?", 1)[0] !== path ||
      req.url.includes("#") ||
      req.url.length > 16000
    ) {
      res.writeHead(404).end();
      return;
    }
    try {
      const response = await fetch(
        `http://127.0.0.1:${backendPort}${req.url}`,
        {
          redirect: "error",
          signal: AbortSignal.timeout(8000),
          headers: { Accept: "application/json" },
        },
      );
      if (response.status !== 200) throw new Error();
      const { RspCode, Message } = await response.json();
      if (!/^\d{2}$/.test(RspCode) || typeof Message !== "string")
        throw new Error();
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ RspCode, Message }));
      console.log(new Date().toISOString(), "VNPay IPN response", RspCode);
    } catch {
      res.writeHead(502).end();
    }
  });
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  ipnServer().listen(8010, "127.0.0.1", () => {
    console.log("VNPay sandbox IPN only: http://127.0.0.1:8010" + path);
  });
}
