import { useEffect, useState } from "react";
import { api } from "./api";

export function useOAuthAvailability(provider) {
  const [attempt, setAttempt] = useState(0);
  const [status, setStatus] = useState("loading");
  useEffect(() => {
    let live = true;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 10000);
    setStatus("loading");
    api("features/", { cache: "no-store", signal: controller.signal })
      .then((features) => {
        if (live)
          setStatus(
            features?.[provider + "_login"] === true ? "enabled" : "disabled",
          );
      })
      .catch(() => {
        if (live) setStatus("error");
      })
      .finally(() => clearTimeout(timer));
    return () => {
      live = false;
      clearTimeout(timer);
      controller.abort();
    };
  }, [provider, attempt]);
  return { status, retry: () => setAttempt((value) => value + 1) };
}
