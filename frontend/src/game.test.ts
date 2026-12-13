import { describe, expect, it } from "vitest";

import { cardName, initialState, reduce, traitLabel, type GameState } from "./game";
import type { GameEvent, PlayerView, ServerMsg } from "./protocol";

function view(overrides: Partial<PlayerView> = {}): PlayerView {
  return {
    you: 0,
    round: 1,
    phase: "await_attack",
    attacker: 0,
    your_turn: true,
    ce: 100,
    hand: [{ id: "satoru-gojo", name: "Satoru Gojo", traits: { speed: 95 } }],
    deck_count: 7,
    opponent: { ce: 100, hand_count: 0, deck_count: 10 },
    pending: null,
    allowed: ["attack"],
    bet_range: [5, 30],
    winner: null,
    version: 0,
    ...overrides,
  };
}

function state(v: PlayerView, events: GameEvent[] = [], deadline = 123): ServerMsg {
  return { type: "state", view: v, events, deadline };
}

describe("reduce", () => {
  it("waiting -> playing", () => {
    let s = reduce(initialState, { type: "waiting" });
    expect(s.status).toBe("waiting");
    s = reduce(s, state(view()));
    expect(s.status).toBe("playing");
    expect(s.deadline).toBe(123);
  });

  it("drops a state message older than the one shown", () => {
    const newer = reduce(initialState, state(view({ version: 5, ce: 90 })));
    const after = reduce(newer, state(view({ version: 4, ce: 100 })));
    expect(after).toBe(newer);
  });

  it("accepts the same version again (rejoin resend)", () => {
    const s1 = reduce(initialState, state(view({ version: 3 })));
    const s2 = reduce(s1, state(view({ version: 3 }), [], 999));
    expect(s2.deadline).toBe(999);
  });

  it("remembers names of cards seen in hand", () => {
    const s = reduce(initialState, state(view()));
    expect(cardName("satoru-gojo", s.names)).toBe("Satoru Gojo");
  });

  it("errors don't wipe the board", () => {
    const s = reduce(reduce(initialState, state(view())), { type: "error", code: "bad_bet", message: "nope" });
    expect(s.error).toBe("nope");
    expect(s.view).not.toBeNull();
  });

  it("builds the reveal from YOUR side when you attacked", () => {
    let s: GameState = reduce(initialState, state(view()));
    s = reduce(s, state(view({ version: 1, phase: "await_defense", your_turn: false }), [
      { type: "attack_declared", trait: "speed", bet: 10 },
    ]));
    // After the round, roles swap: opponent (1) attacks round 2.
    s = reduce(
      s,
      state(view({ version: 2, round: 2, attacker: 1, your_turn: false }), [
        {
          type: "revealed",
          attacker_card_id: "satoru-gojo",
          defender_card_id: "kenjaku",
          attacker_value: 95,
          defender_value: 80,
          winner: 0,
        },
        { type: "card_captured", by: 0, card_id: "kenjaku" },
        { type: "round_started", round: 2, attacker: 1 },
      ]),
    );
    expect(s.lastReveal).toEqual({
      round: 1,
      yourCard: "Satoru Gojo",
      theirCard: "Kenjaku",
      yourValue: 95,
      theirValue: 80,
      trait: "Speed",
      outcome: "win",
    });
    expect(s.log[0].text).toBe("Round 2: Opponent attacks.");
    expect(s.log.map((l) => l.tone)).toContain("good");
  });

  it("builds the reveal from YOUR side when you defended", () => {
    const s = reduce(
      initialState,
      state(view({ you: 1, attacker: 1, round: 2, version: 4 }), [
        {
          type: "revealed",
          attacker_card_id: "toji-fushiguro",
          defender_card_id: "mai-zenin",
          attacker_value: 99,
          defender_value: 58,
          winner: 0,
        },
      ]),
    );
    expect(s.lastReveal?.yourCard).toBe("Mai Zenin");
    expect(s.lastReveal?.yourValue).toBe(58);
    expect(s.lastReveal?.outcome).toBe("loss");
  });

  it("records why the game ended", () => {
    const s = reduce(
      initialState,
      state(view({ phase: "game_over", round: 16, winner: 0, allowed: [] }), [
        { type: "game_over", winner: 0, reason: "max_rounds" },
      ]),
    );
    expect(s.endReason).toBe("max_rounds");
    expect(s.log[0].text).toBe("Game over: you win!");
  });
});

describe("labels", () => {
  it("formats trait keys and unknown card ids", () => {
    expect(traitLabel("cursed_energy")).toBe("Cursed Energy");
    expect(cardName("ryomen-sukuna", {})).toBe("Ryomen Sukuna");
  });
});
