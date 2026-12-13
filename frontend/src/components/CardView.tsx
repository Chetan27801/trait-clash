import { useState, type CSSProperties } from "react";

import { useCardMeta } from "../catalog";
import { traitLabel } from "../game";
import type { Card } from "../protocol";
import { initials, signatureTrait, traitHue } from "../traits";
import { TraitIcon } from "./TraitIcon";

interface FaceProps {
  card: Card;
  pickedTrait?: string | null;
  onPickTrait?: (trait: string) => void;
  onSelect?: () => void;
  className?: string;
}

/** A face-up card: rarity header, portrait (or generated speed-line art), stat plate.
 *  Sized in em, so a parent scales it by changing font-size. */
export function CardFace({ card, pickedTrait, onPickTrait, onSelect, className = "" }: FaceProps) {
  const meta = useCardMeta(card.id);
  const rarity = meta?.rarity ?? "rare";
  const sig = signatureTrait(card);
  const style = { "--hue": traitHue(sig) } as CSSProperties;

  return (
    <div
      className={`card-face r-${rarity} ${className}`}
      style={style}
      onClick={onSelect}
      role={onSelect ? "button" : undefined}
      tabIndex={onSelect ? 0 : undefined}
      aria-label={card.name}
    >
      <header className="card-head">
        <h4>{card.name}</h4>
        <span className="rarity-tag">{rarity}</span>
      </header>
      <Portrait name={card.name} imageUrl={meta?.image_url ?? null} sigLabel={traitLabel(sig)} />
      <ul className="card-stats">
        {Object.entries(card.traits).map(([key, value]) => (
          <li
            key={key}
            className={pickedTrait === key ? "picked" : undefined}
            style={{ "--hue": traitHue(key), "--v": value } as CSSProperties}
            onClick={
              onPickTrait
                ? (e) => {
                    e.stopPropagation();
                    onSelect?.();
                    onPickTrait(key);
                  }
                : undefined
            }
          >
            <TraitIcon trait={key} />
            <span className="stat-label">{traitLabel(key)}</span>
            <span className="stat-value">{value}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Real art when the catalog has an image that loads; otherwise generated art. */
function Portrait({ name, imageUrl, sigLabel }: { name: string; imageUrl: string | null; sigLabel: string }) {
  const [broken, setBroken] = useState(false);
  const showImage = imageUrl !== null && !broken;
  return (
    <div className={`card-art${showImage ? " has-image" : ""}`}>
      {showImage ? (
        <img src={imageUrl} alt={name} loading="lazy" onError={() => setBroken(true)} />
      ) : (
        <span className="monogram" aria-hidden="true">
          {initials(name)}
        </span>
      )}
      <span className="sig-tag">{sigLabel}</span>
    </div>
  );
}

/** A face-down card. */
export function CardBack({ className = "", label }: { className?: string; label?: string }) {
  return (
    <div className={`card-back ${className}`}>
      <div className="back-burst">
        <span>TC</span>
      </div>
      {label && <span className="back-label">{label}</span>}
    </div>
  );
}
