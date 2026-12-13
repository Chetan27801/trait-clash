// Visual identity for traits and cards. Purely cosmetic and franchise-agnostic:
// known keys get a hand-picked hue, any other key gets a stable hue from its name.

import type { Card } from "./protocol";

const TRAIT_HUES: Record<string, number> = {
  cursed_energy: 268, // violet
  technique: 196, // cyan
  physical: 4, // crimson
  speed: 38, // amber
  domain: 318, // magenta
  intellect: 152, // emerald
};

export function traitHue(key: string): number {
  if (key in TRAIT_HUES) return TRAIT_HUES[key];
  let h = 0;
  for (const ch of key) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

/** The card's strongest trait: drives its colour and subtitle. */
export function signatureTrait(card: Card): string {
  return Object.entries(card.traits).sort((a, b) => b[1] - a[1])[0]?.[0] ?? "";
}

export function initials(name: string): string {
  const words = name.replace(/[()]/g, "").split(/\s+/).filter(Boolean);
  return (words.length > 1 ? words[0][0] + words[1][0] : name.slice(0, 2)).toUpperCase();
}
