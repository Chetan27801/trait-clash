import json
import random
from dataclasses import asdict, replace

import pytest

from app.engine.errors import IllegalAction
from app.engine.rules import apply
from app.engine.setup import new_game
from app.engine.types import (
    Action,
    Attack,
    AttackDeclared,
    Call,
    Fold,
    GameState,
    Phase,
    PlayerId,
    Raise,
    Raised,
    Timeout,
    other,
)
from app.engine.view import PlayerView, view_for
from tests.engine.conftest import make_cards


def start() -> GameState:
    return new_game(make_cards(20), seed=0)


def attacked(bet: int = 10, start_state: GameState | None = None) -> GameState:
    s = start_state or start()
    s, _ = apply(s, Attack(0, s.players[0].hand[0].id, "a", bet))
    return s


def with_p1_ce(s: GameState, ce: int) -> GameState:
    return replace(s, players=(s.players[0], replace(s.players[1], ce=ce)))


def to_json(view: PlayerView) -> str:
    return json.dumps(asdict(view), default=str)


def hidden_ids(state: GameState, player: PlayerId) -> set[str]:
    """Card ids this player must never see."""
    me, opp = state.players[player], state.players[other(player)]
    hidden = {c.id for c in (*me.deck, *opp.hand, *opp.deck)}
    if state.pending is not None and player != state.attacker:
        hidden.add(state.pending.card.id)
    return hidden


def leaked(view: PlayerView, hidden: set[str]) -> set[str]:
    text = to_json(view)
    return {cid for cid in hidden if f'"{cid}"' in text}


# ---------- visibility ----------
def test_own_hand_visible_opponent_hand_counted() -> None:
    s = start()
    v0, v1 = view_for(s, 0), view_for(s, 1)
    assert v0.hand == s.players[0].hand
    assert v1.opponent.hand_count == 3
    assert leaked(v1, {c.id for c in s.players[0].hand}) == set()


def test_decks_are_counts_only() -> None:
    s = start()
    v0 = view_for(s, 0)
    assert (v0.deck_count, v0.opponent.deck_count) == (7, 10)
    assert leaked(v0, {c.id for p in s.players for c in p.deck}) == set()


def test_pending_card_visible_to_attacker_only() -> None:
    s = attacked(bet=10)
    assert s.pending is not None
    att, dfn = view_for(s, 0), view_for(s, 1)
    assert att.pending is not None and att.pending.card == s.pending.card
    assert dfn.pending is not None and dfn.pending.card is None
    assert (dfn.pending.trait, dfn.pending.bet, dfn.pending.stake) == ("a", 10, 10)
    assert leaked(dfn, {s.pending.card.id}) == set()


def test_pending_stake_after_raise() -> None:
    s, _ = apply(attacked(bet=10), Raise(1))
    v = view_for(s, 1)
    assert v.pending is not None and (v.pending.raised, v.pending.stake) == (True, 20)


# ---------- allowed actions and bet range ----------
@pytest.mark.parametrize(
    ("setup", "player", "expected"),
    [
        ("start", 0, ("attack",)),
        ("start", 1, ()),
        ("attacked", 0, ()),
        ("attacked", 1, ("call", "raise", "fold")),
        ("raised", 0, ("call", "fold")),
        ("raised", 1, ()),
    ],
)
def test_allowed_actions_per_phase(
    setup: str, player: PlayerId, expected: tuple[str, ...]
) -> None:
    s = {
        "start": start(),
        "attacked": attacked(),
        "raised": apply(attacked(), Raise(1))[0],
    }[setup]
    v = view_for(s, player)
    assert v.allowed == expected
    assert v.your_turn == bool(expected)


def test_raise_not_offered_when_it_cannot_be_covered() -> None:
    # p1 has 15 CE: a bet of 10 is legal, but a raise to 20 is not.
    s = attacked(bet=10, start_state=with_p1_ce(start(), 15))
    assert view_for(s, 1).allowed == ("call", "fold")


def test_bet_range_only_for_attacker_and_capped_by_lower_ce() -> None:
    s = start()
    assert view_for(s, 0).bet_range == (5, 30)
    assert view_for(s, 1).bet_range is None
    assert view_for(with_p1_ce(s, 12), 0).bet_range == (5, 12)


def test_offered_actions_are_actually_legal() -> None:
    """Every action the view offers must be accepted by apply()."""
    s = attacked()
    builders: dict[str, Action] = {"call": Call(1), "raise": Raise(1), "fold": Fold(1)}
    for name in view_for(s, 1).allowed:
        apply(s, builders[name])  # must not raise


# ---------- random play: nothing hidden ever leaks ----------
def _random_action(s: GameState, rng: random.Random) -> Action:
    p: PlayerId = rng.choice((0, 1))
    if rng.random() < 0.5:
        return rng.choice((Call(p), Raise(p), Fold(p), Timeout(p)))
    hand = s.players[p].hand
    cid = rng.choice(hand).id if hand else "missing"
    return Attack(p, cid, rng.choice(("a", "b", "c")), rng.randint(5, 30))


@pytest.mark.parametrize("seed", range(100))
def test_no_hidden_id_leaks_in_random_play(seed: int) -> None:
    rng = random.Random(seed)
    s = new_game(make_cards(20), seed=seed)
    for _ in range(3000):
        for p in (0, 1):
            assert leaked(view_for(s, p), hidden_ids(s, p)) == set(), (seed, p, s.phase)
        if s.phase is Phase.GAME_OVER:
            break
        try:
            s, events = apply(s, _random_action(s, rng))
        except IllegalAction:
            continue
        # Events are broadcast to both players, so pre-reveal events carry no card ids.
        all_ids = {c.id for c in make_cards(20)}
        for e in events:
            if isinstance(e, AttackDeclared | Raised):
                assert not any(f'"{cid}"' in json.dumps(asdict(e)) for cid in all_ids)
    assert s.phase is Phase.GAME_OVER
