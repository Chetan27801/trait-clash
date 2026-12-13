"""In-memory rooms: the only stateful object in M2.

The manager never touches sockets. join() and act() return an Outbox, a list of
(player, message) pairs, and the WebSocket endpoint does the sending. That keeps
this class testable without a network, and lets M3 swap in a Redis-backed
implementation with the same interface.
"""

import asyncio
import secrets
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from app.engine.errors import IllegalAction
from app.engine.rules import apply
from app.engine.setup import DEFAULT_CONFIG, new_game
from app.engine.types import Card, Event, GameConfig, GameState, PlayerId
from app.engine.view import view_for
from app.ws.protocol import (
    ClientMsg,
    ServerMsg,
    error_msg,
    state_msg,
    to_action,
    waiting_msg,
)

PLAYERS: tuple[PlayerId, PlayerId] = (0, 1)
Outbox = list[tuple[PlayerId, ServerMsg]]


class RoomFull(Exception):
    pass


class NotInRoom(Exception):
    pass


@dataclass
class Room:
    id: str
    seed: int  # kept for debugging and replays: same seed + same actions = same game
    players: dict[str, PlayerId] = field(default_factory=dict)  # user id -> seat
    state: GameState | None = None  # None until both seats are taken
    # default_factory, not `= asyncio.Lock()`: that would share ONE lock across all rooms.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _seed() -> int:
    return secrets.randbits(32)


class RoomManager:
    def __init__(
        self,
        cards: Sequence[Card],
        config: GameConfig = DEFAULT_CONFIG,
        seed_source: Callable[[], int] = _seed,
    ) -> None:
        self._cards = tuple(cards)
        self._config = config
        self._seed_source = seed_source
        self._rooms: dict[str, Room] = {}

    def get(self, room_id: str) -> Room | None:
        return self._rooms.get(room_id)

    async def join(self, room_id: str, user_id: str) -> tuple[PlayerId, Outbox]:
        """Take a seat (or reclaim yours). Raises RoomFull for a third user."""
        room = self._rooms.get(room_id)
        if room is None:
            room = self._rooms[room_id] = Room(id=room_id, seed=self._seed_source())

        async with room.lock:
            if user_id in room.players:
                player = room.players[user_id]  # rejoin keeps the same seat
            elif len(room.players) >= 2:
                raise RoomFull(room_id)
            else:
                player = 0 if not room.players else 1
                room.players[user_id] = player

            if room.state is not None:  # rejoin mid-game: resend this player's view
                return player, [(player, state_msg(view_for(room.state, player), []))]
            if len(room.players) < 2:
                return player, [(player, waiting_msg())]

            room.state = new_game(self._cards, seed=room.seed, config=self._config)
            return player, self._broadcast(room.state, [])

    async def act(self, room_id: str, user_id: str, msg: ClientMsg) -> Outbox:
        """Apply one player's message under the room lock. Raises NotInRoom."""
        room = self._rooms.get(room_id)
        if room is None or user_id not in room.players:
            raise NotInRoom(room_id)

        async with room.lock:
            player = room.players[user_id]
            if room.state is None:
                return [(player, error_msg("not_started", "waiting for an opponent"))]
            try:
                new, events = apply(room.state, to_action(msg, player))
            except IllegalAction as e:
                # Only the sender hears about their own mistake.
                return [(player, error_msg(e.code, str(e)))]
            room.state = new
            return self._broadcast(new, events)

    @staticmethod
    def _broadcast(state: GameState, events: list[Event]) -> Outbox:
        """Every player gets their OWN view; events are public by design."""
        return [(p, state_msg(view_for(state, p), events)) for p in PLAYERS]
