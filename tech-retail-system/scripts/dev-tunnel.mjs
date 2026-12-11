// Only a configured HTTPS tunnel may supply the scheme to the loopback API.
export function isLocalHttpsOrigin(value) {
  return ["https://localhost:5173", "https://127.0.0.1:5173"].includes(value);
}

export function tunnelOrigin(value = "") {
  if (!value) return null;
  if (isLocalHttpsOrigin(value)) return new URL(value);
  const url = new URL(value);
  if (
    url.protocol !== "https:" ||
    url.username ||
    url.password ||
    url.pathname !== "/" ||
    url.search ||
    url.hash ||
    url.port ||
    !/^[a-z0-9]+(?:[.-][a-z0-9]+)*\.[a-z]{2,}$/.test(url.hostname) ||
    value !== url.origin
  )
    throw new Error(
      "DEV_PUBLIC_ORIGIN must be an HTTPS origin without a path or port, or HTTPS localhost/127.0.0.1 on port 5173.",
    );
  return url;
}

export function configureTunnelProxy(proxy, origin) {
  proxy.on("proxyReq", (outgoing, incoming) => {
    for (const header of [
      "forwarded",
      "x-forwarded-for",
      "x-forwarded-host",
      "x-forwarded-proto",
      "x-real-ip",
    ]) {
      outgoing.removeHeader(header);
    }
    const localTls = isLocalHttpsOrigin(origin?.origin);
    // HTTP/2 uses :authority; Node's compatibility request may have no Host.
    const host = incoming.headers.host || incoming.headers[":authority"];
    const consistentHost =
      !incoming.headers.host ||
      !incoming.headers[":authority"] ||
      incoming.headers.host === incoming.headers[":authority"];
    if (
      origin &&
      host === origin.host &&
      consistentHost &&
      (localTls
        ? incoming.socket?.encrypted === true
        : incoming.headers["x-forwarded-proto"] === "https")
    ) {
      outgoing.setHeader("Host", origin.host);
      outgoing.setHeader("X-Forwarded-Proto", "https");
    }
  });
}
