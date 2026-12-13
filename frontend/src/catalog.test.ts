import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchCatalog } from "./catalog";

const gojo = { id: "satoru-gojo", name: "Satoru Gojo", rarity: "legendary", image_url: "/cards/satoru-gojo-1.webp" };

afterEach(() => vi.unstubAllGlobals());

describe("fetchCatalog", () => {
  it("does not remember a failure: the next call tries again", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response("waking up", { status: 502 }))
      .mockResolvedValueOnce(new Response(JSON.stringify([gojo]), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);

    await expect(fetchCatalog()).rejects.toThrow("502");
    const catalog = await fetchCatalog();

    expect(catalog["satoru-gojo"].image_url).toBe("/cards/satoru-gojo-1.webp");
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await fetchCatalog(); // success is cached: no third request
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
});
