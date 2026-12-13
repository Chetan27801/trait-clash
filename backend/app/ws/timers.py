"""Turn timers and room cleanup for one server (M2).

One asyncio task per running room sleeps until the room's deadline, then asks
RoomManager.timeout() to apply a Timeout for whoever is to move.

Correctness does NOT depend on cancelling tasks in time. Each task remembers the
state version it was started for, and RoomManager.timeout() ignores it if the
version has moved on. Cancelling is only an optimization. This matters in M3/M4:
across several servers you can't cancel another node's task, but you can still
compare versions.

sync(room_id) is the single "reconcile this room" entry point. Call it after any
change (join, act, timeout, disconnect). It:
  - starts a timer if the room is running and no timer exists for this version
  - keeps the existing timer if the version is unchanged (a rejoin must not reset the clock)
  - stops timers for finished games
  - deletes rooms nobody is connected to that are finished or never started
"""

import asyncio
import logging

from app.ws.hub import ConnectionHub
from app.ws.rooms import RoomManager

log = logging.getLogger(__name__)


class TurnTimers:
    def __init__(self, rooms: RoomManager, hub: ConnectionHub) -> None:
        self._rooms = rooms
        self._hub = hub
        # room_id -> (state version the timer was started for, task)
        self._tasks: dict[str, tuple[int, asyncio.Task[None]]] = {}

    def sync(self, room_id: str) -> None:
        room = self._rooms.get(room_id)
        connected = self._hub.room_connected(room_id)

        if room is None:
            self._cancel(room_id)
            return
        if not room.running:
            self._cancel(room_id)
            if not connected:  # finished, or waiting for an opponent who never came
                self._rooms.remove(room_id)
            return

        assert room.state is not None and room.deadline is not None
        version = room.state.version
        current = self._tasks.get(room_id)
        if current is not None and current[0] == version:
            return  # this decision already has its timer

        self._cancel(room_id)
        delay = max(0.0, room.deadline - self._rooms.clock())
        task = asyncio.create_task(self._fire_after(room_id, version, delay))
        self._tasks[room_id] = (version, task)

    def active(self, room_id: str) -> asyncio.Task[None] | None:
        entry = self._tasks.get(room_id)
        return entry[1] if entry else None

    def cancel_all(self) -> None:
        for room_id in list(self._tasks):
            self._cancel(room_id)

    def _cancel(self, room_id: str) -> None:
        entry = self._tasks.pop(room_id, None)
        # Never cancel the task we're running in: sync() is called from _fire_after.
        if entry is not None and entry[1] is not asyncio.current_task():
            entry[1].cancel()

    async def _fire_after(self, room_id: str, version: int, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            outbox = await self._rooms.timeout(room_id, version)
            if outbox:
                await self._hub.deliver(room_id, outbox)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A crashed timer would silently freeze the game; at least make it loud.
            log.exception("turn timer failed for room %s", room_id)
        finally:
            entry = self._tasks.get(room_id)
            if entry is not None and entry[1] is asyncio.current_task():
                del self._tasks[room_id]
        self.sync(room_id)  # schedule the next decision, or clean up a finished game
