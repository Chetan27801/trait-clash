import { useEffect, useState, type CSSProperties } from "react";

import { CatalogContext, useCatalog } from "../catalog";
import { REASON_TEXT, traitLabel, type GameState } from "../game";
import { MAX_ROUNDS, type Card, type ClientMsg, type PlayerView } from "../protocol";
import { traitHue } from "../traits";
import { useGame } from "../useGame";
import { CardBack, CardFace } from "./CardView";
import { Dock } from "./Controls";
import { CountdownRing } from "./Countdown";
import { Emblem } from "./Lobby";
import { TraitIcon } from "./TraitIcon";

interface Props {
  room: string;
  user: string;
  onLeave: () => void;
}

export function Table({ room, user, onLeave }: Props) {
  const { state, send, reconnect, waking } = useGame(room, user);
  const catalog = useCatalog();
  const [logOpen, setLogOpen] = useState(false);
  const view = state.status === "playing" ? state.view : null;

  return (
    <div className="stage">
      <header className="topbar">
        <div className="brand">
          <Emblem />
          <div>
            <div className="brand-title">Trait Clash</div>
            <div className="brand-sub">
              Room {room} · {user}
            </div>
          </div>
        </div>
        {view && (
          <div className="round-badge" aria-label={`Round ${Math.min(view.round, MAX_ROUNDS)} of ${MAX_ROUNDS}`}>
            <span className="round-n">{Math.min(view.round, MAX_ROUNDS)}</span>
            <span className="round-of">Round / {MAX_ROUNDS}</span>
          </div>
        )}
        <div className="top-right">
          {view && (
            <>
              <Score label="You" value={view.ce} tone="you" />
              <Score label="Rival" value={view.opponent.ce} tone="rival" />
            </>
          )}
          <button className="ghost" onClick={() => setLogOpen((o) => !o)}>
            Log
          </button>
          <button className="ghost" onClick={onLeave}>
            Leave
          </button>
        </div>
      </header>

      {state.status === "connecting" &&
        (waking ? (
          <Notice title="Waking up the server…">
            Free hosting puts the game server to sleep when nobody plays. It takes up to a
            minute to start; you'll join automatically.
          </Notice>
        ) : (
          <Notice title="Connecting…" />
        ))}
      {state.status === "waiting" && (
        <Notice title="Waiting for a rival">
          Share room <strong>{room}</strong> with a friend, or open this page in another tab with a
          different name.
        </Notice>
      )}
      {state.status === "closed" && (
        <Notice title="Disconnected">
          <p>{state.closeReason}</p>
          <button className="gold" onClick={reconnect}>
            Rejoin
          </button>
        </Notice>
      )}

      {view && (
        <CatalogContext.Provider value={catalog}>
          <Board view={view} state={state} send={send} onLeave={onLeave} />
        </CatalogContext.Provider>
      )}

      <aside className={`log-drawer${logOpen ? " open" : ""}`} aria-hidden={!logOpen}>
        <div className="log-head">
          <span>Game log</span>
          <button className="ghost" onClick={() => setLogOpen(false)}>
            Close
          </button>
        </div>
        <ol>
          {state.log.map((entry) => (
            <li key={entry.id} className={entry.tone}>
              {entry.text}
            </li>
          ))}
          {state.log.length === 0 && <li className="neutral">Nothing yet.</li>}
        </ol>
      </aside>

      {state.error && <div className="toast">{state.error}</div>}
    </div>
  );
}

function Board({
  view,
  state,
  send,
  onLeave,
}: {
  view: PlayerView;
  state: GameState;
  send: (msg: ClientMsg) => void;
  onLeave: () => void;
}) {
  const [cardId, setCardId] = useState<string | null>(null);
  const [trait, setTrait] = useState<string | null>(null);
  const attacking = view.allowed.includes("attack");

  // A new decision clears the selection if the card is gone or we're not attacking.
  useEffect(() => {
    if (cardId && !view.hand.some((c) => c.id === cardId)) setCardId(null);
    if (!attacking) setTrait(null);
  }, [view.version]); // eslint-disable-line react-hooks/exhaustive-deps

  const active = view.hand.find((c) => c.id === cardId) ?? view.hand[0] ?? null;
  const rivalCards = view.opponent.hand_count + view.opponent.deck_count;

  return (
    <>
      <main className="board">
        <section className="column rival">
          <div className="column-label rival">● Rival</div>
          <CardStack count={view.opponent.deck_count} />
        </section>

        <section className="column center">
          <Arena view={view} state={state} onLeave={onLeave} />
        </section>

        <section className="column you">
          <div className="column-label you">● You</div>
          {view.hand.length === 0 ? (
            // Defending with no hand: your card is the top of this face-down deck.
            <CardStack count={view.deck_count} />
          ) : (
          <Hand
            cards={view.hand}
            activeId={active?.id ?? null}
            trait={attacking ? trait : null}
            onSelect={
              attacking
                ? (id) => {
                    if (id !== active?.id) setTrait(null);
                    setCardId(id);
                  }
                : undefined
            }
            onPickTrait={attacking ? setTrait : undefined}
          />
          )}
        </section>
      </main>

      <div className="corner left">
        <span className="corner-n">{rivalCards}</span>
        <span className="corner-label">Rival cards</span>
      </div>
      <div className="corner right">
        <span className="corner-n">{view.hand.length + view.deck_count}</span>
        <span className="corner-label">Your cards</span>
      </div>

      <Dock view={view} activeCard={active} trait={trait} onPickTrait={setTrait} send={send} />
    </>
  );
}

/** Your hand as an overlapping stack: headers peek out, the active card is on top. */
function Hand({
  cards,
  activeId,
  trait,
  onSelect,
  onPickTrait,
}: {
  cards: Card[];
  activeId: string | null;
  trait: string | null;
  onSelect?: (id: string) => void;
  onPickTrait?: (trait: string) => void;
}) {
  if (cards.length === 0) return <p className="empty">No cards in hand</p>;
  const active = cards.find((c) => c.id === activeId) ?? cards[0];
  const others = cards.filter((c) => c.id !== active.id);
  return (
    <div className="hand" style={{ "--n": others.length } as CSSProperties}>
      {others.map((card, i) => (
        <div key={card.id} className="hand-slot peek" style={{ "--i": i } as CSSProperties}>
          <CardFace card={card} onSelect={onSelect ? () => onSelect(card.id) : undefined} />
        </div>
      ))}
      <div key={active.id} className="hand-slot top" style={{ "--i": others.length } as CSSProperties}>
        <CardFace
          card={active}
          className={onSelect ? "selectable" : ""}
          pickedTrait={trait}
          onPickTrait={onPickTrait}
        />
      </div>
    </div>
  );
}

function CardStack({ count }: { count: number }) {
  const shown = Math.min(count, 6);
  if (shown === 0) return <p className="empty">Deck empty</p>;
  return (
    <div className="stack" style={{ "--n": shown - 1 } as CSSProperties}>
      {Array.from({ length: shown }, (_, i) => (
        <div key={i} className="hand-slot" style={{ "--i": i } as CSSProperties}>
          <CardBack />
        </div>
      ))}
    </div>
  );
}

/** The centre circle: whose move, the current wager, the last reveal, or the result. */
function Arena({ view, state, onLeave }: { view: PlayerView; state: GameState; onLeave: () => void }) {
  const youAttack = view.attacker === view.you;
  const reveal = state.lastReveal;
  const justRevealed = reveal && reveal.round === view.round - 1 && view.phase !== "await_defense" && view.phase !== "await_raise_response";
  const p = view.pending;

  let body: JSX.Element;
  if (view.phase === "game_over") {
    const outcome = view.winner === null ? "tie" : view.winner === view.you ? "win" : "loss";
    body = (
      <div className={`arena-result ${outcome}`}>
        <div className="result-title">{{ win: "VICTORY!", loss: "DEFEATED!", tie: "DRAW!" }[outcome]}</div>
        <div className="result-sub">
          {view.ce} CE vs {view.opponent.ce} CE
        </div>
        {state.endReason && <div className="arena-note">Ended because {REASON_TEXT[state.endReason]}</div>}
        <button className="gold" onClick={onLeave}>
          New game
        </button>
      </div>
    );
  } else if (p) {
    body = (
      <div className="arena-wager">
        <div className="duel">
          {youAttack && p.card ? <CardFace card={p.card} className="mini" pickedTrait={p.trait} /> : <CardBack className="mini" label="Your card" />}
          <span className="vs small">VS</span>
          <CardBack className="mini" label={youAttack ? "Rival card" : "Rival attack"} />
        </div>
        <div className="wager-line" style={{ "--hue": traitHue(p.trait) } as CSSProperties}>
          <TraitIcon trait={p.trait} /> {traitLabel(p.trait)} · {p.stake} CE
          {p.raised && <span className="badge">raised</span>}
        </div>
        <div className="arena-note">
          {view.your_turn ? (youAttack ? "Your rival raised" : "Call, raise or fold") : "Rival is deciding…"}
        </div>
      </div>
    );
  } else if (justRevealed && reveal) {
    body = (
      <div className={`arena-reveal ${reveal.outcome}`} key={view.version}>
        <div className="pow">{{ win: "WIN!", loss: "OUCH!", tie: "DRAW!" }[reveal.outcome]}</div>
        <div className="reveal-trait">{reveal.trait}</div>
        <div className="reveal-row">
          <div>
            <div className="reveal-value">{reveal.yourValue}</div>
            <div className="reveal-name">{reveal.yourCard}</div>
          </div>
          <span className="vs small">VS</span>
          <div>
            <div className="reveal-value">{reveal.theirValue}</div>
            <div className="reveal-name">{reveal.theirCard}</div>
          </div>
        </div>
        <div className="reveal-outcome">
          {reveal.outcome === "win" ? "You take the card" : reveal.outcome === "loss" ? "Rival takes the card" : "Tie: cards return"}
        </div>
        <div className="arena-note">{view.your_turn ? "Your move: pick a trait" : "Rival is choosing…"}</div>
      </div>
    );
  } else {
    body = (
      <div className="arena-idle">
        <span className="vs">VS</span>
        <div className="arena-note">{view.your_turn ? "Your move: pick a trait" : "Rival is choosing…"}</div>
      </div>
    );
  }

  return (
    <div className="arena">
      {view.phase !== "game_over" && <CountdownRing deadline={state.deadline} />}
      <div className="arena-inner">{body}</div>
    </div>
  );
}

function Score({ label, value, tone }: { label: string; value: number; tone: "you" | "rival" }) {
  return (
    <div className={`score ${tone}`}>
      <span className="score-n">{value}</span>
      <span className="score-label">{label} CE</span>
    </div>
  );
}

function Notice({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="notice">
      <h2>{title}</h2>
      {children}
    </div>
  );
}
