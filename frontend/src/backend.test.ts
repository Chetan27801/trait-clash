import { describe, expect, it } from "vitest";

import { httpUrl, wsUrl } from "./backend";

const page = { protocol: "https:", host: "trait-clash.netlify.app" };

describe("backend URLs", () => {
  it("same origin when no backend is configured (dev proxy, nginx)", () => {
    expect(httpUrl("/api/cards", "")).toBe("/api/cards");
    expect(wsUrl("/ws/r?user_id=a", "", page)).toBe("wss://trait-clash.netlify.app/ws/r?user_id=a");
    expect(wsUrl("/ws/r", "", { protocol: "http:", host: "localhost:5173" })).toBe("ws://localhost:5173/ws/r");
  });

  it("separate backend origin (Netlify + Render)", () => {
    const api = "https://trait-clash-api.onrender.com";
    expect(httpUrl("/api/cards", api)).toBe(`${api}/api/cards`);
    expect(wsUrl("/ws/r", api, page)).toBe("wss://trait-clash-api.onrender.com/ws/r");
    expect(wsUrl("/ws/r", "http://localhost:8000", page)).toBe("ws://localhost:8000/ws/r");
  });
});
