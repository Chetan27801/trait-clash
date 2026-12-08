"""Trait Clash rules (1v1). This docstring is the spec; tests reference rule numbers.

R1  Setup: each player gets `deck_size` shuffled cards and `starting_ce` CE.
    The attacker draws `hand_size` cards into hand. Player 0 attacks in round 1.
R2  Attack (phase AWAIT_ATTACK, attacker only): choose a card from hand, a trait,
    and a bet with min_bet <= bet <= min(max_bet, attacker.ce, defender.ce).
    The card leaves the hand. -> AWAIT_DEFENSE.
R3  Defense (AWAIT_DEFENSE, defender only): Call -> resolve. Fold -> fold rule.
    Raise -> AWAIT_RAISE_RESPONSE; allowed only once per round and only if
    both players can cover 2 * bet.
R4  Raise response (attacker only): Call -> resolve at stake 2*bet. Fold -> fold rule.
R5  Fold: the folder pays stake // 2 to the other player. The attacker's card and
    the defender's card both go to the bottom of their owners' decks. Nothing is captured.
R6  Resolve: the defender's card is the top of their deck (or the first card in
    their hand if the deck is empty). Higher trait value wins: the loser pays
    `stake` CE to the winner; the winner puts both cards on the bottom of their deck.
    Tie: no CE moves; each card returns to the bottom of its owner's deck.
R7  Timeout: during AWAIT_DEFENSE / AWAIT_RAISE_RESPONSE it counts as Fold by the
    player who timed out. During AWAIT_ATTACK the attacker pays min_bet // 2 to the
    defender, no cards move, and the round ends.
R8  End of round: roles swap; round += 1; the NEW attacker refills their hand to
    hand_size from their deck (as far as possible). -> AWAIT_ATTACK.
R9  Game over, checked after every round, in this order:
    a player has no cards (deck + hand empty)  -> other wins, NO_CARDS
    a player has CE < min_bet (cannot bet)      -> other wins, NO_CE
    round > max_rounds                          -> more CE wins, MAX_ROUNDS
    If both players fail the same check, or CE is equal at MAX_ROUNDS: draw.
R10 Any action that breaks R2-R7 raises IllegalAction; state is unchanged.
R11 Every successful apply() returns version + 1.

Invariants (true after every apply): total CE and total card count never change.
"""

from dataclasses import replace
from typing import assert_never

from app.engine.errors import IllegalAction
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
    GameOver,
    GameOverReason,
    GameState,
    PendingAttack,
    Phase,
    PlayerId,
    PlayerState,
    Raise,
    Raised,
    Revealed,
    RoundStarted,
    Timeout,
    other,
)

PLAYERS: tuple[PlayerId, PlayerId] = (0, 1)
Result = tuple[GameState, list[Event]]


# ---------- public entry point ----------
def apply(state: GameState, action: Action) -> Result:
    """Validate and apply one action. Raises IllegalAction. Never mutates `state`."""
    if state.phase is Phase.GAME_OVER:
        raise IllegalAction("game_over", "the game has ended")

    match action:
        case Attack():
            new, events = _attack(state, action)
        case Call():
            new, events = _call(state, action)
        case Raise():
            new, events = _raise(state, action)
        case Fold():
            new, events = _fold(state, action.player)
        case Timeout():
            new, events = _timeout(state, action.player)
        case _:
            assert_never(action)  # mypy errors here if a new Action type is unhandled

    return replace(new, version=state.version + 1), events  # R11


# ---------- one handler per action: validate first, then build ----------
def _attack(state: GameState, a: Attack) -> Result:  # R2
    _require(state, a.player, Phase.AWAIT_ATTACK)
    cfg = state.config
    me = state.players[a.player]

    card = next((c for c in me.hand if c.id == a.card_id), None)
    if card is None:
        raise IllegalAction(
            "card_not_in_hand", f"card '{a.card_id}' is not in your hand"
        )
    if a.trait not in card.traits:
        raise IllegalAction("unknown_trait", f"unknown trait '{a.trait}'")
    cap = bet_cap(state)
    if not cfg.min_bet <= a.bet <= cap:
        raise IllegalAction("bad_bet", f"bet must be between {cfg.min_bet} and {cap}")

    hand = tuple(c for c in me.hand if c.id != a.card_id)
    new = _with_player(state, a.player, replace(me, hand=hand))
    new = replace(
        new,
        phase=Phase.AWAIT_DEFENSE,
        pending=PendingAttack(card=card, trait=a.trait, bet=a.bet),
    )
    return new, [AttackDeclared(trait=a.trait, bet=a.bet)]


def _call(state: GameState, c: Call) -> Result:  # R3, R4
    _require(state, c.player, Phase.AWAIT_DEFENSE, Phase.AWAIT_RAISE_RESPONSE)
    return _resolve(state)


def _raise(state: GameState, r: Raise) -> Result:  # R3
    # Only legal in AWAIT_DEFENSE, so "once per round" holds by construction.
    _require(state, r.player, Phase.AWAIT_DEFENSE)
    pending = _pending(state)
    stake = pending.bet * 2
    if not can_raise(state):
        raise IllegalAction(
            "cannot_cover_raise", f"both players need {stake} CE to raise"
        )
    new = replace(
        state, phase=Phase.AWAIT_RAISE_RESPONSE, pending=replace(pending, raised=True)
    )
    return new, [Raised(stake=stake)]


def _fold(state: GameState, player: PlayerId) -> Result:  # R5
    _require(state, player, Phase.AWAIT_DEFENSE, Phase.AWAIT_RAISE_RESPONSE)
    pending = _pending(state)
    lost = _stake(pending) // 2

    new = _transfer(state, player, other(player), lost)
    def_card, new = _take_defender_card(new)
    new = _put_bottom(new, new.attacker, pending.card)
    new = _put_bottom(new, new.defender, def_card)
    return _end_round(new, [Folded(player=player, ce_lost=lost)])


def _timeout(state: GameState, player: PlayerId) -> Result:  # R7
    if state.phase is not Phase.AWAIT_ATTACK:
        return _fold(state, player)
    _require(state, player, Phase.AWAIT_ATTACK)
    lost = state.config.min_bet // 2
    new = _transfer(state, player, other(player), lost)
    return _end_round(new, [Folded(player=player, ce_lost=lost)])


# ---------- round flow ----------
def _resolve(state: GameState) -> Result:  # R6
    pending = _pending(state)
    att, dfn = state.attacker, state.defender
    def_card, new = _take_defender_card(state)
    att_value = pending.card.traits[pending.trait]
    def_value = def_card.traits[pending.trait]

    if att_value == def_value:
        new = _put_bottom(new, att, pending.card)
        new = _put_bottom(new, dfn, def_card)
        revealed = Revealed(
            pending.card.id, def_card.id, att_value, def_value, winner=None
        )
        return _end_round(new, [revealed])

    winner: PlayerId = att if att_value > def_value else dfn
    win_card, lose_card = (
        (pending.card, def_card) if winner == att else (def_card, pending.card)
    )
    new = _transfer(new, other(winner), winner, _stake(pending))
    new = _put_bottom(new, winner, win_card, lose_card)
    events: list[Event] = [
        Revealed(pending.card.id, def_card.id, att_value, def_value, winner=winner),
        CardCaptured(by=winner, card_id=lose_card.id),
    ]
    return _end_round(new, events)


def _end_round(state: GameState, events: list[Event]) -> Result:  # R8, R9
    new = replace(
        state,
        attacker=state.defender,
        round=state.round + 1,
        phase=Phase.AWAIT_ATTACK,
        pending=None,
    )
    new = _refill_hand(new, new.attacker)

    over = _check_game_over(new)
    if over is not None:
        winner, reason = over
        return replace(new, phase=Phase.GAME_OVER, winner=winner), [
            *events,
            GameOver(winner=winner, reason=reason),
        ]
    return new, [*events, RoundStarted(round=new.round, attacker=new.attacker)]


def _check_game_over(
    state: GameState,
) -> tuple[PlayerId | None, GameOverReason] | None:  # R9
    cfg = state.config
    no_cards = [
        p for p in PLAYERS if not state.players[p].deck and not state.players[p].hand
    ]
    if no_cards:
        return _winner_against(no_cards), GameOverReason.NO_CARDS
    no_ce = [p for p in PLAYERS if state.players[p].ce < cfg.min_bet]
    if no_ce:
        return _winner_against(no_ce), GameOverReason.NO_CE
    if state.round > cfg.max_rounds:
        ce0, ce1 = state.players[0].ce, state.players[1].ce
        winner: PlayerId | None = 0 if ce0 > ce1 else 1 if ce1 > ce0 else None
        return winner, GameOverReason.MAX_ROUNDS
    return None


def _winner_against(losers: list[PlayerId]) -> PlayerId | None:
    """One loser -> the other player wins. Both lost -> draw."""
    return other(losers[0]) if len(losers) == 1 else None


# ---------- legality queries: used by apply() and by view.py ----------
def actor(state: GameState) -> PlayerId | None:
    """Whose move it is, or None once the game is over."""
    if state.phase is Phase.GAME_OVER:
        return None
    return state.defender if state.phase is Phase.AWAIT_DEFENSE else state.attacker


def bet_cap(state: GameState) -> int:
    """R2: the largest legal bet right now."""
    return min(state.config.max_bet, *(ps.ce for ps in state.players))


def can_raise(state: GameState) -> bool:
    """R3: raise only in AWAIT_DEFENSE, and only if both players can cover 2 * bet."""
    if state.phase is not Phase.AWAIT_DEFENSE or state.pending is None:
        return False
    return all(ps.ce >= state.pending.bet * 2 for ps in state.players)


def allowed_actions(state: GameState, player: PlayerId) -> tuple[str, ...]:
    """Player-facing actions that would be legal now (Timeout is server-only)."""
    if actor(state) != player:
        return ()
    match state.phase:
        case Phase.AWAIT_ATTACK:
            return ("attack",)
        case Phase.AWAIT_DEFENSE:
            return ("call", "raise", "fold") if can_raise(state) else ("call", "fold")
        case Phase.AWAIT_RAISE_RESPONSE:
            return ("call", "fold")
    return ()


# ---------- small helpers ----------
def _require(state: GameState, player: PlayerId, *phases: Phase) -> None:
    if state.phase not in phases:
        raise IllegalAction("wrong_phase", f"not allowed during {state.phase}")
    if player != actor(state):
        raise IllegalAction("not_your_turn", "it is not your turn")


def _pending(state: GameState) -> PendingAttack:
    # Phases AWAIT_DEFENSE / AWAIT_RAISE_RESPONSE always have a pending attack.
    if state.pending is None:
        raise AssertionError(f"no pending attack in phase {state.phase}")
    return state.pending


def _stake(pending: PendingAttack) -> int:
    return pending.bet * (2 if pending.raised else 1)


def _with_player(state: GameState, p: PlayerId, ps: PlayerState) -> GameState:
    players = (ps, state.players[1]) if p == 0 else (state.players[0], ps)
    return replace(state, players=players)


def _transfer(
    state: GameState, payer: PlayerId, payee: PlayerId, amount: int
) -> GameState:
    # Bet caps (R2, R3) and the NO_CE check (R9) guarantee the payer can afford it.
    new = _with_player(
        state, payer, replace(state.players[payer], ce=state.players[payer].ce - amount)
    )
    return _with_player(
        new, payee, replace(new.players[payee], ce=new.players[payee].ce + amount)
    )


def _put_bottom(state: GameState, p: PlayerId, *cards: Card) -> GameState:
    ps = state.players[p]
    return _with_player(state, p, replace(ps, deck=ps.deck + cards))


def _take_defender_card(state: GameState) -> tuple[Card, GameState]:
    """R6: top of the defender's deck, else first card in hand."""
    p = state.defender
    ps = state.players[p]
    if ps.deck:
        return ps.deck[0], _with_player(state, p, replace(ps, deck=ps.deck[1:]))
    if ps.hand:
        return ps.hand[0], _with_player(state, p, replace(ps, hand=ps.hand[1:]))
    raise AssertionError("defender has no cards; R9 should have ended the game")


def _refill_hand(state: GameState, p: PlayerId) -> GameState:
    ps = state.players[p]
    need = max(0, state.config.hand_size - len(ps.hand))
    drawn = ps.deck[:need]
    return _with_player(
        state, p, replace(ps, hand=ps.hand + drawn, deck=ps.deck[need:])
    )
