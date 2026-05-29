from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from src.auth import AuthUser, get_current_user
from src.models import MetaGeoCity, MetaTargetingItem
from src.repositories.meta_repository import MetaRepository
from src.services.meta_client import MetaApiError
from src.services.meta_targeting_search import MetaTargetingSearchService
from src.dependencies import get_meta_repository

router = APIRouter(prefix="/meta/targeting", tags=["meta-targeting"])


def get_targeting_search() -> MetaTargetingSearchService:
    return MetaTargetingSearchService()


@router.get("/geo", response_model=List[MetaGeoCity])
def search_geo(
    q: str = Query(..., min_length=1),
    country_code: Optional[str] = Query(None),
    user: AuthUser = Depends(get_current_user),
    repository: MetaRepository = Depends(get_meta_repository),
    search: MetaTargetingSearchService = Depends(get_targeting_search),
) -> List[MetaGeoCity]:
    credentials = repository.get_credentials(user.username)
    if not credentials:
        raise HTTPException(status_code=400, detail="Connect your Meta account first.")
    try:
        results = search.search_cities(credentials.access_token, q, country_code=country_code)
    except MetaApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return [
        MetaGeoCity(
            key=str(item["key"]),
            name=item.get("name", ""),
            country_code=item.get("country_code", ""),
            region=item.get("region"),
        )
        for item in results
    ]


@router.get("/interests", response_model=List[MetaTargetingItem])
def search_interests(
    q: str = Query(..., min_length=1),
    user: AuthUser = Depends(get_current_user),
    repository: MetaRepository = Depends(get_meta_repository),
    search: MetaTargetingSearchService = Depends(get_targeting_search),
) -> List[MetaTargetingItem]:
    credentials = repository.get_credentials(user.username)
    if not credentials:
        raise HTTPException(status_code=400, detail="Connect your Meta account first.")
    try:
        results = search.search_interests(credentials.access_token, q)
    except MetaApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return [
        MetaTargetingItem(id=str(item["id"]), name=item.get("name", ""))
        for item in results
    ]


@router.get("/behaviors", response_model=List[MetaTargetingItem])
def search_behaviors(
    q: str = Query(..., min_length=1),
    user: AuthUser = Depends(get_current_user),
    repository: MetaRepository = Depends(get_meta_repository),
    search: MetaTargetingSearchService = Depends(get_targeting_search),
) -> List[MetaTargetingItem]:
    credentials = repository.get_credentials(user.username)
    if not credentials:
        raise HTTPException(status_code=400, detail="Connect your Meta account first.")
    try:
        results = search.search_behaviors(
            credentials.access_token,
            q,
            credentials.ad_account_id,
        )
    except MetaApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return [
        MetaTargetingItem(id=str(item["id"]), name=item.get("name", ""))
        for item in results
    ]
