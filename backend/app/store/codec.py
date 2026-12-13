"""GameState <-> JSON, so game state can live in Redis.

The engine stays unaware of storage: this module only knows the dataclass shapes.
JSON turns tuples into lists and enums into strings, so decoding rebuilds the exact
types (tuples, Phase, nested dataclasses). The round-trip property
`decode(encode(s)) == s` is tested over every state of many random games.
"""

import json
from dataclasses import asdict
from typing import Any

from app.engine.types import (
    Card,
    GameConfig,
    GameState,
    PendingAttack,
    Phase,
    PlayerId,
    PlayerState,
)


def encode_state(state: GameState) -> str:
    # asdict recurses into nested dataclasses; Phase is a StrEnum, so it dumps as its value.
    return json.dumps(asdict(state), separators=(",", ":"))


def decode_state(raw: str | bytes) -> GameState:
    d = json.loads(raw)
    p0, p1 = (_player(p) for p in d["players"])
    return GameState(
        config=GameConfig(**d["config"]),
        players=(p0, p1),
        attacker=_seat(d["attacker"]),
        round=d["round"],
        phase=Phase(d["phase"]),
        pending=_pending(d["pending"]) if d["pending"] is not None else None,
        winner=_seat(d["winner"]) if d["winner"] is not None else None,
        version=d["version"],
    )


def _card(d: dict[str, Any]) -> Card:
    return Card(id=d["id"], name=d["name"], traits=dict(d["traits"]))


def _player(d: dict[str, Any]) -> PlayerState:
    return PlayerState(
        deck=tuple(_card(c) for c in d["deck"]),
        hand=tuple(_card(c) for c in d["hand"]),
        ce=d["ce"],
    )


def _pending(d: dict[str, Any]) -> PendingAttack:
    return PendingAttack(
        card=_card(d["card"]), trait=d["trait"], bet=d["bet"], raised=d["raised"]
    )


def _seat(value: int) -> PlayerId:
    if value not in (0, 1):
        raise ValueError(f"invalid seat {value!r}")
    return 0 if value == 0 else 1
