"""PostgreSQL store. Opaque resume credentials never leave the join response."""
from dataclasses import dataclass
from typing import Protocol

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from .map_data import WorldMap


@dataclass(frozen=True)
class Player:
    id: str
    nickname: str
    x: int
    y: int
    kind: str = "guest"
    avatar: str = "ember"

    def public(self) -> dict[str, str | int]:
        details: dict[str, str | int] = {
            "id": self.id, "nickname": self.nickname, "x": self.x, "y": self.y
        }
        if self.kind != "guest":
            details.update(kind=self.kind, avatar=self.avatar)
        return details


class Store(Protocol):
    async def initialize(self, world: WorldMap) -> None: ...
    async def ready(self) -> None: ...
    async def load_player(self, world_id: str, token_hash: str) -> Player | None: ...
    async def create_player(self, world_id: str, token_hash: str, player: Player) -> None: ...
    async def move_player(self, world_id: str, player: Player) -> None: ...


class PostgresStore:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    async def connect(self) -> AsyncConnection:
        return await AsyncConnection.connect(
            self.dsn, connect_timeout=3,
            options="-c statement_timeout=3000 -c lock_timeout=1500",
        )

    async def initialize(self, world: WorldMap) -> None:
        async with await self.connect() as conn:
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_world (
                    id text PRIMARY KEY,
                    definition jsonb NOT NULL,
                    created_at timestamptz NOT NULL DEFAULT now()
                )
                """)
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS xlop_guest (
                    id uuid PRIMARY KEY,
                    world_id text NOT NULL REFERENCES xlop_world(id),
                    token_hash char(64) NOT NULL,
                    nickname varchar(24) NOT NULL,
                    x integer NOT NULL CHECK (x >= 0),
                    y integer NOT NULL CHECK (y >= 0),
                    updated_at timestamptz NOT NULL DEFAULT now(),
                    UNIQUE (world_id, token_hash)
                )
                """)
            await conn.execute("""
                INSERT INTO xlop_world (id, definition) VALUES (%s, %s)
                ON CONFLICT (id) DO UPDATE SET definition = EXCLUDED.definition
                """, (world.id, Jsonb(world.data)))

    async def ready(self) -> None:
        async with await self.connect() as conn:
            await conn.execute("SELECT id FROM xlop_world LIMIT 1")

    async def load_player(self, world_id: str, token_hash: str) -> Player | None:
        async with await self.connect() as conn:
            cursor = await conn.execute(
                "SELECT id, nickname, x, y FROM xlop_guest WHERE world_id = %s AND token_hash = %s",
                (world_id, token_hash),
            )
            row = await cursor.fetchone()
        return Player(str(row[0]), row[1], row[2], row[3]) if row else None

    async def create_player(self, world_id: str, token_hash: str, player: Player) -> None:
        async with await self.connect() as conn:
            await conn.execute("""
                INSERT INTO xlop_guest (id, world_id, token_hash, nickname, x, y)
                VALUES (%s, %s, %s, %s, %s, %s)
                """, (player.id, world_id, token_hash, player.nickname, player.x, player.y))

    async def move_player(self, world_id: str, player: Player) -> None:
        async with await self.connect() as conn:
            cursor = await conn.execute("""
                UPDATE xlop_guest SET x = %s, y = %s, updated_at = now()
                WHERE id = %s AND world_id = %s
                """, (player.x, player.y, player.id, world_id))
            if cursor.rowcount != 1:
                raise RuntimeError("The connected player is no longer present in storage")
