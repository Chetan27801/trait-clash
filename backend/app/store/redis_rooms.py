"""RedisRoomManager: the Rooms interface with all state in Redis, shared by every node.

Every write is optimistic: read the state, run the pure engine in Python, then
compare-and-set on `version` (a Lua script). If another node wrote first, re-read
and retry. No distributed locks: a 1v1 turn-based game almost never has two
writers at once, and re-running a pure function is cheap. Locks would bring TTLs,
fencing tokens and failure modes that are hard to test.
"""

import secrets
import time
from collections.abc import Callable, Sequence

from redis.asyncio import Redis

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
from app.store.codec import decode_state, encode_state
from app.store.scripts import CLAIM_SEAT, COMPARE_AND_SET, CREATE_GAME
from app.ws.protocol import ClientMsg, error_msg, state_msg, to_action, waiting_msg
from app.ws.rooms import (
    DEFAULT_TURN_SECONDS,
    PLAYERS,
    NotInRoom,
    Outbox,
    RoomFull,
    RoomStatus,
)

ACTIVE_TTL = 2 * 60 * 60  # a room nobody touches for 2 h disappears
FINISHED_TTL = (
    10 * 60
)  # finished games linger briefly for rejoins and the result screen
MAX_RETRIES = 5


def game_key(room_id: str) -> str:
    return f"tc:game:{room_id}"


def seats_key(room_id: str) -> str:
    return f"tc:game:{room_id}:seats"


def _seed() -> int:
    return secrets.randbits(32)


def _seat(raw: int | str | bytes) -> PlayerId:
    return 0 if int(raw) == 0 else 1


def _deadline(raw: str | bytes | None) -> float | None:
    return float(raw) if raw else None


class RedisRoomManager:
    def __init__(
        self,
        redis: Redis,
        cards: Sequence[Card],
        config: GameConfig = DEFAULT_CONFIG,
        seed_source: Callable[[], int] = _seed,
        turn_seconds: float = DEFAULT_TURN_SECONDS,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._redis = redis
        self._cards = tuple(cards)
        self._config = config
        self._seed_source = seed_source
        self.turn_seconds = turn_seconds
        self.clock = clock
        self._claim_seat = redis.register_script(CLAIM_SEAT)
        self._create_game = redis.register_script(CREATE_GAME)
        self._compare_and_set = redis.register_script(COMPARE_AND_SET)

    # ---------- Rooms interface ----------
    async def join(self, room_id: str, user_id: str) -> tuple[PlayerId, Outbox]:
        seat = int(
            await self._claim_seat(
                keys=[seats_key(room_id)], args=[user_id, ACTIVE_TTL]
            )
        )
        if seat < 0:
            raise RoomFull(room_id)
        player = _seat(seat)

        existing = await self._read(room_id)
        if existing is not None:  # rejoin mid-game: the deadline is NOT reset
            state, deadline = existing
            return player, [(player, state_msg(view_for(state, player), [], deadline))]
        if await self._redis.hlen(seats_key(room_id)) < 2:
            return player, [(player, waiting_msg())]

        # Both seats taken and no game yet: try to start it. If both joiners race
        # here (on two nodes), CREATE_GAME lets exactly one of them win.
        seed = self._seed_source()
        state = new_game(self._cards, seed=seed, config=self._config)
        deadline = self.clock() + self.turn_seconds
        created = await self._create_game(
            keys=[game_key(room_id)],
            args=[
                encode_state(state),
                state.version,
                state.phase.value,
                deadline,
                seed,
                ACTIVE_TTL,
            ],
        )
        if created:
            return player, self._messages(state, [], deadline)
        # The other joiner started it a moment ago: they broadcast the start to both
        # seats; we just send ours the current state (same version, so harmless).
        current = await self._read(room_id)
        if current is None:  # the game vanished in between (TTL); treat as not started
            return player, [(player, waiting_msg())]
        state, deadline = current
        return player, [(player, state_msg(view_for(state, player), [], deadline))]

    async def act(self, room_id: str, user_id: str, msg: ClientMsg) -> Outbox:
        raw_seat = await self._redis.hget(seats_key(room_id), user_id)
        if raw_seat is None:
            raise NotInRoom(room_id)
        player = _seat(raw_seat)

        for _ in range(MAX_RETRIES):
            current = await self._read(room_id)
            if current is None:
                return [(player, error_msg("not_started", "waiting for an opponent"))]
            state, _ = current
            try:
                new, events = apply(state, to_action(msg, player))
            except IllegalAction as e:
                return [(player, error_msg(e.code, str(e)))]
            outbox = await self._commit(room_id, state.version, new, events)
            if outbox is not None:
                return outbox
            # Another node wrote first: loop to re-read and re-apply on the new state.
        return [(player, error_msg("busy", "the game changed too fast, please retry"))]

    async def timeout(self, room_id: str, expected_version: int) -> Outbox:
        current = await self._read(room_id)
        if current is None:
            return []
        state, _ = current
        if state.version != expected_version or state.phase is Phase.GAME_OVER:
            return []  # a move landed first: this timer is stale
        mover = actor(state)
        if mover is None:
            return []
        new, events = apply(state, Timeout(player=mover))
        # If the CAS fails, someone moved at the last moment: their move wins.
        return await self._commit(room_id, expected_version, new, events) or []

    async def status(self, room_id: str) -> RoomStatus | None:
        version, phase, deadline = await self._redis.hmget(
            game_key(room_id), ["version", "phase", "deadline"]
        )
        if version is None:
            return None
        return RoomStatus(
            int(version), _deadline(deadline), phase != Phase.GAME_OVER.value
        )

    async def release(self, room_id: str) -> None:
        # Nothing to do: other nodes may still hold sockets for this room, so no node
        # deletes it. TTLs clean up (FINISHED_TTL after game over, ACTIVE_TTL if idle).
        return None

    # ---------- internals ----------
    async def _read(self, room_id: str) -> tuple[GameState, float | None] | None:
        raw, deadline = await self._redis.hmget(
            game_key(room_id), ["state", "deadline"]
        )
        if raw is None:
            return None
        return decode_state(raw), _deadline(deadline)

    async def _commit(
        self, room_id: str, expected_version: int, new: GameState, events: list[Event]
    ) -> Outbox | None:
        over = new.phase is Phase.GAME_OVER
        deadline = None if over else self.clock() + self.turn_seconds
        ok = await self._compare_and_set(
            keys=[game_key(room_id), seats_key(room_id)],
            args=[
                expected_version,
                encode_state(new),
                new.version,
                new.phase.value,
                "" if deadline is None else deadline,
                FINISHED_TTL if over else ACTIVE_TTL,
            ],
        )
        return self._messages(new, events, deadline) if ok else None

    @staticmethod
    def _messages(
        state: GameState, events: list[Event], deadline: float | None
    ) -> Outbox:
        """Every player gets their OWN view; events are public by design."""
        return [(p, state_msg(view_for(state, p), events, deadline)) for p in PLAYERS]
