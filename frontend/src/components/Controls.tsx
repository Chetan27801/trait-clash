import { useEffect, useState, type CSSProperties } from "react";

import { traitLabel } from "../game";
import type { Card, ClientMsg, PlayerView } from "../protocol";
import { traitHue } from "../traits";
import { TraitIcon } from "./TraitIcon";

interface Props {
  view: PlayerView;
  activeCard: Card | null;
  trait: string | null;
  onPickTrait: (trait: string) => void;
  send: (msg: ClientMsg) => void;
}

/** The bottom dock. Every button comes from view.allowed: the server decides what's legal. */
export function Dock({ view, activeCard, trait, onPickTrait, send }: Props) {
  const range = view.bet_range;
  const [bet, setBet] = useState(range?.[0] ?? 0);

  useEffect(() => {
    if (range) setBet((b) => Math.min(Math.max(b, range[0]), range[1]));
  }, [range?.[0], range?.[1]]); // eslint-disable-line react-hooks/exhaustive-deps

  if (view.phase === "game_over") return null;

  if (!view.your_turn) {
    return (
      <div className="dock">
        <p className="dock-hint">Waiting for your rival…</p>
      </div>
    );
  }

  if (view.allowed.includes("attack") && range && activeCard) {
    const ready = trait !== null;
    return (
      <div className="dock">
        <div className="chips">
          {Object.entries(activeCard.traits).map(([key, value]) => (
            <button
              key={key}
              className={`chip${trait === key ? " picked" : ""}`}
              style={{ "--hue": traitHue(key) } as CSSProperties}
              onClick={() => onPickTrait(key)}
            >
              <TraitIcon trait={key} />
              <span className="chip-text">
                <span className="chip-label">{traitLabel(key)}</span>
                <span className="chip-value">{value}</span>
              </span>
            </button>
          ))}
        </div>
        <div className="wager">
          <label className="stake">
            <span className="chip-label">Stake</span>
            <input
              type="range"
              min={range[0]}
              max={range[1]}
              value={bet}
              onChange={(e) => setBet(Number(e.target.value))}
              aria-label="Stake"
            />
            <span className="stake-value">{bet} CE</span>
          </label>
          <button
            className="gold"
            disabled={!ready}
            onClick={() => ready && send({ type: "attack", card_id: activeCard.id, trait, bet })}
          >
            {ready ? `Attack on ${traitLabel(trait)}` : "Pick a trait"}
          </button>
        </div>
        <p className="dock-hint">
          Pick a trait · <strong>higher value takes the card</strong> · loser pays the stake
        </p>
      </div>
    );
  }

  const stake = view.pending?.stake ?? 0;
  return (
    <div className="dock">
      <div className="chips">
        {view.allowed.includes("call") && (
          <button className="gold" onClick={() => send({ type: "call" })}>
            Call · {stake} CE
          </button>
        )}
        {view.allowed.includes("raise") && (
          <button className="chip plain" onClick={() => send({ type: "raise" })}>
            Raise to {stake * 2} CE
          </button>
        )}
        {view.allowed.includes("fold") && (
          <button className="chip danger" onClick={() => send({ type: "fold" })}>
            Fold · lose {Math.floor(stake / 2)} CE
          </button>
        )}
      </div>
      <p className="dock-hint">
        {view.phase === "await_raise_response"
          ? "Your rival raised. Call to reveal, or fold."
          : "Your card is the top of your deck, face down. Do you trust it?"}
      </p>
    </div>
  );
}
