"""Turn timers and room cleanup for one node.

One asyncio task per running room sleeps until the room's deadline, then asks
Rooms.timeout() to apply a Timeout for whoever is to move.

Correctness does NOT depend on cancelling tasks in time. Each task remembers the
state version it was started for, and Rooms.timeout() ignores it if the version
has moved on. With several nodes (M3) two nodes may hold a timer for the same
version; the Redis compare-and-set lets only one of them apply. Duplicates are
harmless. What M3 does NOT cover: if the node holding the only timer dies, the
timeout never fires. M4 moves timers into Redis.

sync(room_id) is the single "reconcile this room" entry point. Call it after any
change (join, act, timeout, disconnect). It:
  - starts a timer if the game is running and this node has none for this version
  - keeps the existing timer if the version is unchanged (a rejoin must not reset the clock)
  - stops timers for finished games
  - releases rooms nobody on this node is connected to that are finished or never started
"""

import asyncio
import logging

from app.ws.fanout import Fanout, LocalFanout
from app.ws.hub import ConnectionHub
from app.ws.rooms import Rooms

log = logging.getLogger(__name__)


class TurnTimers:
    def __init__(
        self, rooms: Rooms, hub: ConnectionHub, fanout: Fanout | None = None
    ) -> None:
        self._rooms = rooms
        self._hub = hub
        self._fanout = fanout or LocalFanout(hub)
        # room_id -> (state version the timer was started for, task)
        self._tasks: dict[str, tuple[int, asyncio.Task[None]]] = {}

    async def sync(self, room_id: str) -> None:
        status = await self._rooms.status(room_id)

        if status is None or not status.running:
            self._cancel(room_id)
            if not self._hub.room_connected(room_id):
                await self._rooms.release(room_id)  # finished, or never started
            return

        current = self._tasks.get(room_id)
        if current is not None and current[0] == status.version:
            return  # this decision already has its timer

        self._cancel(room_id)
        deadline = (
            status.deadline if status.deadline is not None else self._rooms.clock()
        )
        delay = max(0.0, deadline - self._rooms.clock())
        task = asyncio.create_task(self._fire_after(room_id, status.version, delay))
        self._tasks[room_id] = (status.version, task)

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
                await self._fanout.deliver(room_id, outbox)
        except asyncio.CancelledError:
            raise
        except Exception:
            # A crashed timer would silently freeze the game; at least make it loud.
            log.exception("turn timer failed for room %s", room_id)
        finally:
            entry = self._tasks.get(room_id)
            if entry is not None and entry[1] is asyncio.current_task():
                del self._tasks[room_id]
        # Schedule the next decision, or clean up a finished game.
        await self.sync(room_id)
