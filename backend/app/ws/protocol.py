"""WebSocket message protocol.

Client -> server messages are untrusted input, so they are strict Pydantic models:
unknown fields are rejected and `type` picks the model (discriminated union).
The client never says which player it is; the server attaches that in to_action().

Server -> client messages are plain JSON-ready dicts built from engine objects:
    {"type": "waiting"}
    {"type": "state", "view": {...}, "events": [{"type": "revealed", ...}, ...]}
    {"type": "error", "code": "bad_bet", "message": "..."}
"""

import re
from dataclasses import asdict
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, TypeAdapter

from app.engine.types import Action, Attack, Call, Event, Fold, PlayerId, Raise
from app.engine.view import PlayerView

ServerMsg = dict[str, Any]


# ---------- client -> server ----------
class _ClientModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class AttackMsg(_ClientModel):
    type: Literal["attack"]
    card_id: str
    trait: str
    bet: StrictInt  # rejects "10" and true


class CallMsg(_ClientModel):
    type: Literal["call"]


class RaiseMsg(_ClientModel):
    type: Literal["raise"]


class FoldMsg(_ClientModel):
    type: Literal["fold"]


ClientMsg = Annotated[
    AttackMsg | CallMsg | RaiseMsg | FoldMsg, Field(discriminator="type")
]
_client_msg = TypeAdapter[ClientMsg](ClientMsg)


def parse_client_msg(raw: str | bytes) -> ClientMsg:
    """Parse one incoming frame. Raises pydantic.ValidationError on bad input."""
    return _client_msg.validate_json(raw)


def to_action(msg: ClientMsg, player: PlayerId) -> Action:
    """`player` comes from the server's record of who owns this socket, never the client."""
    match msg:
        case AttackMsg():
            return Attack(
                player=player, card_id=msg.card_id, trait=msg.trait, bet=msg.bet
            )
        case CallMsg():
            return Call(player=player)
        case RaiseMsg():
            return Raise(player=player)
        case FoldMsg():
            return Fold(player=player)


# ---------- server -> client ----------
def _snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def event_to_dict(event: Event) -> ServerMsg:
    """RoundStarted(round=2, attacker=1) -> {"type": "round_started", "round": 2, "attacker": 1}"""
    return {"type": _snake(type(event).__name__), **asdict(event)}


def state_msg(
    view: PlayerView, events: list[Event], deadline: float | None = None
) -> ServerMsg:
    """`deadline` is a Unix timestamp (seconds) for the current decision, or None.

    It lives beside the view, not inside it: the engine is pure and has no clock.
    """
    return {
        "type": "state",
        "view": asdict(view),
        "events": [event_to_dict(e) for e in events],
        "deadline": deadline,
    }


def error_msg(code: str, message: str) -> ServerMsg:
    return {"type": "error", "code": code, "message": message}


def waiting_msg() -> ServerMsg:
    return {"type": "waiting"}
