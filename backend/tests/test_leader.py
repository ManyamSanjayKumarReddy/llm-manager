"""Only one router process runs Wakeful (a PostgreSQL advisory lock)."""

from typing import Any

from llm_manager.services.leader import Leadership, leadership
from tests.conftest import StackFactory

PG = "postgres://u:p@localhost:5432/db"


class FakeConn:
    """A database connection; the shared dict plays the database's lock table."""

    def __init__(self, db: dict[str, Any]) -> None:
        self.db, self.closed, self.broken = db, False, False

    async def fetchval(self, sql: str, *args: object) -> int | bool:
        if self.broken:
            raise ConnectionError("connection lost")
        if sql.startswith("SELECT pg_try_advisory_lock"):
            if self.db["holder"] is None:
                self.db["holder"] = self
                return True
            return False
        return 1

    async def close(self) -> None:
        self.closed = True
        if self.db["holder"] is self:  # a closed connection gives its lock back
            self.db["holder"] = None


def active(lead: Leadership) -> bool:
    """Read the property afresh (a type checker would keep an earlier assertion about it)."""
    return lead.active


def two_processes() -> tuple[Leadership, Leadership, dict[str, Any]]:
    db: dict[str, Any] = {"holder": None}

    async def connect(dsn: str) -> FakeConn:
        return FakeConn(db)

    first, second = Leadership(connect), Leadership(connect)
    first.configure(PG)
    second.configure(PG)
    return first, second, db


async def test_without_postgres_every_process_is_the_leader() -> None:
    one = Leadership()
    one.configure("sqlite://:memory:")
    assert one.active
    assert await one.try_acquire()


async def test_the_second_process_is_refused_until_the_first_lets_go() -> None:
    a, b, _ = two_processes()
    assert await a.try_acquire()
    assert active(a)
    assert not await b.try_acquire()
    assert not active(b)
    await a.release()  # the first process stops or dies: its connection (and lock) goes
    assert not active(a)
    assert await b.try_acquire()
    assert active(b)


async def test_a_dead_connection_means_the_lock_is_lost() -> None:
    a, b, db = two_processes()
    assert await a.try_acquire()
    db["holder"].broken = True
    assert not await a.still_held()
    assert not active(a)
    db["holder"] = None  # the database dropped the lock with the connection
    assert await b.try_acquire()


async def test_an_unreachable_database_is_not_leadership() -> None:
    async def down(dsn: str) -> FakeConn:
        raise OSError("no route")

    lead = Leadership(down)
    lead.configure(PG)
    assert not await lead.try_acquire()
    assert not active(lead)


async def test_a_follower_answers_503_everywhere(make_stack: StackFactory) -> None:
    stack = await make_stack()
    await stack.create_user()
    client = await stack.login()
    token = await stack.api_key()
    leadership.configure(PG)  # enabled, but this process never got the lock
    try:
        api = await client.get("/api/status")
        v1 = await stack.anonymous().get("/v1/models", headers={"Authorization": f"Bearer {token}"})
        health = await stack.anonymous().get("/healthz")
    finally:
        leadership.configure(None)
    assert api.status_code == 503
    assert "another router process" in api.json()["detail"]
    assert v1.status_code == 503
    assert v1.json()["error"]["code"] == "model_unavailable"
    assert health.status_code == 200  # the health check must keep working
