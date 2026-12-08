from dataclasses import replace

import pytest

from app.engine.setup import new_game
from app.engine.types import GameConfig, Phase
from tests.engine.conftest import make_cards


def test_same_seed_same_game() -> None:
    cards = make_cards(20)
    assert new_game(cards, seed=42) == new_game(cards, seed=42)


def test_different_seed_differs() -> None:
    cards = make_cards(20)
    assert new_game(cards, seed=1).players != new_game(cards, seed=2).players


def test_input_order_irrelevant() -> None:
    cards = make_cards(20)
    assert new_game(cards, seed=7) == new_game(list(reversed(cards)), seed=7)


def test_does_not_mutate_input() -> None:
    cards = make_cards(20)
    before = list(cards)
    new_game(cards, seed=3)
    assert cards == before


def test_deal_shape() -> None:
    s = new_game(make_cards(20), seed=0)
    p0, p1 = s.players
    assert (len(p0.hand), len(p0.deck)) == (3, 7)
    assert (len(p1.hand), len(p1.deck)) == (0, 10)
    assert p0.ce == p1.ce == 100
    assert (s.phase, s.round, s.attacker, s.version) == (Phase.AWAIT_ATTACK, 1, 0, 0)


def test_no_card_in_both_decks() -> None:
    s = new_game(make_cards(25), seed=0)  # extra cards in the pool are left out
    ids = [c.id for p in s.players for c in (*p.hand, *p.deck)]
    assert len(ids) == len(set(ids)) == 20


def test_respects_config() -> None:
    cfg = GameConfig(deck_size=2, hand_size=1, starting_ce=50)
    s = new_game(make_cards(4), seed=0, config=cfg)
    p0, p1 = s.players
    assert (len(p0.hand), len(p0.deck), len(p1.deck), p0.ce) == (1, 1, 2, 50)
    assert s.config is cfg


def test_rejects_small_pool() -> None:
    with pytest.raises(ValueError, match="need at least 20 cards, got 19"):
        new_game(make_cards(19), seed=0)


def test_rejects_duplicate_ids() -> None:
    cards = make_cards(20)
    cards[5] = replace(cards[5], id=cards[0].id)
    with pytest.raises(ValueError, match=r"duplicate card ids: \['c00'\]"):
        new_game(cards, seed=0)


def test_rejects_mismatched_traits() -> None:
    cards = make_cards(20)
    cards[3] = replace(cards[3], traits={"a": 1, "b": 2})
    with pytest.raises(ValueError, match=r"mismatched trait keys: \['c03'\]"):
        new_game(cards, seed=0)
