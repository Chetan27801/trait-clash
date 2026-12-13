// Where the game server lives.
//
// Dev (Vite proxy) and the docker cluster (nginx) serve the frontend and backend on
// the SAME origin, so relative URLs work and VITE_BACKEND_URL stays unset.
// On Netlify + Render they are different origins: set at build time, e.g.
//   VITE_BACKEND_URL=https://trait-clash-api.onrender.com

const CONFIGURED = (import.meta.env.VITE_BACKEND_URL ?? "").trim().replace(/\/+$/, "");

type Loc = Pick<Location, "protocol" | "host">;

/** URL for an HTTP endpoint, e.g. httpUrl("/api/cards"). */
export function httpUrl(path: string, base: string = CONFIGURED): string {
  return base ? base + path : path;
}

/** URL for a WebSocket endpoint: same host as the backend, ws:// or wss://. */
export function wsUrl(path: string, base: string = CONFIGURED, loc: Loc = location): string {
  if (base) return base.replace(/^http/, "ws") + path;
  const scheme = loc.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${loc.host}${path}`;
}
