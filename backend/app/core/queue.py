"""队列连通性检查（issue #10）。

只用于就绪探针：broker 连不上时 ``POST /ai-reviews/jobs`` 必然失败，把实例摘出轮转是
编排层该看到的信号。代价是读路径（查报告、看进度）本来不碰 Redis 也会被一起摘掉——
如果哪天这个代价不能接受，做法是给探针分级，而不是在这里悄悄跳过。

分层规则禁止 ``core`` 引用 ``modules``，所以本文件只认 broker URL，不导入 ``app.worker``。
"""

from __future__ import annotations

import logging

from redis import from_url
from redis.exceptions import RedisError

from app.core.config import get_settings

logger = logging.getLogger("eelab.queue")

_TIMEOUT_S = 2.0


def check_broker() -> None:
    """broker 不可达时抛异常，由就绪探针统一转成 503。"""
    url = get_settings().celery_broker_url
    client = from_url(url, socket_connect_timeout=_TIMEOUT_S, socket_timeout=_TIMEOUT_S)
    try:
        client.ping()
    except RedisError:
        logger.warning("队列 broker 不可达", extra={"broker": _safe_url(url)}, exc_info=True)
        raise
    finally:
        client.close()


def _safe_url(url: str) -> str:
    """日志里不带密码。"""
    if "@" not in url:
        return url
    scheme, _, rest = url.partition("://")
    _, _, host = rest.rpartition("@")
    return f"{scheme}://***@{host}"
