import random

import pytest

from app.engine.errors import IllegalAction
from app.engine.rules import apply
from app.engine.setup import new_game
from app.engine.types import (
    Action,
    Attack,
    Call,
    Fold,
    GameState,
    Phase,
    PlayerId,
    Raise,
    Timeout,
)
from app.store.codec import decode_state, encode_state
from tests.engine.conftest import make_cards


def test_round_trip_of_a_new_game() -> None:
    s = new_game(make_cards(20), seed=1)
    assert decode_state(encode_state(s)) == s


def test_decoded_types_are_exact() -> None:
    """Equality alone would accept lists for tuples; the engine relies on tuples."""
    s = decode_state(encode_state(new_game(make_cards(20), seed=1)))
    assert isinstance(s.players, tuple)
    assert isinstance(s.players[0].hand, tuple) and isinstance(s.players[0].deck, tuple)
    assert s.phase is Phase.AWAIT_ATTACK


@pytest.mark.parametrize("seed", range(100))
def test_round_trip_at_every_step_of_random_games(seed: int) -> None:
    rng = random.Random(seed)
    s: GameState = new_game(make_cards(20), seed=seed)
    states = [s]
    for _ in range(2000):
        if s.phase is Phase.GAME_OVER:
            break
        p: PlayerId = rng.choice((0, 1))
        hand = s.players[p].hand
        options: list[Action] = [
            Call(p),
            Raise(p),
            Fold(p),
            Timeout(p),
            Attack(
                p,
                hand[0].id if hand else "x",
                rng.choice("abc"),
                rng.randint(5, 30),
            ),
        ]
        action = rng.choice(options)
        try:
            s, _ = apply(s, action)
        except IllegalAction:
            continue
        states.append(s)
    for state in states:
        assert decode_state(encode_state(state)) == state


def test_rejects_corrupt_seat() -> None:
    raw = encode_state(new_game(make_cards(20), seed=1)).replace(
        '"attacker":0', '"attacker":7'
    )
    with pytest.raises(ValueError, match="invalid seat"):
        decode_state(raw)
