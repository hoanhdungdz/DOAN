import assert from "node:assert/strict";
import { createServer } from "node:http";
import { once } from "node:events";
import test from "node:test";
import { ipnServer } from "../scripts/vnpay-ipn.mjs";

async function localPort(t, server) {
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => server.close());
  return server.address().port;
}

test("IPN relay sends only exact GET notifications without cookies or redirects", async (t) => {
  const calls = [];
  const backend = createServer((req, res) => {
    calls.push(req);
    if (req.url.endsWith("?redirect"))
      return res.writeHead(302, { Location: "/admin" }).end();
    res.setHeader("Set-Cookie", "secret=test");
    res.end(
      JSON.stringify({
        RspCode: "97",
        Message: "Invalid signature",
        extra: "private",
      }),
    );
  });
  const relay = ipnServer(await localPort(t, backend));
  const origin = "http://127.0.0.1:" + (await localPort(t, relay));
  const path = "/api/v1/payments/vnpay/ipn/";
  for (const p of [
    "/",
    "/admin",
    "/api/v1/features/",
    path + "extra",
    path + "%2f",
  ]) {
    assert.equal((await fetch(origin + p)).status, 404);
  }
  assert.equal((await fetch(origin + path, { method: "POST" })).status, 404);
  const query = "?vnp_OrderInfo=a+b%2Bc&vnp_Amount=1&vnp_Amount=2";
  const result = await fetch(origin + path + query, {
    headers: { Cookie: "x=test" },
  });
  assert.deepEqual(await result.json(), {
    RspCode: "97",
    Message: "Invalid signature",
  });
  assert.equal(result.headers.get("set-cookie"), null);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, path + query);
  assert.equal(calls[0].headers.cookie, undefined);
  assert.equal((await fetch(origin + path + "?redirect")).status, 502);
  assert.equal(calls.length, 2);
});
