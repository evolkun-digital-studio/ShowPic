"""Redis helpers: cache, rate limits, and the shoot-status pub/sub channel feeding SSE."""

import json
import time

import redis
import redis.asyncio as aioredis

from app.core.config import settings
from app.core.errors import AppError

async_redis = aioredis.from_url(settings.redis_url, decode_responses=True)
sync_redis = redis.from_url(settings.redis_url, decode_responses=True)
SIGNALS = "security:signals"


def shoot_channel(shoot_id) -> str:
    return f"shoot:{shoot_id}"


def publish_shoot_event(shoot_id, event: dict) -> None:
    """Called from workers (sync). Never let a Redis hiccup fail a job."""
    try:
        sync_redis.publish(shoot_channel(shoot_id), json.dumps(event, default=str))
    except redis.RedisError:
        pass


async def rate_limit(key: str, limit: int, window_seconds: int = 60) -> None:
    """Fixed-window counter per key. Raises 429 when exceeded."""
    bucket = f"rl:{key}:{int(time.time() // window_seconds)}"
    count = await async_redis.incr(bucket)
    if count == 1:
        await async_redis.expire(bucket, window_seconds)
    if count == limit + 1:  # once per window: the worker turns it into a security event (app.security.jobs)
        await async_redis.lpush(SIGNALS, json.dumps({"key": key, "limit": limit, "at": int(time.time())}))
        await async_redis.ltrim(SIGNALS, 0, 999)
    if count > limit:
        raise AppError("rate_limited", "Too many requests, slow down", 429, {"limit": limit})
