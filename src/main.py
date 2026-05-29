from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.meta_auth import router as meta_auth_router
from src.api.meta_targeting import router as meta_targeting_router
from src.auth import AuthUser, LoginRequest, TokenResponse, get_current_user, login_user
from src.config import get_settings
from src.infrastructure import bootstrap
from src.dependencies import get_chat_service, get_orchestrator
from src.models import (
    ActivationResponse,
    ApprovalRequest,
    CampaignBrief,
    ChatPlanMetaRequest,
    ChatRequest,
    ChatResponse,
    ChatStateResponse,
    SessionState,
    StartSessionResponse,
)
from src.orchestrator import CampaignOrchestrator
from src.services.chat_service import ChatService

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    bootstrap()
    yield


app = FastAPI(title="Meta Campaign Copilot", version="1.1.0", lifespan=lifespan)
app.include_router(meta_auth_router)
app.include_router(meta_targeting_router)
app.mount("/media", StaticFiles(directory=str(settings.media_dir)), name="media")
if settings.static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")


@app.get("/health")
def health() -> dict:
    from src.db.database import check_database
    from src.services.cache import check_redis

    postgres_ok = (
        check_database() if settings.database_url.startswith("postgresql") else True
    )
    redis_ok = check_redis() if settings.redis_url else None
    ok = postgres_ok and (redis_ok is not False)

    return {
        "ok": ok,
        "postgres": postgres_ok,
        "redis": redis_ok,
        "openai": settings.openai_configured,
        "meta_env": settings.meta_configured,
        "meta_oauth": settings.meta_oauth_configured,
        "meta_app_id": settings.meta_app_id,
        "auth_enabled": settings.auth_enabled,
        "database_url": settings.database_url.split("@")[-1],
        "redis_url": settings.redis_url,
    }


@app.get("/")
def index():
    index_path = settings.static_dir / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return {"message": "Meta Campaign Copilot API", "docs": "/docs"}


@app.post("/auth/login", response_model=TokenResponse)
def auth_login(request: LoginRequest) -> TokenResponse:
    return login_user(request)


@app.post("/sessions/start", response_model=StartSessionResponse)
def start_campaign_session(
    brief: CampaignBrief,
    orchestrator: CampaignOrchestrator = Depends(get_orchestrator),
    user: AuthUser = Depends(get_current_user),
) -> StartSessionResponse:
    return orchestrator.start_session(brief, owner=user.username)


@app.post("/sessions/{session_id}/creative/approval", response_model=SessionState)
def creative_approval(
    session_id: str,
    request: ApprovalRequest,
    orchestrator: CampaignOrchestrator = Depends(get_orchestrator),
    user: AuthUser = Depends(get_current_user),
) -> SessionState:
    return orchestrator.approve_creative(session_id, request, owner=user.username)


@app.post("/sessions/{session_id}/plan/approval", response_model=SessionState)
def plan_approval(
    session_id: str,
    request: ApprovalRequest,
    orchestrator: CampaignOrchestrator = Depends(get_orchestrator),
    user: AuthUser = Depends(get_current_user),
) -> SessionState:
    return orchestrator.approve_plan(session_id, request, owner=user.username)


@app.post("/sessions/{session_id}/activate", response_model=ActivationResponse)
def activate_campaign(
    session_id: str,
    orchestrator: CampaignOrchestrator = Depends(get_orchestrator),
    user: AuthUser = Depends(get_current_user),
) -> ActivationResponse:
    return orchestrator.activate(session_id, owner=user.username)


@app.get("/sessions/{session_id}", response_model=SessionState)
def get_session(
    session_id: str,
    orchestrator: CampaignOrchestrator = Depends(get_orchestrator),
    user: AuthUser = Depends(get_current_user),
) -> SessionState:
    return orchestrator.get_session(session_id)


@app.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    chat_service: ChatService = Depends(get_chat_service),
    user: AuthUser = Depends(get_current_user),
) -> ChatResponse:
    return chat_service.handle_message(
        request.message,
        request.session_id,
        owner=user.username,
    )


@app.get("/chat/{session_id}", response_model=ChatStateResponse)
def get_chat_state(
    session_id: str,
    chat_service: ChatService = Depends(get_chat_service),
    user: AuthUser = Depends(get_current_user),
) -> ChatStateResponse:
    return chat_service.get_state(session_id, owner=user.username)


@app.post("/chat/{session_id}/plan-meta", response_model=ChatResponse)
def confirm_plan_meta(
    session_id: str,
    request: ChatPlanMetaRequest,
    chat_service: ChatService = Depends(get_chat_service),
    user: AuthUser = Depends(get_current_user),
) -> ChatResponse:
    return chat_service.confirm_plan_meta(
        session_id,
        request.ad_account_id,
        request.page_id,
        owner=user.username,
        ad_account_name=request.ad_account_name,
        page_name=request.page_name,
    )


@app.post("/chat/{session_id}/publish", response_model=ChatResponse)
def publish_chat_campaign(
    session_id: str,
    chat_service: ChatService = Depends(get_chat_service),
    user: AuthUser = Depends(get_current_user),
) -> ChatResponse:
    return chat_service.publish_to_meta(session_id, owner=user.username)
