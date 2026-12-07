"""Instance-local accounts, opaque sessions and owner-only profiles."""
from __future__ import annotations

import asyncio
from collections import OrderedDict, deque
import hashlib
import hmac
import re
import secrets
import time
import unicodedata
import uuid

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .storage import PostgresStore

SESSION_SECONDS = 12 * 60 * 60
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,23}", re.ASCII)
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}", re.ASCII)
AVATARS = frozenset({"ember", "moss", "moon"})
HASH_SALT_BYTES = 16
DUMMY_SALT = bytes(HASH_SALT_BYTES)
DUMMY_DIGEST = bytes(32)
MAX_LIMIT_KEYS = 4096


class SafeIdentityRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def route(request: Request):
            # Do not let FastAPI echo a malformed credential or submitted body.
            # The shipped reverse proxy also limits chunked bodies at the boundary.
            length = request.headers.get("content-length")
            if length and (not length.isdecimal() or len(length) > 5 or int(length) > 8192):
                return JSONResponse({"detail": "body_too_large"}, status_code=413)
            try:
                return await handler(request)
            except RequestValidationError:
                return JSONResponse(
                    {"detail": "invalid_request"}, status_code=422,
                    headers={"Cache-Control": "no-store"},
                )

        return route


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Credentials(StrictModel):
    username: str = Field(min_length=3, max_length=24)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("password")
    @classmethod
    def valid_encoding(cls, value: str) -> str:
        value.encode("utf-8")
        return value


class Registration(Credentials):
    nickname: str = Field(min_length=2, max_length=24)


class ProfileChange(StrictModel):
    nickname: str | None = Field(default=None, min_length=2, max_length=24)
    avatar: str | None = Field(default=None, max_length=16)
    bio: str | None = Field(default=None, max_length=240)


def digest_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def password_digest(password: str, salt: bytes) -> bytes:
    # Bounded concurrent use: OWASP's scrypt parameters N=2^15, r=8, p=3.
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3,
        maxmem=48 * 1024 * 1024, dklen=32,
    )


def username_value(value: str) -> str:
    name = value.lower()
    if not value.isascii() or not USERNAME.fullmatch(name):
        raise HTTPException(422, "invalid_username")
    return name


def nickname_value(value: str) -> str:
    name = unicodedata.normalize("NFC", value.strip())
    if not (2 <= len(name) <= 24 and any(c.isalnum() for c in name)
            and all(c in " _-" or unicodedata.category(c)[0] in "LMN" for c in name)):
        raise HTTPException(422, "invalid_nickname")
    return name


def bio_value(value: str) -> str:
    bio = unicodedata.normalize("NFC", value.strip())
    if len(bio) > 240 or any(unicodedata.category(c).startswith("C") for c in bio):
        raise HTTPException(422, "invalid_bio")
    return bio


class AuthLimit:
    """A small in-process limiter for the one-worker, non-public local server."""
    def __init__(self) -> None:
        self.hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def charge(self, key: tuple[str, str], count: int, period: int) -> None:
        now = time.monotonic()
        timestamps = self.hits.setdefault(key, deque())
        self.hits.move_to_end(key)
        if len(self.hits) > MAX_LIMIT_KEYS:
            self.hits.popitem(last=False)
        while timestamps and timestamps[0] <= now - period:
            timestamps.popleft()
        if len(timestamps) >= count:
            remaining = max(1, int(period - (now - timestamps[0]) + 0.999))
            raise HTTPException(429, "auth_rate_limited", headers={"Retry-After": str(remaining)})
        timestamps.append(now)


class IdentityService:
    def __init__(
        self, store: PostgresStore, origins: frozenset[str], secure_cookie: bool = False,
    ) -> None:
        self.store = store
        self.origins = origins
        self.secure_cookie = secure_cookie
        self.cookie_name = "__Host-xlop_session" if secure_cookie else "xlop_session"
        self.world_id = ""
        self.limiter = AuthLimit()
        self.kdfs = asyncio.Semaphore(2)
        self.router = APIRouter(prefix="/api/v1", route_class=SafeIdentityRoute)
        self.router.add_api_route("/auth/register", self.register, methods=["POST"], status_code=201)
        self.router.add_api_route("/auth/login", self.login, methods=["POST"])
        self.router.add_api_route("/auth/logout", self.logout, methods=["POST"])
        self.router.add_api_route("/auth/me", self.me, methods=["GET"])
        self.router.add_api_route("/profile", self.update_profile, methods=["PATCH"])

    async def initialize(self, map_id: str) -> None:
        async with await self.store.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_instance_identity (
                    map_id text PRIMARY KEY REFERENCES xlop_world(id),
                    namespace_id uuid NOT NULL UNIQUE,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
                """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_profile (
                    id uuid PRIMARY KEY,
                    world_id uuid NOT NULL REFERENCES xlop_instance_identity(namespace_id),
                    username varchar(24) NOT NULL,
                    password_salt bytea NOT NULL,
                    password_hash bytea NOT NULL,
                    nickname varchar(24) NOT NULL,
                    avatar text NOT NULL DEFAULT 'ember' CHECK (avatar IN ('ember', 'moss', 'moon')),
                    bio varchar(240) NOT NULL DEFAULT '',
                    x integer CHECK (x >= 0),
                    y integer CHECK (y >= 0),
                    created_at timestamptz NOT NULL DEFAULT now(),
                    UNIQUE (world_id, username),
                    CHECK ((x IS NULL) = (y IS NULL))
                )
                """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_session (
                    token_hash char(64) PRIMARY KEY,
                    profile_id uuid NOT NULL REFERENCES xlop_profile(id) ON DELETE CASCADE,
                    expires_at timestamptz NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
                """)
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS xlop_session_expiry_idx ON xlop_session(expires_at)
                """)
            await conn.execute("""
                CREATE INDEX IF NOT EXISTS xlop_session_profile_idx ON xlop_session(profile_id,created_at)
                """)
            await conn.execute("""
                INSERT INTO xlop_instance_identity (map_id,namespace_id) VALUES (%s,%s)
                ON CONFLICT (map_id) DO NOTHING
                """, (map_id, uuid.uuid4()))
            row = await (await conn.execute("""
                SELECT namespace_id FROM xlop_instance_identity WHERE map_id=%s
                """, (map_id,))).fetchone()
        assert row is not None
        self.world_id = str(row[0])
        # Cookies are scoped by hostname, not port. Distinct test worlds on
        # one host must not replace each other's login cookie.
        prefix = "__Host-" if self.secure_cookie else ""
        self.cookie_name = f"{prefix}xlop_session_{uuid.UUID(self.world_id).hex}"

    def check_origin(self, request: Request, *, write: bool = False) -> None:
        origins = request.headers.getlist("origin")
        if (len(origins) > 1 or (origins and origins[0] not in self.origins)
                or (write and not origins)
                or request.headers.get("sec-fetch-site") == "cross-site"):
            raise HTTPException(403, "invalid_origin")

    def limit(self, request: Request, action: str, username: str) -> None:
        # Never use raw X-Forwarded-For; known proxy addresses can be trusted
        # only by the HTTP server's explicitly configured proxy middleware.
        host = request.client.host if request.client else "unknown-peer"
        self.limiter.charge(("global", "*"), 80, 60)
        self.limiter.charge((action, host), 8 if action == "reg" else 20, 60)
        if action == "login":
            self.limiter.charge(("user", username), 7, 300)

    async def derive(self, password: str, salt: bytes) -> bytes:
        async with self.kdfs:
            # Cpu-heavy verification never runs on the authoritative game loop.
            return await asyncio.to_thread(password_digest, password, salt)

    def public(self, row) -> dict:
        return {
            "id": str(row[0]), "username": row[1], "nickname": row[2],
            "avatar": row[3], "bio": row[4], "worldId": self.world_id, "kind": "human",
        }

    async def resolve(self, token: str | None) -> dict | None:
        if not token or not TOKEN.fullmatch(token):
            return None
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                SELECT p.id,p.username,p.nickname,p.avatar,p.bio
                FROM xlop_session s JOIN xlop_profile p ON p.id=s.profile_id
                WHERE s.token_hash=%s AND s.expires_at>now() AND p.world_id=%s
                """, (digest_token(token), self.world_id))).fetchone()
        return self.public(row) if row else None

    async def require(self, request: Request, *, write: bool = False) -> dict:
        self.check_origin(request, write=write)
        profile = await self.resolve(request.cookies.get(self.cookie_name))
        if profile is None:
            raise HTTPException(401, "authentication_required")
        return profile

    async def issue(self, conn, profile_id: uuid.UUID, old_token: str | None) -> str:
        # Serialize sessions per profile to keep the cap true even on concurrent login.
        await conn.execute("SELECT id FROM xlop_profile WHERE id=%s FOR UPDATE", (profile_id,))
        if old_token and TOKEN.fullmatch(old_token):
            await conn.execute("""
                DELETE FROM xlop_session s USING xlop_profile p
                WHERE s.profile_id=p.id AND p.world_id=%s AND s.token_hash=%s
                """, (self.world_id, digest_token(old_token)))
        await conn.execute("""
            DELETE FROM xlop_session
            WHERE token_hash IN (SELECT token_hash FROM xlop_session
                                  WHERE expires_at<=now() ORDER BY expires_at LIMIT 100)
            """)
        await conn.execute("""
            DELETE FROM xlop_session WHERE profile_id=%s AND token_hash IN (
                SELECT token_hash FROM xlop_session WHERE profile_id=%s
                ORDER BY created_at DESC, token_hash OFFSET 7
            )
            """, (profile_id, profile_id))
        token = secrets.token_urlsafe(32)
        await conn.execute("""
            INSERT INTO xlop_session (token_hash,profile_id,expires_at)
            VALUES (%s,%s,now()+make_interval(secs=>%s))
            """, (digest_token(token), profile_id, SESSION_SECONDS))
        return token

    def send_session(self, response: Response, token: str) -> None:
        response.headers["Cache-Control"] = "no-store"
        response.set_cookie(
            self.cookie_name, token, max_age=SESSION_SECONDS, httponly=True,
            samesite="strict", secure=self.secure_cookie, path="/",
        )

    async def register(self, payload: Registration, request: Request, response: Response) -> dict:
        self.check_origin(request, write=True)
        name = username_value(payload.username)
        nickname = nickname_value(payload.nickname)
        if len(payload.password) < 12:
            raise HTTPException(422, "password_too_short")
        self.limit(request, "reg", name)
        salt = secrets.token_bytes(HASH_SALT_BYTES)
        pwd_hash = await self.derive(payload.password, salt)
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                INSERT INTO xlop_profile (id,world_id,username,password_salt,password_hash,nickname)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT (world_id,username) DO NOTHING
                RETURNING id,username,nickname,avatar,bio
                """, (uuid.uuid4(), self.world_id, name, salt, pwd_hash, nickname))).fetchone()
            if row is None:
                raise HTTPException(409, "registration_unavailable")
            token = await self.issue(conn, row[0], request.cookies.get(self.cookie_name))
        self.send_session(response, token)
        return {"profile": self.public(row)}

    async def login(self, payload: Credentials, request: Request, response: Response) -> dict:
        self.check_origin(request, write=True)
        name = username_value(payload.username)
        self.limit(request, "login", name)
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                SELECT id,username,nickname,avatar,bio,password_salt,password_hash
                FROM xlop_profile WHERE world_id=%s AND username=%s
                """, (self.world_id, name))).fetchone()
        value = await self.derive(payload.password, bytes(row[5]) if row else DUMMY_SALT)
        match = hmac.compare_digest(value, bytes(row[6]) if row else DUMMY_DIGEST)
        if row is None or not match:
            raise HTTPException(401, "invalid_credentials")
        async with await self.store.connect() as conn:
            token = await self.issue(conn, row[0], request.cookies.get(self.cookie_name))
        self.send_session(response, token)
        return {"profile": self.public(row)}

    async def logout(self, request: Request, response: Response) -> dict:
        self.check_origin(request, write=True)
        token = request.cookies.get(self.cookie_name)
        if token and TOKEN.fullmatch(token):
            async with await self.store.connect() as conn:
                await conn.execute("""
                    DELETE FROM xlop_session s USING xlop_profile p
                    WHERE s.profile_id=p.id AND p.world_id=%s AND s.token_hash=%s
                    """, (self.world_id, digest_token(token)))
        response.delete_cookie(
            self.cookie_name, path="/", httponly=True, samesite="strict", secure=self.secure_cookie,
        )
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ok"}

    async def me(self, request: Request, response: Response) -> dict:
        profile = await self.require(request)
        response.headers["Cache-Control"] = "no-store"
        return {"profile": profile}

    async def update_profile(self, payload: ProfileChange, request: Request, response: Response) -> dict:
        profile = await self.require(request, write=True)
        nickname = nickname_value(payload.nickname) if payload.nickname is not None else None
        avatar = payload.avatar
        if avatar is not None and avatar not in AVATARS:
            raise HTTPException(422, "invalid_avatar")
        bio = bio_value(payload.bio) if payload.bio is not None else None
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                UPDATE xlop_profile SET nickname=coalesce(%s,nickname),
                    avatar=coalesce(%s,avatar), bio=coalesce(%s,bio)
                WHERE id=%s AND world_id=%s
                RETURNING id,username,nickname,avatar,bio
                """, (nickname, avatar, bio, profile["id"], self.world_id))).fetchone()
        if row is None:
            raise HTTPException(401, "authentication_required")
        response.headers["Cache-Control"] = "no-store"
        return {"profile": self.public(row)}

    async def position(self, profile_id: str, spawn: tuple[int, int]) -> tuple[int, int]:
        async with await self.store.connect() as conn:
            row = await (await conn.execute("""
                SELECT x,y FROM xlop_profile WHERE id=%s AND world_id=%s
                """, (profile_id, self.world_id))).fetchone()
        if row is None:
            raise RuntimeError("Account is outside this world.")
        return (row[0], row[1]) if row[0] is not None else spawn

    async def move(self, profile_id: str, x: int, y: int) -> None:
        async with await self.store.connect() as conn:
            cursor = await conn.execute("""
                UPDATE xlop_profile SET x=%s,y=%s WHERE id=%s AND world_id=%s
                """, (x, y, profile_id, self.world_id))
            if cursor.rowcount != 1:
                raise RuntimeError("Account is outside this world.")
