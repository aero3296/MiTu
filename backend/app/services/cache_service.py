from __future__ import annotations

import json
import logging
import time
from typing import Any

from app.config import (
    REDIS_DEFAULT_TTL_SECONDS,
    REDIS_ENABLED,
    REDIS_KEY_PREFIX,
    REDIS_URL,
)

try:
    import redis
except ImportError:  # pragma: no cover - 依赖未安装时优雅降级
    redis = None


logger = logging.getLogger(__name__)
REDIS_SOCKET_TIMEOUT_SECONDS = 1.5
REDIS_RETRY_COOLDOWN_SECONDS = 30.0

_redis_client: Any | None = None
_redis_unavailable_logged = False
_redis_retry_after: float = 0.0


def reset_redis_client_state() -> None:
    """重置 Redis 客户端缓存状态（便于单测隔离）。"""
    global _redis_client
    global _redis_unavailable_logged
    global _redis_retry_after
    _redis_client = None
    _redis_unavailable_logged = False
    _redis_retry_after = 0.0


def _mark_redis_unavailable(exc: Exception) -> None:
    """连接或读写失败时重置客户端并进入冷却期，避免连续阻塞。"""
    global _redis_client
    global _redis_unavailable_logged
    global _redis_retry_after
    _redis_client = None
    _redis_retry_after = time.monotonic() + REDIS_RETRY_COOLDOWN_SECONDS
    if not _redis_unavailable_logged:
        logger.warning("Redis 连接异常，将在 %.0f 秒后重试：%s", REDIS_RETRY_COOLDOWN_SECONDS, exc)
        _redis_unavailable_logged = True


def _build_key(key: str) -> str:
    """为缓存 key 添加统一前缀，避免不同项目之间冲突。"""
    return f"{REDIS_KEY_PREFIX}:{key}"


def _get_redis_client():
    """懒加载 Redis 客户端；不可用或冷却期中返回 None，冷却后自动重连。"""
    global _redis_client
    global _redis_unavailable_logged
    global _redis_retry_after

    if not REDIS_ENABLED:
        return None
    if redis is None:
        if not _redis_unavailable_logged:
            logger.warning("Redis 已启用，但当前环境未安装 redis 依赖，缓存功能将被跳过。")
            _redis_unavailable_logged = True
        return None
    if _redis_client is not None:
        return _redis_client
    if _redis_retry_after > 0 and time.monotonic() < _redis_retry_after:
        return None

    try:
        client = redis.Redis.from_url(
            REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
            socket_timeout=REDIS_SOCKET_TIMEOUT_SECONDS,
        )
        client.ping()
        _redis_client = client
        _redis_unavailable_logged = False
        _redis_retry_after = 0.0
        return _redis_client
    except Exception as exc:  # pragma: no cover - 连接问题时优雅降级
        _mark_redis_unavailable(exc)
        return None


def get_cached_json(key: str) -> Any | None:
    """读取 JSON 缓存；命中失败或 Redis 不可用时返回 None。"""
    client = _get_redis_client()
    if client is None:
        return None

    try:
        raw_value = client.get(_build_key(key))
        if raw_value is None:
            return None
        return json.loads(raw_value)
    except Exception as exc:  # pragma: no cover - 缓存失败不影响主流程
        logger.debug("读取 Redis 缓存失败：%s", exc)
        _mark_redis_unavailable(exc)
        return None


def set_cached_json(
    key: str,
    value: Any,
    expire_seconds: int | None = None,
) -> None:
    """写入 JSON 缓存；Redis 不可用时直接跳过。"""
    client = _get_redis_client()
    if client is None:
        return

    ttl = expire_seconds or REDIS_DEFAULT_TTL_SECONDS
    try:
        client.set(_build_key(key), json.dumps(value, ensure_ascii=False), ex=ttl)
    except Exception as exc:  # pragma: no cover - 缓存失败不影响主流程
        logger.debug("写入 Redis 缓存失败：%s", exc)
        _mark_redis_unavailable(exc)

