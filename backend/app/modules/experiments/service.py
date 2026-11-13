"""experiments 模块业务入口。

事务提交与回滚在本层控制，路由层不直接操作会话。
"""

from __future__ import annotations

from sqlalchemy.orm import Session


class ExperimentService:
    def __init__(self, db: Session) -> None:
        self.db = db
