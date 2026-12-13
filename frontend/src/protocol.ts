// TypeScript mirror of backend/app/ws/protocol.py and app/engine/view.py.
// The server is the source of truth: the UI renders these and never re-implements rules.

export type PlayerId = 0 | 1;
export type Phase = "await_attack" | "await_defense" | "await_raise_response" | "game_over";
export type Action = "attack" | "call" | "raise" | "fold";

export interface Card {
  id: string;
  name: string;
  traits: Record<string, number>;
}

export interface PendingView {
  trait: string;
  bet: number;
  raised: boolean;
  stake: number;
  card: Card | null; // only the attacker sees it
}

export interface PlayerView {
  you: PlayerId;
  round: number;
  phase: Phase;
  attacker: PlayerId;
  your_turn: boolean;
  ce: number;
  hand: Card[];
  deck_count: number;
  opponent: { ce: number; hand_count: number; deck_count: number };
  pending: PendingView | null;
  allowed: Action[];
  bet_range: [number, number] | null;
  winner: PlayerId | null;
  version: number;
}

export type GameOverReason = "no_cards" | "no_ce" | "max_rounds";

export type GameEvent =
  | { type: "round_started"; round: number; attacker: PlayerId }
  | { type: "attack_declared"; trait: string; bet: number }
  | { type: "raised"; stake: number }
  | { type: "folded"; player: PlayerId; ce_lost: number }
  | {
      type: "revealed";
      attacker_card_id: string;
      defender_card_id: string;
      attacker_value: number;
      defender_value: number;
      winner: PlayerId | null;
    }
  | { type: "card_captured"; by: PlayerId; card_id: string }
  | { type: "game_over"; winner: PlayerId | null; reason: GameOverReason };

export type ServerMsg =
  | { type: "waiting" }
  | { type: "state"; view: PlayerView; events: GameEvent[]; deadline: number | null }
  | { type: "error"; code: string; message: string };

export type ClientMsg =
  | { type: "attack"; card_id: string; trait: string; bet: number }
  | { type: "call" }
  | { type: "raise" }
  | { type: "fold" };

// App-defined close codes (backend/app/ws/endpoint.py) plus FastAPI's validation failure.
export const CLOSE_REASONS: Record<number, string> = {
  4001: "This room already has two players.",
  4002: "You opened this game somewhere else (another tab or device).",
  1008: "Invalid room or player name. Use letters, digits, - and _ only.",
};

export const MAX_ROUNDS = 15;
