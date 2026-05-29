from fastapi import Depends
from sqlalchemy.orm import Session

from src.db.database import get_db
from src.orchestrator import CampaignOrchestrator
from src.repositories.chat_repository import ChatRepository
from src.repositories.meta_repository import MetaRepository
from src.repositories.session_repository import SessionRepository
from src.services.chat_service import ChatService


def get_session_repository(db: Session = Depends(get_db)) -> SessionRepository:
    return SessionRepository(db)


def get_chat_repository(db: Session = Depends(get_db)) -> ChatRepository:
    return ChatRepository(db)


def get_meta_repository(db: Session = Depends(get_db)) -> MetaRepository:
    return MetaRepository(db)


def get_orchestrator(
    repository: SessionRepository = Depends(get_session_repository),
    meta_repository: MetaRepository = Depends(get_meta_repository),
) -> CampaignOrchestrator:
    return CampaignOrchestrator(repository, meta_repository)


def get_chat_service(
    orchestrator: CampaignOrchestrator = Depends(get_orchestrator),
    chat_repository: ChatRepository = Depends(get_chat_repository),
) -> ChatService:
    return ChatService(orchestrator, chat_repository)
