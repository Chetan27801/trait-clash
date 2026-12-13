import json

import pytest
from pydantic import ValidationError

from app.engine.setup import new_game
from app.engine.types import Attack, Call, Fold, Raise, Revealed, RoundStarted
from app.engine.view import view_for
from app.ws.protocol import (
    AttackMsg,
    CallMsg,
    FoldMsg,
    RaiseMsg,
    error_msg,
    event_to_dict,
    parse_client_msg,
    state_msg,
    to_action,
)
from tests.engine.conftest import make_cards


# ---------- parsing ----------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('{"type": "attack", "card_id": "c01", "trait": "a", "bet": 10}', AttackMsg),
        ('{"type": "call"}', CallMsg),
        ('{"type": "raise"}', RaiseMsg),
        ('{"type": "fold"}', FoldMsg),
    ],
)
def test_valid_messages_parse(raw: str, expected: type) -> None:
    assert isinstance(parse_client_msg(raw), expected)


@pytest.mark.parametrize(
    "raw",
    [
        '{"type": "timeout"}',  # server-only action
        '{"type": "cheat"}',
        '{"card_id": "c01"}',  # no type
        '{"type": "attack", "card_id": "c01", "trait": "a"}',  # missing bet
        '{"type": "attack", "card_id": "c01", "trait": "a", "bet": "10"}',  # string bet
        '{"type": "attack", "card_id": "c01", "trait": "a", "bet": true}',  # bool bet
        "not json",
    ],
    ids=[
        "timeout",
        "unknown-type",
        "no-type",
        "missing-bet",
        "string-bet",
        "bool-bet",
        "bad-json",
    ],
)
def test_invalid_messages_rejected(raw: str) -> None:
    with pytest.raises(ValidationError):
        parse_client_msg(raw)


@pytest.mark.parametrize(
    "raw",
    [
        '{"type": "call", "player": 1}',
        '{"type": "attack", "card_id": "c01", "trait": "a", "bet": 10, "player": 1}',
    ],
)
def test_client_cannot_claim_a_player(raw: str) -> None:
    """Extra fields are forbidden, so a client can't try to act as the other seat."""
    with pytest.raises(ValidationError):
        parse_client_msg(raw)


# ---------- to_action ----------
def test_to_action_takes_player_from_server() -> None:
    attack = parse_client_msg(
        '{"type": "attack", "card_id": "c01", "trait": "a", "bet": 10}'
    )
    assert to_action(attack, 1) == Attack(player=1, card_id="c01", trait="a", bet=10)
    assert to_action(CallMsg(type="call"), 0) == Call(0)
    assert to_action(RaiseMsg(type="raise"), 1) == Raise(1)
    assert to_action(FoldMsg(type="fold"), 0) == Fold(0)


# ---------- server -> client ----------
def test_event_to_dict_uses_snake_case_type() -> None:
    assert event_to_dict(RoundStarted(round=2, attacker=1)) == {
        "type": "round_started",
        "round": 2,
        "attacker": 1,
    }
    assert event_to_dict(Revealed("x", "y", 9, 3, winner=0))["type"] == "revealed"


def test_state_msg_is_json_serializable() -> None:
    s = new_game(make_cards(20), seed=0)
    msg = state_msg(view_for(s, 0), [RoundStarted(round=1, attacker=0)])
    decoded = json.loads(json.dumps(msg))
    assert decoded["type"] == "state"
    assert decoded["view"]["phase"] == "await_attack"  # StrEnum serializes as its value
    assert decoded["view"]["you"] == 0
    assert decoded["events"] == [{"type": "round_started", "round": 1, "attacker": 0}]


def test_error_msg_shape() -> None:
    assert error_msg("bad_bet", "nope") == {
        "type": "error",
        "code": "bad_bet",
        "message": "nope",
    }
