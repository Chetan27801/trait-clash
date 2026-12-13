// Pure client-side state: server message in, new UI state out. No React, no sockets,
// so it can be unit-tested (game.test.ts).

import type { GameEvent, GameOverReason, PlayerId, PlayerView, ServerMsg } from "./protocol";

export type Status = "connecting" | "waiting" | "playing" | "closed";
export type Tone = "good" | "bad" | "neutral";

export interface LogEntry {
  id: number;
  text: string;
  tone: Tone;
}

export interface Reveal {
  round: number;
  yourCard: string;
  theirCard: string;
  yourValue: number;
  theirValue: number;
  trait: string;
  outcome: "win" | "loss" | "tie";
}

export interface GameState {
  status: Status;
  view: PlayerView | null;
  deadline: number | null; // Unix seconds
  log: LogEntry[];
  lastReveal: Reveal | null;
  lastTrait: string | null; // trait of the current attack, kept for the reveal
  endReason: GameOverReason | null;
  names: Record<string, string>; // card id -> display name, for cards we've seen
  error: string | null;
  closeReason: string | null;
  nextLogId: number;
}

export const initialState: GameState = {
  status: "connecting",
  view: null,
  deadline: null,
  log: [],
  lastReveal: null,
  lastTrait: null,
  endReason: null,
  names: {},
  error: null,
  closeReason: null,
  nextLogId: 1,
};

const MAX_LOG = 60;

export function reduce(state: GameState, msg: ServerMsg): GameState {
  switch (msg.type) {
    case "waiting":
      return { ...state, status: "waiting", error: null };
    case "error":
      return { ...state, error: msg.message || msg.code };
    case "state": {
      // Deliveries can overtake each other (the server sends outside the room lock),
      // so a message with an older version than what we show is stale: drop it.
      if (state.view && msg.view.version < state.view.version) return state;

      const names = { ...state.names };
      for (const c of msg.view.hand) names[c.id] = c.name;
      if (msg.view.pending?.card) names[msg.view.pending.card.id] = msg.view.pending.card.name;

      let { log, nextLogId, lastReveal, lastTrait, endReason } = state;
      const added: LogEntry[] = [];
      for (const event of msg.events) {
        if (event.type === "attack_declared") lastTrait = event.trait;
        if (event.type === "game_over") endReason = event.reason;
        if (event.type === "revealed") {
          lastReveal = toReveal(event, msg.view, names, lastTrait);
        }
        const line = describe(event, msg.view.you, names);
        if (line) added.push({ id: nextLogId++, ...line });
      }
      if (added.length) log = [...added.reverse(), ...log].slice(0, MAX_LOG);

      return {
        ...state,
        status: "playing",
        view: msg.view,
        deadline: msg.deadline,
        names,
        log,
        nextLogId,
        lastReveal,
        lastTrait,
        endReason,
        error: null,
      };
    }
  }
}

export function closed(state: GameState, reason: string): GameState {
  return { ...state, status: "closed", closeReason: reason };
}

// ---------- display helpers ----------
export function cardName(id: string, names: Record<string, string>): string {
  // Opponent cards we never held only arrive as ids ("satoru-gojo"): prettify the slug.
  return names[id] ?? titleCase(id.replace(/-/g, " "));
}

export function traitLabel(key: string): string {
  return titleCase(key.replace(/_/g, " "));
}

function titleCase(s: string): string {
  return s.replace(/\b\w/g, (ch) => ch.toUpperCase());
}

function toReveal(
  e: Extract<GameEvent, { type: "revealed" }>,
  view: PlayerView,
  names: Record<string, string>,
  trait: string | null,
): Reveal {
  // `view` is already the NEXT round's view. The server swaps roles and bumps the round
  // at the end of every round (even the last one, R8), so last round's attacker is
  // whoever is NOT attacking now.
  const youAttacked = view.attacker !== view.you;
  const [mine, theirs] = youAttacked
    ? [e.attacker_card_id, e.defender_card_id]
    : [e.defender_card_id, e.attacker_card_id];
  const [mv, tv] = youAttacked
    ? [e.attacker_value, e.defender_value]
    : [e.defender_value, e.attacker_value];
  return {
    round: view.round - 1,
    yourCard: cardName(mine, names),
    theirCard: cardName(theirs, names),
    yourValue: mv,
    theirValue: tv,
    trait: trait ? traitLabel(trait) : "",
    outcome: e.winner === null ? "tie" : e.winner === view.you ? "win" : "loss",
  };
}

function describe(
  e: GameEvent,
  you: PlayerId,
  names: Record<string, string>,
): { text: string; tone: Tone } | null {
  const who = (p: PlayerId) => (p === you ? "You" : "Opponent");
  switch (e.type) {
    case "round_started":
      return { text: `Round ${e.round}: ${who(e.attacker)} attack${e.attacker === you ? "" : "s"}.`, tone: "neutral" };
    case "attack_declared":
      return { text: `Attack on ${traitLabel(e.trait)} for ${e.bet} CE.`, tone: "neutral" };
    case "raised":
      return { text: `Raised! Stake is now ${e.stake} CE.`, tone: "neutral" };
    case "folded":
      return {
        text: `${who(e.player)} folded and lost ${e.ce_lost} CE.`,
        tone: e.player === you ? "bad" : "good",
      };
    case "revealed": {
      const a = cardName(e.attacker_card_id, names);
      const d = cardName(e.defender_card_id, names);
      const result = e.winner === null ? "Tie." : e.winner === you ? "You win the clash." : "Opponent wins the clash.";
      return {
        text: `${a} (${e.attacker_value}) vs ${d} (${e.defender_value}). ${result}`,
        tone: e.winner === null ? "neutral" : e.winner === you ? "good" : "bad",
      };
    }
    case "card_captured":
      return {
        text: `${who(e.by)} captured ${cardName(e.card_id, names)}.`,
        tone: e.by === you ? "good" : "bad",
      };
    case "game_over":
      return {
        text: e.winner === null ? "Game over: draw." : e.winner === you ? "Game over: you win!" : "Game over: you lose.",
        tone: e.winner === null ? "neutral" : e.winner === you ? "good" : "bad",
      };
  }
}

export const REASON_TEXT: Record<string, string> = {
  no_cards: "a player ran out of cards",
  no_ce: "a player ran out of Cursed Energy",
  max_rounds: "15 rounds were played",
};
