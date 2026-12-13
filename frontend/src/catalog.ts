// Card display data (rarity, image) from GET /api/cards. Fetched once per page load
// and shared; game messages only carry ids and traits.

import { createContext, useContext, useEffect, useState } from "react";

import { httpUrl } from "./backend";

export type Rarity = "common" | "uncommon" | "rare" | "epic" | "legendary";

export interface CatalogEntry {
  id: string;
  name: string;
  rarity: Rarity;
  image_url: string | null;
}

export type Catalog = Record<string, CatalogEntry>;

// A sleeping free-tier server fails the first request while it boots, so a failed
// fetch is not cached: callers retry until the catalog arrives.
const RETRY_MS = 5000;
const MAX_TRIES = 30; // ~2.5 min, longer than a cold start

let request: Promise<Catalog> | null = null;

async function load(): Promise<Catalog> {
  const r = await fetch(httpUrl("/api/cards"));
  if (!r.ok) throw new Error(`GET /api/cards: ${r.status}`);
  const list = (await r.json()) as CatalogEntry[];
  return Object.fromEntries(list.map((c) => [c.id, c]));
}

export function fetchCatalog(): Promise<Catalog> {
  request ??= load().catch((err: unknown) => {
    request = null; // forget the failure so the next call tries again
    throw err;
  });
  return request;
}

/** The catalog, or {} until it loads (cards show generated art meanwhile). */
export function useCatalog(): Catalog {
  const [catalog, setCatalog] = useState<Catalog>({});
  useEffect(() => {
    let alive = true;
    let tries = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const attempt = () => {
      tries += 1;
      fetchCatalog().then(
        (c) => alive && setCatalog(c),
        () => {
          if (alive && tries < MAX_TRIES) timer = setTimeout(attempt, RETRY_MS);
        },
      );
    };
    attempt();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
  }, []);
  return catalog;
}

export const CatalogContext = createContext<Catalog>({});
export const useCardMeta = (id: string): CatalogEntry | undefined => useContext(CatalogContext)[id];
