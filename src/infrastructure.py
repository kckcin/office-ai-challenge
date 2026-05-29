import logging
import time

from src.config import get_settings
from src.db.database import check_database, init_db
from src.services.cache import check_redis

logger = logging.getLogger(__name__)

MAX_RETRIES = 10
RETRY_SECONDS = 2


def _wait_for_postgres() -> None:
    for attempt in range(1, MAX_RETRIES + 1):
        if check_database():
            return
        logger.warning(
            "Postgres not ready (attempt %s/%s). Retrying in %ss...",
            attempt,
            MAX_RETRIES,
            RETRY_SECONDS,
        )
        time.sleep(RETRY_SECONDS)
    raise RuntimeError(
        "Cannot connect to Postgres at localhost:5432. "
        "Start it with: docker compose up -d postgres\n"
        "Then confirm ports show 0.0.0.0:5432->5432/tcp via: docker compose ps"
    )


def _wait_for_redis() -> None:
    settings = get_settings()
    for attempt in range(1, MAX_RETRIES + 1):
        if check_redis():
            return
        logger.warning(
            "Redis not ready (attempt %s/%s). Retrying in %ss...",
            attempt,
            MAX_RETRIES,
            RETRY_SECONDS,
        )
        time.sleep(RETRY_SECONDS)
    raise RuntimeError(
        f"Cannot connect to Redis at {settings.redis_url}. "
        "Start it with: docker compose up -d redis\n"
        "Or point REDIS_URL at an existing Redis on localhost:6379."
    )


def bootstrap() -> None:
    settings = get_settings()
    init_db()

    if settings.database_url.startswith("postgresql"):
        _wait_for_postgres()
        logger.info("Using Postgres at %s", settings.database_url.split("@")[-1])

    if settings.redis_url:
        _wait_for_redis()
        logger.info("Using Redis at %s", settings.redis_url)
