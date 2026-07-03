"""Firestore repository for the RNG audit trail (DrawLog)."""
import hashlib
import json
from datetime import datetime
from typing import Optional

from src.models.schemas import DrawLog, new_id
from src.repositories.base import BaseRepository


class DrawLogRepository(BaseRepository):
    collection_name = "draw_logs"

    async def create_for_room(self, room_id: str, seed: str) -> DrawLog:
        log = DrawLog(room_id=room_id, seed=seed)
        await self.collection.document(log.id).set(log.model_dump())
        return log

    async def get_by_room(self, room_id: str) -> Optional[DrawLog]:
        query = self.collection.where("room_id", "==", room_id).limit(1)
        docs = [d async for d in query.stream()]
        if not docs:
            return None
        return DrawLog(**docs[0].to_dict())

    async def append_draw(self, log_id: str, draw_number: int, value: int) -> None:
        doc_ref = self.collection.document(log_id)
        snapshot = await doc_ref.get()
        if not snapshot.exists:
            return
        log = DrawLog(**snapshot.to_dict())
        log.sequence.append({
            "draw_number": draw_number,
            "value": value,
            "source": "server_csprng",
        })
        await doc_ref.update({"sequence": log.sequence})

    async def finalize(self, log_id: str) -> None:
        """Compute and store a hash chaining the full draw sequence, so the
        fairness of a finished game can be independently verified."""
        doc_ref = self.collection.document(log_id)
        snapshot = await doc_ref.get()
        if not snapshot.exists:
            return
        log = DrawLog(**snapshot.to_dict())
        payload = json.dumps({"seed": log.seed, "sequence": log.sequence}, sort_keys=True, default=str)
        final_hash = hashlib.sha256(payload.encode()).hexdigest()
        await doc_ref.update({"final_hash": final_hash})
