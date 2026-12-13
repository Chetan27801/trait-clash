import { useEffect, useState } from "react";

import { httpUrl } from "./backend";

export type ServerStatus = "checking" | "ready" | "waking" | "down";

const RETRY_MS = 3000;
const GIVE_UP_MS = 3 * 60 * 1000; // a cold start on free hosting takes about a minute

/** Pings /livez until the server answers. Free hosting (Render) sleeps when idle;
 *  the first request wakes it, so this both warms it up and tells the player why
 *  they're waiting. */
export function useServerStatus(): ServerStatus {
  const [status, setStatus] = useState<ServerStatus>("checking");

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();

    const probe = async () => {
      try {
        const res = await fetch(httpUrl("/livez"), { signal: AbortSignal.timeout(10_000) });
        if (res.ok) {
          if (alive) setStatus("ready");
          return;
        }
      } catch {
        // asleep, starting, or unreachable: keep trying for a while
      }
      if (!alive) return;
      if (Date.now() - started > GIVE_UP_MS) {
        setStatus("down");
        return;
      }
      setStatus("waking");
      timer = setTimeout(probe, RETRY_MS);
    };

    probe();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, []);

  return status;
}
