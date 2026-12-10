"""Full request → paired Bridge → reviewed fiction path on disposable PostgreSQL."""
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from test_companions import config, exchange, pair
from test_identity import HEADERS, PASSWORD, database, register
from world.app import create_app
from world.companions import BRIDGE_V3, CIVILIZATION_IDEAS


@pytest.mark.parametrize("kind", ["object", "settlement"])
def test_owned_bridge_ideas_are_reviewable_fiction_not_game_actions(database, monkeypatch, kind):
    store, _ = database
    monkeypatch.setenv("WORLD_GENESIS_SEED", "settlement-ideas-test")
    monkeypatch.delenv("WORLD_DNA_OLLAMA_URL", raising=False)
    app = create_app(store=store, allowed_origins=frozenset({HEADERS["Origin"]}))
    base = "/api/v1/imagination"

    with TestClient(app) as client:
        who = register(client, "conceptscout").json()["profile"]["id"]
        assert client.get(base + "/state", headers=HEADERS).json()["civilizationIdeas"]
        actor = config(client, name="Gem", model="gemma3:1b", paused=False, sharing=True).json()["companion"]["id"]
        code = pair(client)
        owner_cookies = dict(client.cookies)
        client.cookies.clear()
        stranger = register(client, "conceptreviewer").json()["profile"]["id"]
        stranger_cookies = dict(client.cookies)
        client.cookies.clear()
        token = exchange(client, code).json()["token"]
        auth = {"Authorization": f"Bearer {token}"}

        def post(body):
            return client.post(base + "/lore", headers=HEADERS, json=body)

        idea = {"actorId": actor, "category": "dream", "topic": f"{kind}_idea"}
        with client.websocket_connect("/api/v1/bridge", headers=dict(auth), subprotocols=[BRIDGE_V3]):
            client.cookies.update(owner_cookies)
            assert post(idea).json()["detail"] == "civilization_bridge_required"
            client.cookies.clear()

        async def game_state(seed=False):
            hub = app.state.hub
            infinite = hub.infinite.state
            region = infinite.engine.region_at(14, -1)
            if seed:
                assert await infinite.ensure(region)
                assert await infinite.move_position(who, "human", 14, -1)
                await infinite.record(region, who, "human")
                player = SimpleNamespace(id=who, kind="human", x=14, y=-1)
                assert (await hub.civilization.view(player, admit=True))["settlement"]
            async with await store.connect() as conn:
                snapshot = await (await conn.execute("""
                    SELECT (SELECT jsonb_agg(t ORDER BY region_id) FROM xlop_civ_settlement t),
                           (SELECT jsonb_agg(t ORDER BY id) FROM xlop_civ_object t),
                           (SELECT jsonb_agg(t ORDER BY id) FROM xlop_civ_event t),
                           (SELECT jsonb_agg(t ORDER BY region_id) FROM xlop_infinite_region t)
                """)).fetchone()
            return region.id, snapshot

        with client.websocket_connect(
            "/api/v1/bridge", headers=dict(auth), subprotocols=[BRIDGE_V3, CIVILIZATION_IDEAS],
        ) as ws:
            assert ws.accepted_subprotocol == BRIDGE_V3
            client.cookies.update(stranger_cookies)
            assert post(idea).status_code == 403
            client.cookies.clear()
            client.cookies.update(owner_cookies)
            assert post(idea).json()["detail"] == "civilization_settlement_required"
            region, before = client.portal.call(game_state, True)
            assert post(idea | {"regionId": region}).status_code == 422
            assert post(idea | {"category": "event"}).status_code == 422
            admitted = post(idea)
            assert admitted.status_code == 202
            lore_id = admitted.json()["id"]
            run = ws.receive_json()
            assert run["version"] == 3 and run["mode"] == "lore"
            assert set(run["context"]) == {"world", "name", "personality", "category", "topic", "civilization"}
            assert set(run["context"]["civilization"]) == {"kind", "biome", "scale"}
            assert run["context"]["civilization"]["kind"] == kind
            concept = {"type": "lore", "category": "dream",
                       "title": "Kamenná píšťala", "text": "Mohla by volat poutníky do údolí."}
            response = {"type": "proposal", "requestId": run["requestId"], "action": concept}
            ws.send_json(response)
            assert ws.receive_json()["status"] == "applied"
            entries = client.get(base + "/lore", headers=HEADERS).json()["entries"]
            proposal, = entries
            assert proposal["civilization"] == {"regionId": region, "kind": kind}
            assert proposal["status"] == "pending"
            assert proposal["title"] == concept["title"]
            review = base + f"/lore/{lore_id}/review"
            assert client.post(review, headers=HEADERS, json={"decision": "approved"}).status_code == 403
            client.cookies.clear()

        assert client.portal.call(game_state)[1] == before

    monkeypatch.setenv("XLOP_ADMIN_PROFILE_IDS", stranger)
    app = create_app(store=store, allowed_origins=frozenset({HEADERS["Origin"]}))
    with TestClient(app) as client:
        assert client.post("/api/v1/auth/login", headers=HEADERS, json={
            "username": "conceptreviewer", "password": PASSWORD,
        }).is_success
        assert client.post(review, headers=HEADERS, json={"decision": "approved"}).is_success
        after, = client.get(base + "/lore", headers=HEADERS).json()["entries"]
        assert after["status"] == "approved"
        assert after["civilization"] == {"regionId": region, "kind": kind}
        assert client.portal.call(game_state)[1] == before
