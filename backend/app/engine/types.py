"""Data shapes for the game engine. No logic, no I/O; rules live in rules.py.

Everything is frozen: rules.apply() returns new objects via dataclasses.replace
and never mutates. Collections are tuples for the same reason.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

PlayerId = Literal[0, 1]  # index into GameState.players; the engine is strictly 1v1


def other(p: PlayerId) -> PlayerId:
    """The only place that knows there are exactly two players."""
    return 1 if p == 0 else 0


# ---------- 1. config: rules as data ----------
@dataclass(frozen=True)
class GameConfig:
    deck_size: int = 10
    hand_size: int = 3
    starting_ce: int = 100
    min_bet: int = 5
    max_bet: int = 30
    max_rounds: int = 15


# ---------- 2. state ----------
@dataclass(frozen=True)
class Card:
    id: str
    name: str
    traits: dict[str, int]  # trait_key -> value. Frozen is shallow: never mutate this.


class Phase(StrEnum):
    AWAIT_ATTACK = "await_attack"
    AWAIT_DEFENSE = "await_defense"
    AWAIT_RAISE_RESPONSE = "await_raise_response"  # attacker must call or fold
    GAME_OVER = "game_over"


@dataclass(frozen=True)
class PlayerState:
    deck: tuple[Card, ...]  # index 0 = top
    hand: tuple[Card, ...]
    ce: int


@dataclass(frozen=True)
class PendingAttack:
    card: Card  # hidden from the defender; the view layer strips it
    trait: str
    bet: int
    raised: bool = False


@dataclass(frozen=True)
class GameState:
    config: GameConfig
    players: tuple[PlayerState, PlayerState]
    attacker: PlayerId
    round: int  # 1-based
    phase: Phase
    pending: PendingAttack | None = None
    winner: PlayerId | None = None  # None with phase GAME_OVER = draw
    version: int = 0  # +1 on every apply(); M3 uses it for compare-and-set

    @property
    def defender(self) -> PlayerId:
        return other(self.attacker)


# ---------- 3. actions (client -> engine) ----------
@dataclass(frozen=True)
class Attack:
    player: PlayerId
    card_id: str
    trait: str
    bet: int


@dataclass(frozen=True)
class Call:
    player: PlayerId


@dataclass(frozen=True)
class Raise:
    player: PlayerId


@dataclass(frozen=True)
class Fold:
    player: PlayerId


@dataclass(frozen=True)
class Timeout:
    player: (
        PlayerId  # the player who ran out of time; submitted by the timer, not a client
    )


Action = Attack | Call | Raise | Fold | Timeout


# ---------- 4. events (engine -> clients) ----------
# Rule: an event carries only what BOTH players may see at that moment.


class GameOverReason(StrEnum):
    NO_CARDS = "no_cards"
    NO_CE = "no_ce"
    MAX_ROUNDS = "max_rounds"


@dataclass(frozen=True)
class RoundStarted:
    round: int
    attacker: PlayerId


@dataclass(frozen=True)
class AttackDeclared:
    trait: str
    bet: int  # deliberately no card: the defender must not see it


@dataclass(frozen=True)
class Raised:
    stake: int  # new total each side has at risk


@dataclass(frozen=True)
class Folded:
    player: PlayerId
    ce_lost: int


@dataclass(frozen=True)
class Revealed:
    attacker_card_id: str
    defender_card_id: str
    attacker_value: int
    defender_value: int
    winner: PlayerId | None  # None = tie


@dataclass(frozen=True)
class CardCaptured:
    by: PlayerId
    card_id: str


@dataclass(frozen=True)
class GameOver:
    winner: PlayerId | None  # None = draw
    reason: GameOverReason


Event = (
    RoundStarted | AttackDeclared | Raised | Folded | Revealed | CardCaptured | GameOver
)
