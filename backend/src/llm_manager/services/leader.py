"""Only one router process may run Wakeful.

Agent connections and every model's wake/sleep state live in the memory of the process that
holds them, so a second process would see an empty picture and break the first one's work.
The process that gets the PostgreSQL advisory lock below is the one that runs it. The lock
belongs to a database connection: it is released the moment that process dies, so there is
no stale lock to clean up, and a process that did not get it keeps asking and takes over.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg

log = logging.getLogger(__name__)

LOCK_KEY = 0x574B_4655_4C00_0001  # "WKFUL" and a counter; advisory locks are per database
CHECK_TIMEOUT_S = 5.0
CONNECT_TIMEOUT_S = 10.0
NOT_HERE = (
    "Wakeful runs in another router process. Run the router as one process "
    "(this one stays off until the other stops)."
)

Connect = Callable[[str], Awaitable[Any]]


async def _asyncpg_connect(dsn: str) -> Any:
    return await asyncpg.connect(dsn, timeout=CONNECT_TIMEOUT_S)


class Leadership:
    """Holds (or waits for) the one-process lock.

    Without PostgreSQL (tests) every process counts as the leader.
    """

    def __init__(self, connect: Connect = _asyncpg_connect) -> None:
        self._connect = connect
        self._dsn: str | None = None
        self._conn: Any = None
        self.enabled = False
        self.held = False

    def configure(self, dsn: str | None) -> None:
        """Switch the lock on for a PostgreSQL address; anything else leaves it off."""
        self._dsn = dsn
        self.enabled = bool(dsn) and str(dsn).startswith(("postgres://", "postgresql://"))
        self.held = False

    @property
    def active(self) -> bool:
        """True when this process may run Wakeful."""
        return self.held or not self.enabled

    async def try_acquire(self) -> bool:
        """Ask for the lock once. True if this process has it now (or needs none)."""
        if not self.enabled:
            return True
        if self.held and await self.still_held():
            return True
        await self.release()
        try:
            conn = await self._connect(self._dsn or "")
        except Exception as error:  # noqa: BLE001 - the database is down: not the leader
            log.warning("Wakeful could not reach the database to take its lock: %s", error)
            return False
        try:
            got = bool(await conn.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_KEY))
        except Exception as error:  # noqa: BLE001
            log.warning("Wakeful could not ask for its lock: %s", error)
            got = False
        if not got:
            await self._close(conn)
            return False
        self._conn, self.held = conn, True
        return True

    async def still_held(self) -> bool:
        """The lock dies with its connection, so a working connection means we still hold it."""
        if not self.enabled:
            return True
        if self._conn is None:
            return False
        try:
            await asyncio.wait_for(self._conn.fetchval("SELECT 1"), CHECK_TIMEOUT_S)
        except Exception:  # noqa: BLE001 - any failure means the connection (and lock) is gone
            self.held = False
            return False
        return True

    async def release(self) -> None:
        """Give the lock back (closing the connection does it)."""
        conn, self._conn, self.held = self._conn, None, False
        if conn is not None:
            await self._close(conn)

    @staticmethod
    async def _close(conn: Any) -> None:
        try:
            await asyncio.wait_for(conn.close(), CHECK_TIMEOUT_S)
        except Exception:
            log.debug("closing the lock connection failed", exc_info=True)


leadership = Leadership()
