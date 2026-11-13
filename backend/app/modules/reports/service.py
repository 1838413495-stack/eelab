"""reports 模块业务入口。

事务提交与回滚在本层控制，路由层不直接操作会话。

报告状态机与提交/退回流程由 #9 定稿；本文件目前只有 #10 批量评阅需要的只读接缝，
放在这里是为了守住"跨模块只走对方 service 公共接口"的边界（docs/backend-architecture.md §5）
——ai_review 不导入本模块的表模型。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.reports.models import Report, ReportStatus


@dataclass(frozen=True, slots=True)
class ReviewableReport:
    """一次评阅受理需要的最小报告信息，版本在取出时就已钉死。

    ``version`` 取 ``submitted_version``：批量评阅针对的是"提交的那一版"，任务跑完后学生又交了
    新版，旧任务的结果仍应能解释它评的是哪一版。
    """

    report_id: int
    experiment_id: int
    student_id: int
    version: int


class ReportService:
    def __init__(self, db: Session) -> None:
        self.db = db

    def reviewable(self, report_ids: Sequence[int]) -> tuple[ReviewableReport, ...]:
        """按 ID 批量取可评阅报告快照；**不存在的与没提交过的直接缺席**，由调用方决定怎么报缺失。

        门槛用 ``submitted_version`` 而不是 ``status`` 白名单：报告状态机的取值由 #9 定稿，
        在这里硬列一份允许状态必然与之漂移，而"提交过才有内容可评"这条两边都不会变。
        """
        if not report_ids:
            return ()
        rows = self.db.scalars(
            select(Report)
            .where(
                Report.id.in_(list(report_ids)),
                Report.submitted_version.is_not(None),
                Report.status != ReportStatus.WITHDRAWN,
            )
            .order_by(Report.id)
        ).all()
        return tuple(
            ReviewableReport(
                report_id=row.id,
                experiment_id=row.experiment_id,
                student_id=row.student_id,
                version=row.submitted_version
                if row.submitted_version is not None
                else row.latest_version,
            )
            for row in rows
        )
