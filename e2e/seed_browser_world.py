"""Pin a synthetic namespace for fresh browser-test databases, never install on a live world."""
import asyncio
import os

from world.identity import IdentityService
from world.map_data import DEFAULT_WORLD_PATH, load_world
from world.storage import PostgresStore

FIXTURE_ID = '213fb84e-f282-4bc4-a105-32af1cbe6ecc'


async def main():
    if os.environ.get('XLOP_EMPTY_BROWSER_FIXTURE') != '1':
        raise RuntimeError('This command requires an explicitly selected disposable browser fixture')
    store = PostgresStore(os.environ['DATABASE_URL'])
    async with await store.connect() as conn:
        row = await (await conn.execute("SELECT to_regclass('xlop_world')")).fetchone()
        if row[0] is not None:
            raise RuntimeError('Refusing to seed a database that already contains XLOP WORLD')
    world = load_world(DEFAULT_WORLD_PATH)
    await store.initialize(world)
    identity = IdentityService(store, frozenset(), False)
    await identity.initialize(world.id)
    async with await store.connect() as conn:
        await conn.execute("""
            UPDATE xlop_instance_identity SET namespace_id=%s WHERE map_id=%s
        """, (FIXTURE_ID, world.id))


if __name__ == '__main__':
    asyncio.run(main())
