"""Per-player views: everything one player may see, and nothing else.

This is a security boundary. In M2 a PlayerView is the only game data sent to a
browser, so anything included here is visible in dev tools.

Views are built field by field from an allow-list, never by copying GameState and
blanking fields: a field added to GameState later stays hidden until someone
deliberately adds it here.

Visibility:
  - your hand: full cards           - opponent's hand: count only
  - your deck: count only (face down, even to you)
  - opponent's deck: count only     - CE: both visible
  - pending trait / bet / stake: both players
  - pending card: the attacker only (the defender learns it from the Revealed event)
"""

from dataclasses import dataclass

from app.engine.rules import actor, allowed_actions, bet_cap
from app.engine.types import Card, GameState, Phase, PlayerId, other


@dataclass(frozen=True)
class OpponentView:
    ce: int
    hand_count: int
    deck_count: int


@dataclass(frozen=True)
class PendingView:
    trait: str
    bet: int
    raised: bool
    stake: int
    card: Card | None  # set only in the attacker's view


@dataclass(frozen=True)
class PlayerView:
    you: PlayerId
    round: int
    phase: Phase
    attacker: PlayerId
    your_turn: bool
    ce: int
    hand: tuple[Card, ...]
    deck_count: int
    opponent: OpponentView
    pending: PendingView | None
    allowed: tuple[str, ...]  # what the UI may offer; apply() still validates
    bet_range: tuple[int, int] | None  # only when you can attack
    winner: PlayerId | None
    version: int


def view_for(state: GameState, player: PlayerId) -> PlayerView:
    me = state.players[player]
    opp = state.players[other(player)]
    allowed = allowed_actions(state, player)

    return PlayerView(
        you=player,
        round=state.round,
        phase=state.phase,
        attacker=state.attacker,
        your_turn=actor(state) == player,
        ce=me.ce,
        hand=me.hand,
        deck_count=len(me.deck),
        opponent=OpponentView(
            ce=opp.ce, hand_count=len(opp.hand), deck_count=len(opp.deck)
        ),
        pending=_pending_view(state, player),
        allowed=allowed,
        bet_range=(state.config.min_bet, bet_cap(state))
        if "attack" in allowed
        else None,
        winner=state.winner if state.phase is Phase.GAME_OVER else None,
        version=state.version,
    )


def _pending_view(state: GameState, player: PlayerId) -> PendingView | None:
    p = state.pending
    if p is None:
        return None
    return PendingView(
        trait=p.trait,
        bet=p.bet,
        raised=p.raised,
        stake=p.bet * (2 if p.raised else 1),
        card=p.card if player == state.attacker else None,
    )
