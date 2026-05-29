import os
from functools import lru_cache
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()


class Settings:
    app_env: str = os.getenv("APP_ENV", "development")
    public_base_url: str = os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8000")

    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./data/app.db")
    redis_url: Optional[str] = os.getenv("REDIS_URL")

    openai_api_key: Optional[str] = os.getenv("OPENAI_API_KEY")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_image_model: str = os.getenv("OPENAI_IMAGE_MODEL", "dall-e-3")

    auth_enabled: bool = os.getenv("AUTH_ENABLED", "true").lower() in {
        "1",
        "true",
        "yes",
    }
    api_key: Optional[str] = os.getenv("API_KEY")
    jwt_secret: str = os.getenv("JWT_SECRET", "dev-change-me")
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))
    auth_username: str = os.getenv("AUTH_USERNAME", "admin")
    auth_password: str = os.getenv("AUTH_PASSWORD", "admin")

    meta_app_id: str = os.getenv("META_APP_ID", "1000887096236243")
    meta_app_secret: Optional[str] = os.getenv("META_APP_SECRET")
    meta_redirect_uri: str = os.getenv(
        "META_REDIRECT_URI",
        f"{os.getenv('PUBLIC_BASE_URL', 'http://127.0.0.1:8000').rstrip('/')}/auth/meta/callback",
    )
    meta_oauth_allow_insecure_http: bool = os.getenv(
        "META_OAUTH_ALLOW_INSECURE_HTTP", "false"
    ).lower() in {"1", "true", "yes"}
    meta_oauth_scopes: str = os.getenv(
        "META_OAUTH_SCOPES",
        "ads_management,ads_read,business_management,pages_show_list,pages_read_engagement",
    )

    meta_access_token: Optional[str] = os.getenv("META_ACCESS_TOKEN")
    meta_ad_account_id: Optional[str] = os.getenv("META_AD_ACCOUNT_ID")
    meta_page_id: Optional[str] = os.getenv("META_PAGE_ID")
    meta_api_version: str = os.getenv("META_API_VERSION", "v21.0")
    meta_destination_url: str = os.getenv(
        "META_DESTINATION_URL", "https://www.example.com"
    )
    meta_image_url: Optional[str] = os.getenv("META_IMAGE_URL")
    meta_campaign_status: str = os.getenv("META_CAMPAIGN_STATUS", "PAUSED")

    media_dir: Path = Path(os.getenv("MEDIA_DIR", "./data/media"))
    static_dir: Path = Path(os.getenv("STATIC_DIR", "./static"))

    @property
    def meta_graph_base(self) -> str:
        return f"https://graph.facebook.com/{self.meta_api_version}"

    @property
    def meta_app_secret_value(self) -> Optional[str]:
        secret = (self.meta_app_secret or "").strip()
        return secret or None

    @property
    def meta_oauth_configured(self) -> bool:
        return bool(self.meta_app_id and self.meta_app_secret_value)

    @property
    def meta_oauth_redirect_is_https(self) -> bool:
        return self.meta_redirect_uri.lower().startswith("https://")

    @property
    def meta_oauth_needs_https_tunnel(self) -> bool:
        return not self.meta_oauth_redirect_is_https

    def meta_oauth_setup_hint(self) -> str:
        if not self.meta_oauth_configured:
            return (
                "Set META_APP_SECRET in .env (Meta Developer Console → App "
                f"{self.meta_app_id} → Settings → Basic), then restart uvicorn."
            )
        if self.meta_oauth_needs_https_tunnel and not self.meta_oauth_allow_insecure_http:
            return (
                "Meta requires HTTPS for Facebook Login. Run: ./scripts/ngrok-meta-oauth.sh "
                "(or ngrok http 8000), then set PUBLIC_BASE_URL and META_REDIRECT_URI to your "
                "https://….ngrok-free.app URLs in .env, add that redirect URI in Meta Developer "
                "Console → Facebook Login → Settings, restart uvicorn, and open the app via the "
                "HTTPS URL (not http://127.0.0.1)."
            )
        return "Meta OAuth is configured. Open this app via your HTTPS URL, then Connect Meta."

    @property
    def meta_configured(self) -> bool:
        return bool(
            self.meta_access_token
            and self.meta_ad_account_id
            and self.meta_page_id
        )

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def ad_account_path(self) -> str:
        account_id = (self.meta_ad_account_id or "").strip()
        if account_id.startswith("act_"):
            return account_id
        return f"act_{account_id}"

    def absolute_url(self, path: str) -> str:
        if path.startswith("http://") or path.startswith("https://"):
            return path
        base = self.public_base_url.rstrip("/")
        return f"{base}/{path.lstrip('/')}"


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.media_dir.mkdir(parents=True, exist_ok=True)
    Path("./data").mkdir(parents=True, exist_ok=True)
    return settings
