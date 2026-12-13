// Small line icons for the known traits; anything else gets a diamond.
const PATHS: Record<string, string> = {
  cursed_energy: "M8 1.5c1.8 2.4 3.8 4.3 3.8 7a3.8 3.8 0 0 1-7.6 0c0-1.3.6-2.4 1.5-3.3.2 1.2.9 2 1.8 2.3C7 5.6 7.3 3.4 8 1.5Z",
  technique: "M8 1.5l1.6 4.4 4.4 1.6-4.4 1.6L8 13.5l-1.6-4.4L2 7.5l4.4-1.6L8 1.5Z",
  physical: "M2.5 6v4M4.5 4.5v7M11.5 4.5v7M13.5 6v4M4.5 8h7",
  speed: "M2.5 3.5 7 8l-4.5 4.5M8.5 3.5 13 8l-4.5 4.5",
  domain: "M8 1.8a6.2 6.2 0 1 0 0 12.4A6.2 6.2 0 0 0 8 1.8Zm0 3.4a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6Z",
  intellect: "M1.5 8S4 3.5 8 3.5 14.5 8 14.5 8 12 12.5 8 12.5 1.5 8 1.5 8Zm6.5-2a2 2 0 1 0 0 4 2 2 0 0 0 0-4Z",
};
const FALLBACK = "M8 2l5 6-5 6-5-6 5-6Z";

export function TraitIcon({ trait }: { trait: string }) {
  return (
    <svg className="trait-icon" viewBox="0 0 16 16" aria-hidden="true">
      <path d={PATHS[trait] ?? FALLBACK} />
    </svg>
  );
}
