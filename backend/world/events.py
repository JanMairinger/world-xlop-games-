"""Local v1 game events. These are not signed federation messages."""
from datetime import datetime, timezone
from uuid import uuid4


def event_envelope(world_id: str, actor_id: str, actor_kind: str, kind: str, payload: dict) -> dict:
    return {
        "version": 1,
        "eventId": str(uuid4()),
        "originWorldId": world_id,
        "actor": {"id": actor_id, "kind": actor_kind},
        "type": kind,
        "occurredAt": datetime.now(timezone.utc).isoformat(),
        "payload": payload,
    }
