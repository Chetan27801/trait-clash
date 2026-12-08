"""R1: build the round-1 GameState from a card pool and a seed. Pure, no I/O."""

import random
from collections.abc import Sequence

from app.engine.types import Card, GameConfig, GameState, Phase, PlayerState

DEFAULT_CONFIG = GameConfig()


def new_game(
    cards: Sequence[Card], seed: int, config: GameConfig = DEFAULT_CONFIG
) -> GameState:
    """Same cards + same seed -> identical game. Raises ValueError on a bad pool."""
    _validate_pool(cards, config)

    # Sort first so the seed is the only source of randomness (DB row order is not stable).
    pool = sorted(cards, key=lambda c: c.id)
    rng = random.Random(seed)  # local RNG: never touch the global one
    rng.shuffle(pool)  # pool is our own copy, so the caller's sequence is untouched

    n, h = config.deck_size, config.hand_size
    deck0, deck1 = tuple(pool[:n]), tuple(pool[n : 2 * n])

    p0 = PlayerState(deck=deck0[h:], hand=deck0[:h], ce=config.starting_ce)
    # Player 1 starts with an empty hand; R8 fills it when they first attack.
    p1 = PlayerState(deck=deck1, hand=(), ce=config.starting_ce)

    return GameState(
        config=config,
        players=(p0, p1),
        attacker=0,
        round=1,
        phase=Phase.AWAIT_ATTACK,
    )


def _validate_pool(cards: Sequence[Card], config: GameConfig) -> None:
    needed = 2 * config.deck_size
    if len(cards) < needed:
        raise ValueError(f"need at least {needed} cards, got {len(cards)}")

    ids = [c.id for c in cards]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"duplicate card ids: {dupes}")

    # rules._resolve reads the defender card's value for the attacker's trait,
    # so every card must have exactly the same trait keys.
    expected = set(cards[0].traits)
    mismatched = sorted(c.id for c in cards if set(c.traits) != expected)
    if mismatched:
        raise ValueError(f"cards with mismatched trait keys: {mismatched}")
