"""Rooms: the Rooms interface and its in-memory implementation.

A Rooms implementation never touches sockets. join(), act() and timeout() return an
Outbox, a list of (player, message) pairs, and the caller does the sending. That
keeps it testable without a network and lets RoomManager (in memory, one node) and
RedisRoomManager (app/store, many nodes) be swapped behind the same interface.
"""

import asyncio
import secrets
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Protocol

from app.engine.errors import IllegalAction
from app.engine.rules import actor, apply
from app.engine.setup import DEFAULT_CONFIG, new_game
from app.engine.types import (
    Card,
    Event,
    GameConfig,
    GameState,
    Phase,
    PlayerId,
    Timeout,
)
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
DEFAULT_TURN_SECONDS = 20.0


class RoomFull(Exception):
    pass


class NotInRoom(Exception):
    pass


@dataclass(frozen=True)
class RoomStatus:
    """What timers need to know about a started game."""

    version: int
    deadline: float | None
    running: bool  # False once the game is over


class Rooms(Protocol):
    """Implemented by RoomManager (in memory) and RedisRoomManager (shared via Redis)."""

    turn_seconds: float
    clock: Callable[[], float]

    async def join(self, room_id: str, user_id: str) -> tuple[PlayerId, Outbox]: ...
    async def act(self, room_id: str, user_id: str, msg: ClientMsg) -> Outbox: ...
    async def timeout(self, room_id: str, expected_version: int) -> Outbox: ...
    async def status(self, room_id: str) -> RoomStatus | None:
        """None if the room doesn't exist or its game hasn't started."""
        ...

    async def release(self, room_id: str) -> None:
        """Forget a room nobody on this node needs any more."""
        ...


@dataclass
class Room:
    id: str
    seed: int  # kept for debugging and replays: same seed + same actions = same game
    players: dict[str, PlayerId] = field(default_factory=dict)  # user id -> seat
    state: GameState | None = None  # None until both seats are taken
    # Unix time the current decision expires; None if no game is running
    deadline: float | None = None
    # default_factory, not `= asyncio.Lock()`: that would share ONE lock across all rooms.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def running(self) -> bool:
        return self.state is not None and self.state.phase is not Phase.GAME_OVER


def _seed() -> int:
    return secrets.randbits(32)


class RoomManager:
    def __init__(
        self,
        cards: Sequence[Card],
        config: GameConfig = DEFAULT_CONFIG,
        seed_source: Callable[[], int] = _seed,
        turn_seconds: float = DEFAULT_TURN_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._cards = tuple(cards)
        self._config = config
        self._seed_source = seed_source
        self.turn_seconds = turn_seconds
        self.clock = clock
        self._rooms: dict[str, Room] = {}

    def get(self, room_id: str) -> Room | None:
        return self._rooms.get(room_id)

    async def status(self, room_id: str) -> RoomStatus | None:
        room = self._rooms.get(room_id)
        if room is None or room.state is None:
            return None
        return RoomStatus(room.state.version, room.deadline, room.running)

    async def release(self, room_id: str) -> None:
        self._rooms.pop(room_id, None)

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

            if room.state is not None:
                # Rejoin mid-game: resend this player's view. The deadline is NOT
                # reset, so disconnecting can't be used to buy extra time.
                view = view_for(room.state, player)
                return player, [(player, state_msg(view, [], room.deadline))]
            if len(room.players) < 2:
                return player, [(player, waiting_msg())]

            room.state = new_game(self._cards, seed=room.seed, config=self._config)
            return player, self._commit(room, room.state, [])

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
            return self._commit(room, new, events)

    async def timeout(self, room_id: str, expected_version: int) -> Outbox:
        """Apply a server-side Timeout for whoever is to move.

        `expected_version` is the state version the timer was started for. If a move
        landed in the meantime, the version has moved on and this is a no-op: a stale
        timer must never time out a turn that just started. (Same idea as M3's
        compare-and-set on the Redis version.)
        """
        room = self._rooms.get(room_id)
        if room is None:
            return []
        async with room.lock:
            state = room.state
            if state is None or state.version != expected_version or not room.running:
                return []
            mover = actor(state)
            if mover is None:
                return []
            new, events = apply(state, Timeout(player=mover))
            return self._commit(room, new, events)

    def _commit(self, room: Room, state: GameState, events: list[Event]) -> Outbox:
        """Store the new state, start the next decision's clock, and build messages.

        Must be called with room.lock held.
        """
        room.state = state
        room.deadline = (
            self.clock() + self.turn_seconds
            if state.phase is not Phase.GAME_OVER
            else None
        )
        # Every player gets their OWN view; events are public by design.
        return [
            (p, state_msg(view_for(state, p), events, room.deadline)) for p in PLAYERS
        ]
