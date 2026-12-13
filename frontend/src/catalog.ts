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

let request: Promise<Catalog> | null = null;

function fetchCatalog(): Promise<Catalog> {
  request ??= fetch(httpUrl("/api/cards"))
    .then((r) => (r.ok ? (r.json() as Promise<CatalogEntry[]>) : []))
    .then((list) => Object.fromEntries(list.map((c) => [c.id, c])))
    .catch(() => ({})); // no catalog = generated art for every card, game still works
  return request;
}

export function useCatalog(): Catalog {
  const [catalog, setCatalog] = useState<Catalog>({});
  useEffect(() => {
    let alive = true;
    fetchCatalog().then((c) => alive && setCatalog(c));
    return () => {
      alive = false;
    };
  }, []);
  return catalog;
}

export const CatalogContext = createContext<Catalog>({});
export const useCardMeta = (id: string): CatalogEntry | undefined => useContext(CatalogContext)[id];
