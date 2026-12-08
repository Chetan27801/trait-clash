"""Tests for app.engine.rules. Test names reference the R-numbers in the rules docstring.

Most tests build a small hand-made state so every card and CE value is known.
"""

import random
from dataclasses import fields

import pytest

from app.engine.errors import IllegalAction
from app.engine.rules import apply
from app.engine.setup import new_game
from app.engine.types import (
    Action,
    Attack,
    AttackDeclared,
    Call,
    Card,
    CardCaptured,
    Event,
    Fold,
    Folded,
    GameConfig,
    GameOver,
    GameOverReason,
    GameState,
    Phase,
    PlayerId,
    PlayerState,
    Raise,
    Raised,
    Revealed,
    RoundStarted,
    Timeout,
)
from tests.engine.conftest import make_cards


# ---------- helpers ----------
def card(id: str, a: int = 50, b: int = 50) -> Card:
    return Card(id=id, name=id, traits={"a": a, "b": b})


def make_state(
    *,
    p0_hand: tuple[Card, ...] = (),
    p0_deck: tuple[Card, ...] = (),
    p1_hand: tuple[Card, ...] = (),
    p1_deck: tuple[Card, ...] = (),
    ce: tuple[int, int] = (100, 100),
    attacker: PlayerId = 0,
    round: int = 1,
    config: GameConfig | None = None,
) -> GameState:
    return GameState(
        config=config or GameConfig(),
        players=(
            PlayerState(deck=p0_deck, hand=p0_hand, ce=ce[0]),
            PlayerState(deck=p1_deck, hand=p1_hand, ce=ce[1]),
        ),
        attacker=attacker,
        round=round,
        phase=Phase.AWAIT_ATTACK,
    )


def play(state: GameState, *actions: Action) -> tuple[GameState, list[Event]]:
    """Apply actions in order; return the final state and all events."""
    events: list[Event] = []
    for action in actions:
        state, new_events = apply(state, action)
        events.extend(new_events)
    return state, events


def ids(cards: tuple[Card, ...]) -> list[str]:
    return [c.id for c in cards]


def ces(state: GameState) -> tuple[int, int]:
    return state.players[0].ce, state.players[1].ce


def assert_illegal(state: GameState, action: Action, code: str) -> None:
    with pytest.raises(IllegalAction) as exc:
        apply(state, action)
    assert exc.value.code == code


# Standard round-1 setup: p0 attacks with STRONG (a=80) against p1's WEAK (a=20).
STRONG, SPARE, P0_DECK = card("strong", a=80), card("spare"), card("p0-deck")
WEAK, P1_DECK = card("weak", a=20), card("p1-deck")


@pytest.fixture
def s0() -> GameState:
    return make_state(
        p0_hand=(STRONG, SPARE), p0_deck=(P0_DECK,), p1_deck=(WEAK, P1_DECK)
    )


def attack(bet: int = 10, card_id: str = "strong", trait: str = "a") -> Attack:
    return Attack(player=0, card_id=card_id, trait=trait, bet=bet)


# ---------- R2: attack ----------
def test_r2_attack_moves_card_to_pending(s0: GameState) -> None:
    s, events = apply(s0, attack(bet=10))
    assert s.phase is Phase.AWAIT_DEFENSE
    assert ids(s.players[0].hand) == ["spare"]
    assert s.pending is not None
    assert (s.pending.card, s.pending.trait, s.pending.bet) == (STRONG, "a", 10)
    assert events == [AttackDeclared(trait="a", bet=10)]
    assert ces(s) == (100, 100)  # chips move only at resolution


def test_r2_attack_event_hides_the_card() -> None:
    assert {f.name for f in fields(AttackDeclared)} == {"trait", "bet"}


@pytest.mark.parametrize("bet", [5, 30])
def test_r2_bet_at_limits_is_legal(s0: GameState, bet: int) -> None:
    s, _ = apply(s0, attack(bet=bet))
    assert s.pending is not None and s.pending.bet == bet


@pytest.mark.parametrize("bet", [4, 31, 0, -5])
def test_r2_bet_outside_limits_rejected(s0: GameState, bet: int) -> None:
    assert_illegal(s0, attack(bet=bet), "bad_bet")


@pytest.mark.parametrize("ce", [(12, 100), (100, 12)])
def test_r2_bet_capped_by_either_players_ce(ce: tuple[int, int]) -> None:
    s = make_state(p0_hand=(STRONG,), p1_deck=(WEAK,), ce=ce)
    assert_illegal(s, attack(bet=13), "bad_bet")
    apply(s, attack(bet=12))  # exactly the cap is fine


def test_r2_card_must_be_in_hand(s0: GameState) -> None:
    assert_illegal(s0, attack(card_id="p0-deck"), "card_not_in_hand")


def test_r2_trait_must_exist(s0: GameState) -> None:
    assert_illegal(s0, attack(trait="speed"), "unknown_trait")


def test_r2_only_attacker_can_attack(s0: GameState) -> None:
    assert_illegal(
        s0, Attack(player=1, card_id="weak", trait="a", bet=10), "not_your_turn"
    )


@pytest.mark.parametrize("action", [Call(0), Raise(0), Fold(0)])
def test_r2_only_attack_allowed_in_attack_phase(s0: GameState, action: Action) -> None:
    assert_illegal(s0, action, "wrong_phase")


# ---------- R3: defense ----------
def test_r3_call_resolves_attacker_wins(s0: GameState) -> None:
    s, events = play(s0, attack(bet=10), Call(1))
    assert ces(s) == (110, 90)
    assert ids(s.players[0].deck) == [
        "p0-deck",
        "strong",
        "weak",
    ]  # winner's card, then captured
    assert events[1:] == [
        Revealed("strong", "weak", 80, 20, winner=0),
        CardCaptured(by=0, card_id="weak"),
        RoundStarted(round=2, attacker=1),
    ]


def test_r3_raise_doubles_stake(s0: GameState) -> None:
    s, events = play(s0, attack(bet=10), Raise(1))
    assert s.phase is Phase.AWAIT_RAISE_RESPONSE
    assert s.pending is not None and s.pending.raised
    assert events[-1] == Raised(stake=20)
    assert ces(s) == (100, 100)


def test_r3_raise_only_once(s0: GameState) -> None:
    s, _ = play(s0, attack(), Raise(1))
    assert_illegal(s, Raise(0), "wrong_phase")
    assert_illegal(s, Raise(1), "wrong_phase")


@pytest.mark.parametrize("ce", [(15, 100), (100, 15)])
def test_r3_raise_needs_both_players_to_cover(ce: tuple[int, int]) -> None:
    s = make_state(p0_hand=(STRONG,), p1_deck=(WEAK,), ce=ce)
    s, _ = apply(s, attack(bet=10))
    assert_illegal(s, Raise(1), "cannot_cover_raise")


def test_r3_only_defender_responds(s0: GameState) -> None:
    s, _ = apply(s0, attack())
    for action in (Call(0), Raise(0), Fold(0)):
        assert_illegal(s, action, "not_your_turn")


# ---------- R4: raise response ----------
def test_r4_attacker_calls_raise_at_double_stake(s0: GameState) -> None:
    s, _ = play(s0, attack(bet=10), Raise(1), Call(0))
    assert ces(s) == (120, 80)


def test_r4_only_attacker_responds_to_raise(s0: GameState) -> None:
    s, _ = play(s0, attack(), Raise(1))
    assert_illegal(s, Call(1), "not_your_turn")
    assert_illegal(s, Fold(1), "not_your_turn")


# ---------- R5: fold ----------
def test_r5_defender_fold_pays_half_rounded_down(s0: GameState) -> None:
    s, events = play(s0, attack(bet=7), Fold(1))
    assert ces(s) == (103, 97)
    assert Folded(player=1, ce_lost=3) in events


def test_r5_attacker_fold_after_raise_pays_half_of_double(s0: GameState) -> None:
    s, events = play(s0, attack(bet=10), Raise(1), Fold(0))
    assert ces(s) == (90, 110)
    assert Folded(player=0, ce_lost=10) in events


def test_r5_fold_returns_cards_without_capture(s0: GameState) -> None:
    s, events = play(s0, attack(), Fold(1))
    assert ids(s.players[0].deck) == ["p0-deck", "strong"]
    # p1's deck was [weak, p1-deck]; weak goes to the bottom, then p1 (new attacker) refills.
    assert ids(s.players[1].hand) == ["p1-deck", "weak"]
    assert not any(isinstance(e, CardCaptured | Revealed) for e in events)


# ---------- R6: resolve ----------
def test_r6_defender_wins_and_captures() -> None:
    s = make_state(
        p0_hand=(card("low", a=10),),
        p0_deck=(card("x"),),
        p1_deck=(card("high", a=90), card("y")),
    )
    s, events = play(s, attack(card_id="low", bet=10), Call(1))
    assert ces(s) == (90, 110)
    # p1 is the new attacker, so their deck [y, high, low] is drawn into the hand.
    assert ids(s.players[1].hand) == ["y", "high", "low"]
    assert CardCaptured(by=1, card_id="low") in events


def test_r6_compares_the_chosen_trait() -> None:
    s = make_state(
        p0_hand=(card("atk", a=90, b=10),), p1_deck=(card("def", a=10, b=90),)
    )
    s, events = play(s, attack(card_id="atk", trait="b"), Call(1))
    assert Revealed("atk", "def", 10, 90, winner=1) in events


def test_r6_tie_moves_no_ce_and_returns_cards() -> None:
    s = make_state(
        p0_hand=(card("t0", a=50),),
        p0_deck=(card("x"),),
        p1_deck=(card("t1", a=50), card("y")),
    )
    s, events = play(s, attack(card_id="t0", bet=10), Call(1))
    assert ces(s) == (100, 100)
    assert ids(s.players[0].deck) == ["x", "t0"]
    assert ids(s.players[1].hand) == ["y", "t1"]
    assert Revealed("t0", "t1", 50, 50, winner=None) in events
    assert not any(isinstance(e, CardCaptured) for e in events)


def test_r6_defender_with_empty_deck_plays_from_hand() -> None:
    s = make_state(p0_hand=(STRONG,), p0_deck=(card("x"),), p1_hand=(WEAK, card("h2")))
    s, events = play(s, attack(), Call(1))
    assert Revealed("strong", "weak", 80, 20, winner=0) in events
    assert ids(s.players[1].hand) == ["h2"]


# ---------- R7: timeout ----------
def test_r7_timeout_in_defense_equals_fold(s0: GameState) -> None:
    s, _ = apply(s0, attack(bet=10))
    by_fold, fold_events = apply(s, Fold(1))
    by_timeout, timeout_events = apply(s, Timeout(1))
    assert by_fold == by_timeout
    assert fold_events == timeout_events


def test_r7_timeout_in_raise_response_equals_fold(s0: GameState) -> None:
    s, _ = play(s0, attack(bet=10), Raise(1))
    assert apply(s, Timeout(0)) == apply(s, Fold(0))


def test_r7_timeout_in_attack_phase_costs_half_min_bet(s0: GameState) -> None:
    s, events = apply(s0, Timeout(0))
    assert ces(s) == (98, 102)  # min_bet 5 // 2
    assert ids(s.players[0].hand) == ["strong", "spare"]  # no cards moved
    assert events == [Folded(player=0, ce_lost=2), RoundStarted(round=2, attacker=1)]


def test_r7_timeout_from_wrong_player_rejected(s0: GameState) -> None:
    assert_illegal(s0, Timeout(1), "not_your_turn")


# ---------- R8: end of round ----------
def test_r8_roles_swap_and_round_advances(s0: GameState) -> None:
    s, _ = play(s0, attack(), Call(1))
    assert (s.attacker, s.round, s.phase, s.pending) == (1, 2, Phase.AWAIT_ATTACK, None)


def test_r8_new_attacker_refills_old_attacker_does_not() -> None:
    p0_deck = tuple(card(f"p0d{i}") for i in range(4))
    p1_deck = tuple(card(f"p1d{i}", a=0) for i in range(5))
    s = make_state(p0_hand=(STRONG, SPARE), p0_deck=p0_deck, p1_deck=p1_deck)
    s, _ = play(s, attack(), Call(1))
    assert len(s.players[1].hand) == 3  # new attacker refilled
    assert ids(s.players[0].hand) == ["spare"]  # old attacker keeps what's left


def test_r8_refill_limited_by_deck() -> None:
    s = make_state(
        p0_hand=(STRONG,), p0_deck=(card("x"),), p1_deck=(WEAK, card("only"))
    )
    s, _ = play(s, attack(), Call(1))
    assert ids(s.players[1].hand) == ["only"]
    assert s.players[1].deck == ()


# ---------- R9: game over ----------
def test_r9_no_cards() -> None:
    s = make_state(p0_hand=(STRONG,), p0_deck=(card("x"),), p1_deck=(WEAK,))
    s, events = play(s, attack(), Call(1))
    assert (s.phase, s.winner) == (Phase.GAME_OVER, 0)
    assert events[-1] == GameOver(winner=0, reason=GameOverReason.NO_CARDS)
    assert not any(isinstance(e, RoundStarted) for e in events)


@pytest.mark.parametrize("loser_ce", [10, 12])  # ends at 0, and at 2 (< min_bet 5)
def test_r9_no_ce(loser_ce: int) -> None:
    s = make_state(
        p0_hand=(STRONG,),
        p0_deck=(card("x"),),
        p1_deck=(WEAK, card("y")),
        ce=(100, loser_ce),
    )
    s, events = play(s, attack(bet=10), Call(1))
    assert events[-1] == GameOver(winner=0, reason=GameOverReason.NO_CE)


def test_r9_no_cards_checked_before_no_ce() -> None:
    s = make_state(
        p0_hand=(STRONG,), p0_deck=(card("x"),), p1_deck=(WEAK,), ce=(100, 10)
    )
    _, events = play(s, attack(bet=10), Call(1))
    assert events[-1] == GameOver(winner=0, reason=GameOverReason.NO_CARDS)


def test_r9_max_rounds_more_ce_wins() -> None:
    s = make_state(
        p0_hand=(STRONG,), p0_deck=(card("x"),), p1_deck=(WEAK, card("y")), round=15
    )
    s, events = play(s, attack(bet=10), Call(1))
    assert events[-1] == GameOver(winner=0, reason=GameOverReason.MAX_ROUNDS)


def test_r9_max_rounds_equal_ce_is_draw() -> None:
    s = make_state(
        p0_hand=(card("t0", a=50),),
        p0_deck=(card("x"),),
        p1_deck=(card("t1", a=50), card("y")),
        round=15,
    )
    s, events = play(s, attack(card_id="t0"), Call(1))
    assert (s.phase, s.winner) == (Phase.GAME_OVER, None)
    assert events[-1] == GameOver(winner=None, reason=GameOverReason.MAX_ROUNDS)


def test_r9_no_actions_after_game_over() -> None:
    s = make_state(p0_hand=(STRONG,), p0_deck=(card("x"),), p1_deck=(WEAK,))
    s, _ = play(s, attack(), Call(1))
    for action in (Attack(1, "x", "a", 5), Call(0), Timeout(1)):
        assert_illegal(s, action, "game_over")


# ---------- R10, R11 ----------
def test_r10_illegal_action_leaves_state_unchanged(s0: GameState) -> None:
    before = s0
    with pytest.raises(IllegalAction):
        apply(s0, attack(bet=999))
    assert s0 == before and s0.version == 0


def test_r11_version_increments_per_action(s0: GameState) -> None:
    s1, _ = apply(s0, attack())
    s2, _ = apply(s1, Raise(1))
    s3, _ = apply(s2, Call(0))
    assert (s1.version, s2.version, s3.version) == (1, 2, 3)


# ---------- whole games ----------
def _greedy_policy(s: GameState) -> Action:
    """Deterministic bot: attack with the best (card, trait) at min bet; defender always calls."""
    if s.phase is Phase.AWAIT_ATTACK:
        hand = s.players[s.attacker].hand
        c, trait = max(
            ((c, t) for c in hand for t in c.traits), key=lambda ct: ct[0].traits[ct[1]]
        )
        return Attack(s.attacker, c.id, trait, s.config.min_bet)
    if s.phase is Phase.AWAIT_DEFENSE:
        return Call(s.defender)
    return Call(s.attacker)


def _run(seed: int) -> tuple[GameState, list[Event]]:
    s = new_game(make_cards(20), seed=seed)
    events: list[Event] = []
    while s.phase is not Phase.GAME_OVER:
        s, ev = apply(s, _greedy_policy(s))
        events.extend(ev)
    return s, events


def test_full_game_is_deterministic() -> None:
    s1, e1 = _run(seed=123)
    s2, e2 = _run(seed=123)
    assert s1 == s2 and e1 == e2
    assert isinstance(e1[-1], GameOver)


def _random_action(s: GameState, rng: random.Random) -> Action:
    p: PlayerId = rng.choice((0, 1))
    simple: tuple[Action, ...] = (Call(p), Raise(p), Fold(p), Timeout(p))
    if rng.random() < 0.2:
        return rng.choice(simple)
    hand = s.players[p].hand
    cid = rng.choice(hand).id if hand and rng.random() < 0.9 else "missing"
    return Attack(p, cid, rng.choice(("a", "b", "c", "zzz")), rng.randint(0, 40))


@pytest.mark.parametrize("seed", range(200))
def test_invariants_hold_under_random_play(seed: int) -> None:
    """Random legal and illegal actions: CE and card totals never change, and the game ends."""
    rng = random.Random(seed)
    s = new_game(make_cards(20), seed=seed)
    total_ce = sum(p.ce for p in s.players)
    for _ in range(5000):
        if s.phase is Phase.GAME_OVER:
            break
        try:
            nxt, _ = apply(s, _random_action(s, rng))
        except IllegalAction:
            continue
        assert nxt.version == s.version + 1
        assert sum(p.ce for p in nxt.players) == total_ce
        assert all(p.ce >= 0 for p in nxt.players)
        in_play = 1 if nxt.pending else 0
        assert sum(len(p.deck) + len(p.hand) for p in nxt.players) + in_play == 20
        s = nxt
    assert s.phase is Phase.GAME_OVER
