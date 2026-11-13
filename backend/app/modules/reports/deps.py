"""reports 模块依赖装配点。

路由通过 ``get_report_service`` 注入 service；跨模块调用只走对方 service 公共接口。
"""

from __future__ import annotations

from app.api.deps import DbSession
from app.modules.reports.service import ReportService


def get_report_service(db: DbSession) -> ReportService:
    return ReportService(db)
