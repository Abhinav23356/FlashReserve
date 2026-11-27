"""Small Redis/RabbitMQ helpers. Redis failure is non-fatal; bookings use PostgreSQL."""

import json
from typing import Any

import structlog
from redis import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings

settings = get_settings()
logger = structlog.get_logger(__name__)
redis_client = Redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=0.25,
    socket_timeout=0.25,
)


def cached_json(key: str) -> Any | None:
    try:
        value = redis_client.get(key)
        return json.loads(value) if value else None
    except (RedisError, json.JSONDecodeError):
        logger.warning("cache_read_failed")
        return None


def cache_json(key: str, value: Any) -> None:
    try:
        redis_client.setex(key, settings.cache_ttl_seconds, json.dumps(value, default=str))
    except RedisError:
        logger.warning("cache_write_failed")


def clear_event_cache() -> None:
    try:
        keys = list(redis_client.scan_iter(match="events:*", count=100))
        if keys:
            redis_client.delete(*keys)
    except RedisError:
        logger.warning("cache_invalidation_failed")


def allow_request(bucket: str, client: str, limit: int, window_seconds: int = 60) -> tuple[bool, int, int]:
    """Fixed-window counter; failure is fail-open so Redis cannot break booking."""
    key = f"rate:{bucket}:{client}"
    try:
        count = redis_client.incr(key)
        if count == 1:
            redis_client.expire(key, window_seconds)
        return count <= limit, max(redis_client.ttl(key), 0), max(limit - count, 0)
    except RedisError:
        logger.warning("rate_limit_unavailable", bucket=bucket)
        return True, 0, limit
