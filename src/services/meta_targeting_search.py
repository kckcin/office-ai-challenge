"""Meta Marketing API targeting search (geo, interests, behaviors)."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

import httpx

from src.config import get_settings
from src.services.meta_client import MetaApiError

logger = logging.getLogger(__name__)


class MetaTargetingSearchService:
    def __init__(self) -> None:
        self.settings = get_settings()

    def search_cities(
        self,
        access_token: str,
        query: str,
        country_code: Optional[str] = None,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        params: Dict[str, Any] = {
            "type": "adgeolocation",
            "location_types": json.dumps(["city"]),
            "q": query.strip(),
            "limit": limit,
        }
        if country_code:
            params["country_code"] = country_code.upper()
        data = self._graph_get("search", access_token, params)
        return [item for item in data.get("data", []) if item.get("key")]

    def search_interests(
        self,
        access_token: str,
        query: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        params = {
            "type": "adinterest",
            "q": query.strip(),
            "limit": limit,
        }
        data = self._graph_get("search", access_token, params)
        return [item for item in data.get("data", []) if item.get("id")]

    def search_behaviors(
        self,
        access_token: str,
        query: str,
        ad_account_id: str,
        limit: int = 10,
    ) -> List[Dict[str, Any]]:
        account = ad_account_id.replace("act_", "")
        params = {
            "q": query.strip(),
            "limit_type": "behaviors",
            "limit": limit,
        }
        try:
            data = self._graph_get(f"act_{account}/targetingsearch", access_token, params)
            items = data.get("data", [])
            if items:
                return [item for item in items if item.get("id")]
        except MetaApiError as exc:
            logger.warning("Ad account behavior search failed, falling back: %s", exc)

        params = {
            "type": "adTargetingCategory",
            "class": "behaviors",
        }
        data = self._graph_get("search", access_token, params)
        query_lower = query.strip().lower()
        matches = []
        for item in data.get("data", []):
            name = str(item.get("name", ""))
            if query_lower in name.lower():
                matches.append(item)
            if len(matches) >= limit:
                break
        return matches

    def _graph_get(
        self,
        path: str,
        access_token: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        query = dict(params or {})
        query["access_token"] = access_token
        url = f"{self.settings.meta_graph_base}/{path.lstrip('/')}"
        with httpx.Client(timeout=30.0) as client:
            response = client.get(url, params=query)
        try:
            body = response.json()
        except ValueError as exc:
            raise MetaApiError(
                f"Meta API returned non-JSON ({response.status_code}).",
                {"text": response.text},
            ) from exc
        if response.status_code >= 400 or "error" in body:
            error = body.get("error", {})
            raise MetaApiError(
                error.get("message", "Meta API request failed."),
                details=error,
            )
        return body
