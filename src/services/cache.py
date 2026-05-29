import json
import logging
from typing import Any, Optional

from src.config import get_settings

logger = logging.getLogger(__name__)

_redis_client = None
_redis_unavailable = False


def get_redis():
    global _redis_client, _redis_unavailable

    if _redis_unavailable:
        return None
    if _redis_client is not None:
        return _redis_client

    settings = get_settings()
    if not settings.redis_url:
        return None

    try:
        import redis

        client = redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=3,
            socket_timeout=3,
        )
        client.ping()
        _redis_client = client
        logger.info("Redis connected (%s)", settings.redis_url)
        return _redis_client
    except Exception as exc:
        _redis_unavailable = True
        logger.error(
            "Redis unavailable (%s). Start Redis: docker compose up -d redis",
            exc,
        )
        return None


def check_redis() -> bool:
    settings = get_settings()
    if not settings.redis_url:
        return False
    client = get_redis()
    if not client:
        return False
    try:
        client.ping()
        return True
    except Exception:
        return False


class CacheService:
    TTL_SECONDS = 3600

    def get_json(self, key: str) -> Optional[Any]:
        client = get_redis()
        if not client:
            return None
        try:
            raw = client.get(key)
            if not raw:
                return None
            return json.loads(raw)
        except Exception as exc:
            logger.debug("Redis get failed for %s: %s", key, exc)
            return None

    def set_json(self, key: str, value: Any) -> None:
        client = get_redis()
        if not client:
            return
        try:
            client.setex(key, self.TTL_SECONDS, json.dumps(value, default=str))
        except Exception as exc:
            logger.debug("Redis set failed for %s: %s", key, exc)

    def delete(self, key: str) -> None:
        client = get_redis()
        if not client:
            return
        try:
            client.delete(key)
        except Exception as exc:
            logger.debug("Redis delete failed for %s: %s", key, exc)
