import json
from typing import Optional

from sqlalchemy.orm import Session

from src.db.models import CampaignSessionRow
from src.models import SessionState
from src.services.cache import CacheService


class SessionRepository:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.cache = CacheService()

    def save(self, state: SessionState, owner: str = "anonymous") -> None:
        payload = state.model_dump_json()
        row = self.db.get(CampaignSessionRow, state.session_id)
        if row:
            row.payload = payload
            row.is_activated = state.is_activated
            row.owner = owner
        else:
            row = CampaignSessionRow(
                session_id=state.session_id,
                owner=owner,
                payload=payload,
                is_activated=state.is_activated,
                created_at=state.created_at,
                updated_at=state.updated_at,
            )
            self.db.add(row)
        self.db.commit()
        self.cache.set_json(self._cache_key(state.session_id), json.loads(payload))

    def get(self, session_id: str) -> Optional[SessionState]:
        cached = self.cache.get_json(self._cache_key(session_id))
        if cached:
            return SessionState.model_validate(cached)

        row = self.db.get(CampaignSessionRow, session_id)
        if not row:
            return None
        state = SessionState.model_validate_json(row.payload)
        self.cache.set_json(self._cache_key(session_id), state.model_dump(mode="json"))
        return state

    @staticmethod
    def _cache_key(session_id: str) -> str:
        return f"campaign_session:{session_id}"
