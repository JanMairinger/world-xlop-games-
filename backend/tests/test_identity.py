"""Identity tests target an isolated, disposable PostgreSQL; no remote services."""
import asyncio
from contextlib import asynccontextmanager
import os
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import psycopg
from psycopg import sql
import pytest

from world.identity import IdentityService, AuthLimit, digest_token, nickname_value, password_digest
from world.map_data import DEFAULT_WORLD_PATH, load_world
from world.storage import PostgresStore

ORIGIN = "http://127.0.0.1:4173"
HEADERS = {"Origin": ORIGIN}
PASSWORD = "Zkušební-heslo-2026"


def test_hash_salts_and_validation():
    first = password_digest(PASSWORD, b"a" * 16)
    assert first != password_digest(PASSWORD, b"b" * 16)
    assert first == password_digest(PASSWORD, b"a" * 16)
    assert len(first) == 32
    assert nickname_value(" Jana Test ") == "Jana Test"
    with pytest.raises(HTTPException):
        nickname_value("Neplatná\u202e")


def test_limiter_bound(monkeypatch):
    limit = AuthLimit()
    key = ("login", "local-test")
    clock = [1.0]
    monkeypatch.setattr("world.identity.time.monotonic", lambda: clock[0])
    limit.charge(key, 2, 60)
    limit.charge(key, 2, 60)
    with pytest.raises(HTTPException) as e:
        limit.charge(key, 2, 60)
    assert e.value.status_code == 429
    assert e.value.headers["Retry-After"] == "60"
    clock[0] += 60
    limit.charge(key, 2, 60)


@pytest.fixture
def database():
    base = os.getenv("XLOP_TEST_DATABASE_URL")
    if not base:
        pytest.skip("Set XLOP_TEST_DATABASE_URL to use a disposable PostgreSQL database.")
    name = f"identity_test_{uuid.uuid4().hex}"
    with psycopg.connect(base, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))

    class TestStore(PostgresStore):
        async def connect(self):
            conn = await psycopg.AsyncConnection.connect(self.dsn)
            await conn.execute(sql.SQL("SET search_path = {}").format(sql.Identifier(name)))
            return conn

    store = TestStore(base)
    try:
        yield store, name
    finally:
        with psycopg.connect(base, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def configure(store: PostgresStore, *, secure: bool = False):
    world = load_world(DEFAULT_WORLD_PATH)
    identity = IdentityService(store, frozenset({ORIGIN}), secure)

    @asynccontextmanager
    async def lifespan(app):
        await store.initialize(world)
        await identity.initialize(world.id)
        yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(identity.router)
    return app, identity


def register(client: TestClient, who: str):
    return client.post("/api/v1/auth/register", headers=HEADERS, json={
        "username": who, "password": PASSWORD, "nickname": f"Hráč {who}",
    })


def test_identity_login_logout_profile_ownership_and_redaction(database):
    store, _ = database
    app, identity = configure(store)
    with TestClient(app, base_url=ORIGIN) as first, TestClient(app, base_url=ORIGIN) as second:
        assert first.get("/api/v1/auth/me").status_code == 401
        assert first.post("/api/v1/auth/register", json={
            "username": "playerone", "password": PASSWORD, "nickname": "Jana",
        }).status_code == 403
        bad_secret = "this-secret-must-not-be-returned" * 7
        malformed = first.post("/api/v1/auth/register", headers=HEADERS, json={
            "username": "playerone", "password": bad_secret, "nickname": "Jana",
        })
        assert malformed.status_code == 422 and "this-secret" not in malformed.text
        a, b = register(first, "playerone"), register(second, "playertwo")
        assert (a.status_code, b.status_code) == (201, 201)
        first_profile, second_profile = a.json()["profile"], b.json()["profile"]
        assert first_profile["id"] != second_profile["id"]
        assert first_profile["worldId"] == second_profile["worldId"]
        assert first_profile["kind"] == "human"
        assert "password" not in a.text and "token_hash" not in a.text
        cookie = a.headers["set-cookie"]
        assert all(x in cookie for x in ("HttpOnly", "SameSite=strict", "Path=/", "Max-Age=43200"))
        assert first.get("/api/v1/auth/me").json() == {"profile": first_profile}
        assert first.get("/api/v1/auth/me", headers={"Origin": "https://example.invalid"}).status_code == 403
        assert first.patch("/api/v1/profile", headers=HEADERS, json={
            "id": second_profile["id"], "nickname": "Jiný hráč",
        }).status_code == 422
        assert first.patch("/api/v1/profile", headers=HEADERS, json={
            "avatar": "http://127.0.0.1/private",
        }).status_code == 422
        updated = first.patch("/api/v1/profile", headers=HEADERS, json={
            "nickname": "Jana 2", "avatar": "moon", "bio": "<b>Příběh</b>",
        }).json()["profile"]
        assert (updated["nickname"], updated["avatar"], updated["bio"]) == ("Jana 2", "moon", "<b>Příběh</b>")
        assert second.get("/api/v1/auth/me").json() == {"profile": second_profile}
        old = first.cookies.get(identity.cookie_name)
        assert first.post("/api/v1/auth/logout", headers=HEADERS).json() == {"status": "ok"}
        assert first.get("/api/v1/auth/me").status_code == 401
        assert asyncio.run(identity.resolve(old)) is None
        invalid = first.post("/api/v1/auth/login", headers=HEADERS, json={
            "username": "playerone", "password": "no",
        })
        absent = first.post("/api/v1/auth/login", headers=HEADERS, json={
            "username": "absent", "password": "no",
        })
        assert (invalid.status_code, invalid.json()) == (absent.status_code, absent.json())
        valid = first.post("/api/v1/auth/login", headers=HEADERS, json={
            "username": "PLAYERONE", "password": PASSWORD,
        })
        assert valid.json()["profile"] == updated
        new = first.cookies.get(identity.cookie_name)
        assert new and new != old

        async def inspect_storage():
            async with await store.connect() as conn:
                row = await (await conn.execute("""
                    SELECT p.password_hash,s.token_hash,p.password_salt
                    FROM xlop_profile p JOIN xlop_session s ON s.profile_id=p.id
                    WHERE p.id=%s
                    """, (updated["id"],))).fetchone()
            assert bytes(row[0]) != PASSWORD.encode()
            assert len(bytes(row[0])) == 32 and len(bytes(row[2])) == 16
            assert row[1] == digest_token(new)
        asyncio.run(inspect_storage())


def test_additive_schema_instance_namespace_restart_and_position(database):
    store, _ = database
    world = load_world(DEFAULT_WORLD_PATH)

    async def legacy_guest():
        from world.storage import Player
        await store.initialize(world)
        actor = Player(str(uuid.uuid4()), "Původní host", *world.spawn)
        await store.create_player(world.id, "1" * 64, actor)
        return actor

    guest = asyncio.run(legacy_guest())
    app, first = configure(store)
    with TestClient(app, base_url=ORIGIN) as client:
        profile = register(client, "navrat").json()["profile"]
        token = client.cookies.get(first.cookie_name)
        assert asyncio.run(first.position(profile["id"], world.spawn)) == world.spawn
        asyncio.run(first.move(profile["id"], 15, 14))
    app2, second = configure(store)
    with TestClient(app2, base_url=ORIGIN) as client:
        assert first.world_id == second.world_id
        assert client.get("/api/v1/auth/me", headers={
            "Cookie": f"{second.cookie_name}={token}",
        }).json()["profile"] == profile
        assert asyncio.run(second.position(profile["id"], world.spawn)) == (15, 14)
        assert asyncio.run(store.load_player(world.id, "1" * 64)) == guest

        async def expire():
            async with await store.connect() as conn:
                await conn.execute("UPDATE xlop_session SET expires_at=now()")
        asyncio.run(expire())
        assert asyncio.run(second.resolve(token)) is None
