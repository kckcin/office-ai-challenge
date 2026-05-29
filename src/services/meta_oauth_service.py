import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlencode

import httpx
from fastapi import HTTPException
from jose import JWTError, jwt

from src.config import get_settings
from src.models import MetaAdAccount, MetaConnectionStatus, MetaPage
from src.repositories.meta_repository import MetaRepository
from src.services.meta_client import MetaApiError

logger = logging.getLogger(__name__)


class MetaOAuthService:
    def __init__(self, repository: MetaRepository) -> None:
        self.repository = repository
        self.settings = get_settings()

    def build_login_url(self, owner: str) -> str:
        if not self.settings.meta_oauth_configured:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Meta OAuth is not configured on the server. "
                    "Add META_APP_SECRET to your .env file (from developers.facebook.com → "
                    "Your App → Settings → Basic → App secret), restart the API, then try again. "
                    f"App ID in use: {self.settings.meta_app_id}. "
                    f"Redirect URI: {self.settings.meta_redirect_uri}"
                ),
            )
        if (
            self.settings.meta_oauth_needs_https_tunnel
            and not self.settings.meta_oauth_allow_insecure_http
        ):
            raise HTTPException(
                status_code=503,
                detail=self.settings.meta_oauth_setup_hint(),
            )

        state = self._create_state(owner)
        params = {
            "client_id": self.settings.meta_app_id,
            "redirect_uri": self.settings.meta_redirect_uri,
            "scope": self.settings.meta_oauth_scopes,
            "state": state,
            "response_type": "code",
        }
        return f"https://www.facebook.com/{self.settings.meta_api_version}/dialog/oauth?{urlencode(params)}"

    def handle_callback(self, code: str, state: str, owner_fallback: str = "anonymous") -> str:
        username = self._verify_state(state) or owner_fallback
        short_token = self._exchange_code_for_token(code)
        long_token, expires_at = self._exchange_for_long_lived_token(short_token)
        profile = self._get_profile(long_token)

        self.repository.upsert_token(
            owner=username,
            meta_user_id=profile["id"],
            meta_user_name=profile.get("name", ""),
            access_token=long_token,
            token_expires_at=expires_at,
        )
        return username

    def get_status(self, owner: str) -> MetaConnectionStatus:
        row = self.repository.get_connection(owner)
        if not row:
            return MetaConnectionStatus(connected=False)
        ready = bool(row.ad_account_id and row.page_id)
        return MetaConnectionStatus(
            connected=True,
            meta_user_name=row.meta_user_name,
            ad_account_id=row.ad_account_id,
            ad_account_name=row.ad_account_name,
            page_id=row.page_id,
            page_name=row.page_name,
            ready_for_activation=ready,
        )

    def list_ad_accounts(self, owner: str) -> List[MetaAdAccount]:
        token = self._require_token(owner)
        data = self._graph_get(
            "me/adaccounts",
            token,
            params={"fields": "id,name,account_status,currency"},
        )
        accounts = []
        for item in data.get("data", []):
            accounts.append(
                MetaAdAccount(
                    id=item["id"].replace("act_", ""),
                    name=item.get("name", item["id"]),
                    account_status=item.get("account_status"),
                    currency=item.get("currency"),
                )
            )
        return accounts

    def list_pages(self, owner: str) -> List[MetaPage]:
        token = self._require_token(owner)
        data = self._graph_get(
            "me/accounts",
            token,
            params={"fields": "id,name"},
        )
        return [
            MetaPage(id=item["id"], name=item.get("name", item["id"]))
            for item in data.get("data", [])
        ]

    def select_account(
        self,
        owner: str,
        ad_account_id: str,
        page_id: str,
    ) -> MetaConnectionStatus:
        accounts = {account.id: account for account in self.list_ad_accounts(owner)}
        pages = {page.id: page for page in self.list_pages(owner)}

        normalized_account = ad_account_id.replace("act_", "")
        if normalized_account not in accounts:
            raise HTTPException(status_code=400, detail="Invalid ad account for this user.")
        if page_id not in pages:
            raise HTTPException(status_code=400, detail="Invalid page for this user.")

        self.repository.select_account(
            owner=owner,
            ad_account_id=normalized_account,
            ad_account_name=accounts[normalized_account].name,
            page_id=page_id,
            page_name=pages[page_id].name,
        )
        return self.get_status(owner)

    def disconnect(self, owner: str) -> None:
        self.repository.delete_connection(owner)

    def _require_token(self, owner: str) -> str:
        row = self.repository.get_connection(owner)
        if not row or not row.access_token:
            raise HTTPException(
                status_code=400,
                detail="Connect your Meta account first via /auth/meta/login-url.",
            )
        return row.access_token

    def _create_state(self, owner: str) -> str:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
        payload = {"sub": owner, "exp": expire, "type": "meta_oauth"}
        return jwt.encode(
            payload,
            self.settings.jwt_secret,
            algorithm=self.settings.jwt_algorithm,
        )

    def _verify_state(self, state: str) -> Optional[str]:
        try:
            payload = jwt.decode(
                state,
                self.settings.jwt_secret,
                algorithms=[self.settings.jwt_algorithm],
            )
            if payload.get("type") != "meta_oauth":
                raise HTTPException(status_code=400, detail="Invalid OAuth state.")
            return payload.get("sub")
        except JWTError as exc:
            raise HTTPException(status_code=400, detail="Invalid or expired OAuth state.") from exc

    def _exchange_code_for_token(self, code: str) -> str:
        params = {
            "client_id": self.settings.meta_app_id,
            "client_secret": self.settings.meta_app_secret_value,
            "redirect_uri": self.settings.meta_redirect_uri,
            "code": code,
        }
        data = self._http_get(f"{self.settings.meta_graph_base}/oauth/access_token", params)
        token = data.get("access_token")
        if not token:
            raise MetaApiError("No access token returned from Meta.", data)
        return token

    def _exchange_for_long_lived_token(
        self, short_lived_token: str
    ) -> Tuple[str, Optional[datetime]]:
        params = {
            "grant_type": "fb_exchange_token",
            "client_id": self.settings.meta_app_id,
            "client_secret": self.settings.meta_app_secret_value,
            "fb_exchange_token": short_lived_token,
        }
        data = self._http_get(f"{self.settings.meta_graph_base}/oauth/access_token", params)
        token = data.get("access_token")
        if not token:
            raise MetaApiError("Failed to obtain long-lived token.", data)
        expires_in = data.get("expires_in")
        expires_at = None
        if expires_in:
            expires_at = datetime.now(timezone.utc) + timedelta(seconds=int(expires_in))
        return token, expires_at

    def _get_profile(self, access_token: str) -> Dict[str, Any]:
        return self._graph_get("me", access_token, params={"fields": "id,name"})

    def _graph_get(
        self, path: str, access_token: str, params: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        query = dict(params or {})
        query["access_token"] = access_token
        return self._http_get(f"{self.settings.meta_graph_base}/{path.lstrip('/')}", query)

    def _http_get(self, url: str, params: Dict[str, Any]) -> Dict[str, Any]:
        with httpx.Client(timeout=60.0) as client:
            response = client.get(url, params=params)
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
