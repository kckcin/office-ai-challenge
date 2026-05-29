import json
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from src.db.models import ChatSessionRow
from src.services.cache import CacheService


class ChatRepository:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cache = CacheService()

    def save(self, session: Dict[str, Any], owner: str = "anonymous") -> None:
        session_id = session["session_id"]
        serializable = self._serialize(session)
        payload = json.dumps(serializable, default=str)
        row = self.db.get(ChatSessionRow, session_id)
        if row:
            row.payload = payload
            row.owner = owner
        else:
            row = ChatSessionRow(
                session_id=session_id,
                owner=owner,
                payload=payload,
                created_at=session.get("created_at"),
            )
            self.db.add(row)
        self.db.commit()
        self.cache.set_json(self._cache_key(session_id), serializable)

    def get(self, session_id: str) -> Optional[Dict[str, Any]]:
        cached = self.cache.get_json(self._cache_key(session_id))
        if cached:
            return self._deserialize(cached)

        row = self.db.get(ChatSessionRow, session_id)
        if not row:
            return None
        data = self._deserialize(json.loads(row.payload))
        self.cache.set_json(self._cache_key(session_id), self._serialize(data))
        return data

    @staticmethod
    def _cache_key(session_id: str) -> str:
        return f"chat_session:{session_id}"

    @staticmethod
    def _serialize(session: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(session)
        phase = payload.get("phase")
        if hasattr(phase, "value"):
            payload["phase"] = phase.value
        agent_mode = payload.get("agent_mode")
        if hasattr(agent_mode, "value"):
            payload["agent_mode"] = agent_mode.value
        partial = payload.get("partial_brief", {})
        serialized_partial = {}
        for key, value in partial.items():
            if hasattr(value, "value"):
                serialized_partial[key] = value.value
            elif hasattr(value, "isoformat"):
                serialized_partial[key] = value.isoformat()
            else:
                serialized_partial[key] = value
        payload["partial_brief"] = serialized_partial
        return payload

    @staticmethod
    def _deserialize(payload: Dict[str, Any]) -> Dict[str, Any]:
        from src.models import CampaignObjective, ChatPhase

        if payload.get("phase"):
            payload["phase"] = ChatPhase(payload["phase"])
        if payload.get("agent_mode"):
            from src.models import AgentMode

            payload["agent_mode"] = AgentMode(payload["agent_mode"])
        partial = payload.get("partial_brief", {})
        if partial.get("objective"):
            try:
                partial["objective"] = CampaignObjective(partial["objective"])
            except ValueError:
                pass
        for date_field in ("start_date", "end_date"):
            if partial.get(date_field) and isinstance(partial[date_field], str):
                from datetime import date

                partial[date_field] = date.fromisoformat(partial[date_field])
        payload["partial_brief"] = partial
        return payload
