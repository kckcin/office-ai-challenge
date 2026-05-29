from typing import List

from fastapi import APIRouter, Depends, Query
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from src.auth import AuthUser, get_current_user
from src.config import get_settings
from src.db.database import get_db
from src.models import (
    MetaAdAccount,
    MetaConnectionStatus,
    MetaLoginUrlResponse,
    MetaOAuthSetupInfo,
    MetaPage,
    MetaSelectAccountRequest,
)
from src.repositories.meta_repository import MetaRepository
from src.services.meta_oauth_service import MetaOAuthService

router = APIRouter(prefix="/auth/meta", tags=["meta-auth"])
settings = get_settings()


def get_meta_repository(db: Session = Depends(get_db)) -> MetaRepository:
    return MetaRepository(db)


def get_meta_oauth_service(
    repository: MetaRepository = Depends(get_meta_repository),
) -> MetaOAuthService:
    return MetaOAuthService(repository)


@router.get("/setup", response_model=MetaOAuthSetupInfo)
def meta_setup() -> MetaOAuthSetupInfo:
    configured = settings.meta_oauth_configured
    can_connect = configured and (
        settings.meta_oauth_redirect_is_https or settings.meta_oauth_allow_insecure_http
    )
    return MetaOAuthSetupInfo(
        configured=can_connect,
        app_id=settings.meta_app_id,
        redirect_uri=settings.meta_redirect_uri,
        redirect_is_https=settings.meta_oauth_redirect_is_https,
        needs_https_tunnel=settings.meta_oauth_needs_https_tunnel,
        setup_hint=settings.meta_oauth_setup_hint(),
    )


@router.get("/login-url", response_model=MetaLoginUrlResponse)
def meta_login_url(
    user: AuthUser = Depends(get_current_user),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
) -> MetaLoginUrlResponse:
    return MetaLoginUrlResponse(url=oauth.build_login_url(user.username))


@router.get("/callback")
def meta_callback(
    code: str = Query(...),
    state: str = Query(...),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
):
    oauth.handle_callback(code=code, state=state)
    base = settings.public_base_url.rstrip("/")
    return RedirectResponse(url=f"{base}/?meta_connected=1")


@router.get("/status", response_model=MetaConnectionStatus)
def meta_status(
    user: AuthUser = Depends(get_current_user),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
) -> MetaConnectionStatus:
    return oauth.get_status(user.username)


@router.get("/ad-accounts", response_model=List[MetaAdAccount])
def meta_ad_accounts(
    user: AuthUser = Depends(get_current_user),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
) -> List[MetaAdAccount]:
    return oauth.list_ad_accounts(user.username)


@router.get("/pages", response_model=List[MetaPage])
def meta_pages(
    user: AuthUser = Depends(get_current_user),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
) -> List[MetaPage]:
    return oauth.list_pages(user.username)


@router.post("/select", response_model=MetaConnectionStatus)
def meta_select_account(
    request: MetaSelectAccountRequest,
    user: AuthUser = Depends(get_current_user),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
) -> MetaConnectionStatus:
    return oauth.select_account(
        user.username,
        request.ad_account_id,
        request.page_id,
    )


@router.delete("/disconnect", response_model=MetaConnectionStatus)
def meta_disconnect(
    user: AuthUser = Depends(get_current_user),
    oauth: MetaOAuthService = Depends(get_meta_oauth_service),
) -> MetaConnectionStatus:
    oauth.disconnect(user.username)
    return MetaConnectionStatus(connected=False)
