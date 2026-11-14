"""reports 模块业务入口：状态机内核、编写与提交、导入、异常视图（issue #9）。

事务提交与回滚在本层控制，路由层不直接操作会话。五个决定值得先知道：

- **状态推进只在 service 里发生，队列侧一律条件更新**。``SUBMITTED → PARSING →
  AWAITING_REVIEW`` 由 Worker 推进，``acks_late`` 造成的重复投递必须撞不上已经推进过的行
  （沿用 #10 的口径）。
- **异常是标记，不是状态**。"重复提交""解析失败"进 ``report_anomalies``，状态机保持线性，
  否则流转表乘一倍，教师筛选反而更难写。"未提交"连标记都没有——它能由名单与状态现算，
  复制成第二份账迟早对不上。
- **版本只增不减**。回滚写一条 ``ROLLBACK`` 版本而不是删历史；提交快照与草稿分成两行，
  因此"提交那一刻学生看到的正文"永远可以回放（验收项：状态流转全程可追溯）。
- **审计只记有教学含义的跃迁**。自动保存不写 ``operation_logs``：编辑器每隔几秒存一次，
  审计会被淹掉，而草稿的证据本来就在版本行的时间戳上。
- **导入不看提交窗口**。补录历史报告正是它的用途；原始时间戳由条目带入，账号与版本链不变。

跨模块只走对方 service 的公共接口（docs/backend-architecture.md §5）：实验任务的窗口与生效
模板问 ``ExperimentService``，班级名单问 ``TeachingService``，账号问 ``UserService``，文件可
读性问 ``FileService``。
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, cast

from sqlalchemy import Select, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import VALIDATION_STATUS, AppError, ErrorCode
from app.core.security import ROLE_STUDENT, CurrentUser, forbidden
from app.core.storage import StorageClient
from app.db.audit import OperationLog, record_operation
from app.db.types import utc_now
from app.modules.experiments.service import ExperimentService, SectionSpec
from app.modules.files.service import FileService
from app.modules.reports import parsing
from app.modules.reports.errors import (
    ImportItemFailure,
    ParseFailure,
    already_submitted,
    anomaly_not_found,
    content_empty,
    deadline_passed,
    experiment_not_open,
    idempotency_conflict,
    import_batch_not_found,
    import_failed,
    import_limit_exceeded,
    report_not_found,
    state_invalid,
    template_missing,
    version_not_found,
)
from app.modules.reports.models import (
    AnomalyStatus,
    ImportItemOutcome,
    Report,
    ReportAnomaly,
    ReportAnomalyKind,
    ReportImportBatch,
    ReportImportItem,
    ReportSource,
    ReportStatus,
    ReportSubmission,
    ReportVersion,
    VersionKind,
)
from app.modules.reports.parsing import ParseOutcome
from app.modules.teaching.service import TeachingService
from app.modules.users.service import UserService

#: 投递给 Worker 的任务名，与 ``app.worker.TASK_QUEUES`` 的路由键必须逐字一致。
TASK_PROCESS_SUBMISSION = "reports.process_submission"

#: 学生可以改正文的状态。撤回态留在里面：撤回的意义是"我还要改"，不是"这份作废"。
EDITABLE_STATES = frozenset({ReportStatus.DRAFT, ReportStatus.RETURNED, ReportStatus.WITHDRAWN})

#: 已经交出去的状态；第二次提交给"先撤回"的口径而不是泛泛的状态冲突（spec 冻结的提示文案）。
ALREADY_SUBMITTED_STATES = frozenset(
    {
        ReportStatus.SUBMITTED,
        ReportStatus.PARSING,
        ReportStatus.AWAITING_REVIEW,
        ReportStatus.CONFIRMED,
        ReportStatus.PUBLISHED,
    }
)

#: 状态机的业务边（docs/api-conventions.md 第 13 节）。队列侧的 SUBMITTED → PARSING →
#: AWAITING_REVIEW 不在这里，那是领取条件与条件更新负责的，不是调用方能请求的跳转。
TRANSITIONS: dict[ReportStatus, frozenset[ReportStatus]] = {
    ReportStatus.DRAFT: frozenset({ReportStatus.SUBMITTED, ReportStatus.WITHDRAWN}),
    ReportStatus.SUBMITTED: frozenset({ReportStatus.RETURNED}),
    ReportStatus.PARSING: frozenset(),
    ReportStatus.AWAITING_REVIEW: frozenset(
        {ReportStatus.CONFIRMED, ReportStatus.RETURNED, ReportStatus.SUBMITTED}
    ),
    ReportStatus.CONFIRMED: frozenset({ReportStatus.PUBLISHED}),
    ReportStatus.RETURNED: frozenset({ReportStatus.SUBMITTED, ReportStatus.WITHDRAWN}),
    ReportStatus.PUBLISHED: frozenset(),
    ReportStatus.WITHDRAWN: frozenset({ReportStatus.SUBMITTED}),
}

#: 边界规则不允许导入 files 的 models，因此文件类别按字符串值比对（``FileCategory`` 是 StrEnum）。
REPORT_FILE_CATEGORY = "REPORT"

#: ``operation_logs`` 的 target_type 与动作前缀，读轨迹时按它筛。
AUDIT_TARGET_TYPE = "report"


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


@dataclass(frozen=True, slots=True)
class DraftOutcome:
    """一次自动保存的结果。

    ``coalesced`` 表示原地更新了已有草稿版本而不是新增一行，前端据此决定要不要把这条正文
    追加进本地版本列表，从而少一次回读。
    """

    report: Report
    version: int
    coalesced: bool
    saved_at: datetime


@dataclass(frozen=True, slots=True)
class ImportItem:
    """一条导入请求：学号 + 已上传文件的 ID + 原始提交时间（历史报告保留它）。"""

    student_no: str
    file_id: int
    submitted_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FailedItem:
    student_no: str
    file_id: int
    error_code: str
    reason: str


@dataclass(slots=True)
class ImportOutcome:
    """批次结果；``replayed`` 告诉调用方这次是幂等回放还是真的导入了。"""

    batch: ReportImportBatch
    created: int
    failed_items: list[FailedItem] = field(default_factory=list)
    replayed: bool = False


@dataclass(frozen=True, slots=True)
class RosterGap:
    """ "未提交"视图的一行：名单里有，但没有有效的提交。"""

    student_id: int
    name: str
    student_no: str | None
    report_id: int | None
    report_status: str | None


@dataclass(frozen=True, slots=True)
class ParseClaim:
    """队列领取成功时交给解析器的上下文，正文与原件都按提交那一刻的版本取好了。"""

    report_id: int
    version: int
    source: ReportSource
    template_id: int
    content: dict[str, object]
    file_id: int | None
    attempts: int


@dataclass(frozen=True, slots=True)
class ReportStepSnapshot:
    """评阅流水线各阶段按版本取数的只读快照，避免跨模块导入 reports.models。"""

    report_id: int
    version: int
    source: str
    template_id: int
    content: dict[str, object]
    file_id: int | None


def _rowcount(result: Any) -> int:
    """Core 批量更新的影响行数（``Session.execute`` 的静态类型不带 rowcount，这里收窄一次）。"""
    return int(cast("CursorResult[Any]", result).rowcount or 0)


def _content_hash(content: object) -> str:
    return hashlib.sha256(
        json.dumps(content, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def _default_storage() -> StorageClient:
    """没注入存储客户端时的兜底构造。

    #8 的客户端构造时不发请求、不校验凭据，因此这里构造它不会让"实例化报告 service"变成
    一次网络依赖；真要用到凭据时仍按 #8 的口径报 503。
    """
    from app.core.storage import S3Storage

    return S3Storage.from_settings(get_settings())


class ReportService:
    def __init__(self, db: Session, storage: StorageClient | None = None) -> None:
        self.db = db
        self.settings: Settings = get_settings()
        self._storage = storage

    def experiment_has_reports(self, experiment_id: int) -> bool:
        """供 experiments 删除前检查是否已有报告引用。"""
        count = self.db.scalar(
            select(func.count(Report.id)).where(Report.experiment_id == experiment_id)
        )
        return bool(count and count > 0)

    # ------------------------------------------------------------------ 只读接缝（#10 依赖）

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

    # ------------------------------------------------------------------ 读

    def get_visible(self, *, actor: CurrentUser, report_id: int) -> Report:
        report = self.db.get(Report, report_id)
        if report is None:
            raise report_not_found(report_id)
        self._assert_readable(actor, report)
        return report

    def _assert_readable(self, actor: CurrentUser, report: Report) -> None:
        """可见范围：学生只看自己的，教师看班级名单内的，管理员不设条件。

        已撤回的报告对教师不可见（spec §数据范围"撤回的不可访问"），但它确实**存在**，所以这里
        是 403 而不是 404：教师名单里本来就有这个学生，把 403 说成 404 只会让人以为报告丢了。
        """
        if actor.is_admin:
            return
        if actor.role == ROLE_STUDENT:
            if report.student_id != actor.user_id:
                raise forbidden({"report_id": report.id})
            return
        if report.status == ReportStatus.WITHDRAWN:
            raise forbidden({"report_id": report.id, "status": ReportStatus.WITHDRAWN.value})
        if report.student_id not in self._teacher_member_ids(actor):
            raise forbidden({"report_id": report.id})

    def _teacher_member_ids(self, actor: CurrentUser) -> frozenset[int]:
        return frozenset(TeachingService(self.db).member_ids_in_classes(actor.class_ids))

    def list_visible(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int | None = None,
        status: ReportStatus | None = None,
        source: ReportSource | None = None,
        has_anomaly: bool | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Report], int]:
        stmt: Select[Any] = select(Report)
        if experiment_id is not None:
            stmt = stmt.where(Report.experiment_id == experiment_id)
        if status is not None:
            stmt = stmt.where(Report.status == status)
        if source is not None:
            stmt = stmt.where(Report.source == source)
        if has_anomaly is not None:
            open_anomaly = (
                select(ReportAnomaly.report_id)
                .where(ReportAnomaly.status == AnomalyStatus.OPEN)
                .correlate(Report)
                .exists()
            )
            stmt = stmt.where(open_anomaly if has_anomaly else ~open_anomaly)
        stmt = self._apply_scope(actor, stmt)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = self.db.scalars(
            stmt.order_by(Report.id.desc()).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return list(rows), total

    def _apply_scope(self, actor: CurrentUser, stmt: Select[Any]) -> Select[Any]:
        """把可见范围写进 WHERE 而不是查完再过滤：后者会让 ``total`` 说谎（#6 的口径）。"""
        if actor.is_admin:
            return stmt
        if actor.role == ROLE_STUDENT:
            return stmt.where(Report.student_id == actor.user_id)
        return stmt.where(
            Report.student_id.in_(self._teacher_member_ids(actor)),
            Report.status != ReportStatus.WITHDRAWN,
        )

    def versions(
        self, *, actor: CurrentUser, report_id: int, page: int = 1, page_size: int = 20
    ) -> tuple[list[ReportVersion], int]:
        report = self.get_visible(actor=actor, report_id=report_id)
        stmt = select(ReportVersion).where(ReportVersion.report_id == report.id)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = self.db.scalars(
            stmt.order_by(ReportVersion.version.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    def version_detail(self, *, actor: CurrentUser, report_id: int, version: int) -> ReportVersion:
        report = self.get_visible(actor=actor, report_id=report_id)
        row = self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report.id, ReportVersion.version == version
            )
        )
        if row is None:
            raise version_not_found(report_id, version)
        return row

    def open_anomalies(self, report_id: int) -> list[ReportAnomaly]:
        """详情的未处理异常。单列一个入口：列表页不展开它，详情页与提交响应都要用。"""
        return list(
            self.db.scalars(
                select(ReportAnomaly)
                .where(
                    ReportAnomaly.report_id == report_id,
                    ReportAnomaly.status == AnomalyStatus.OPEN,
                )
                .order_by(ReportAnomaly.id)
            ).all()
        )

    def detail(
        self, *, actor: CurrentUser, report_id: int
    ) -> tuple[Report, ReportVersion | None, list[ReportAnomaly]]:
        """详情视图的三块料：报告行、最新一版的正文、未处理异常。

        凑齐的工作放在这里而不是路由：正文取自哪一版跟着 ``latest_version`` 走，
        这条规则被 #16 的复核视图复用一次，写两处就会分叉。
        """
        report = self.get_visible(actor=actor, report_id=report_id)
        return report, self._latest_version(report), self.open_anomalies(report.id)

    def list_anomalies(
        self,
        *,
        actor: CurrentUser,
        report_id: int | None = None,
        experiment_id: int | None = None,
        kind: ReportAnomalyKind | None = None,
        status: AnomalyStatus | None = AnomalyStatus.OPEN,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[ReportAnomaly], int]:
        """管理台的异常队列。默认只看 ``OPEN``——处理完的记录属于追溯，不属于待办。

        路由不用这个缺省：URL 里表达不出"传 null"，``GET /reports/anomalies`` 省略 ``status``
        时显式传 ``None`` 看全部历史，待办由前端传 ``status=OPEN`` 要。
        """
        stmt: Select[Any] = select(ReportAnomaly).join(Report, Report.id == ReportAnomaly.report_id)
        stmt = self._apply_scope(actor, stmt)
        if status is not None:
            stmt = stmt.where(ReportAnomaly.status == status)
        if kind is not None:
            stmt = stmt.where(ReportAnomaly.kind == kind)
        if report_id is not None:
            stmt = stmt.where(ReportAnomaly.report_id == report_id)
        if experiment_id is not None:
            stmt = stmt.where(Report.experiment_id == experiment_id)
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = self.db.scalars(
            stmt.order_by(ReportAnomaly.created_at.desc(), ReportAnomaly.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    def events(
        self, *, actor: CurrentUser, report_id: int, page: int = 1, page_size: int = 20
    ) -> tuple[list[OperationLog], int]:
        """一份报告的流转轨迹（验收项"状态流转全程可追溯"的读侧）。

        取 ``operation_logs`` 里 ``target_type='report'`` 的行：状态与版本是事实本体，审计行
        回答"谁在什么时候做了什么"，两者互补，缺一个都解释不了争议。
        """
        report = self.get_visible(actor=actor, report_id=report_id)
        stmt = select(OperationLog).where(
            OperationLog.target_type == AUDIT_TARGET_TYPE, OperationLog.target_id == report.id
        )
        total = int(self.db.scalar(select(func.count()).select_from(stmt.subquery())) or 0)
        rows = self.db.scalars(
            stmt.order_by(OperationLog.created_at.desc(), OperationLog.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).all()
        return list(rows), total

    # ------------------------------------------------------------------ 编写

    def create(self, *, actor: CurrentUser, experiment_id: int, title: str | None) -> Report:
        """开一份报告。一人一实验一份，重复调用返回已有的那一份而不是报错。

        生效模板此刻必须存在：报告的结构以模板为依据，``reports.template_id`` 因此是非空列，
        并钉在报告行上——之后模板再怎么改版，这份报告的结构解释都停留在写它时用的那份。
        """
        context = ExperimentService(self.db).submission_context(experiment_id)
        if context is None:
            raise AppError(ErrorCode.NOT_FOUND, "实验任务不存在", status_code=404)
        if actor.role != ROLE_STUDENT:
            raise forbidden({"experiment_id": experiment_id, "required": [ROLE_STUDENT]})
        if actor.user_id not in self._class_students(context.class_ids):
            raise forbidden({"experiment_id": experiment_id})
        if context.template_id is None:
            raise template_missing(experiment_id)

        found = self._by_experiment_student(experiment_id, actor.user_id)
        if found is not None:
            return found

        report = Report(
            experiment_id=experiment_id,
            student_id=actor.user_id,
            template_id=context.template_id,
            title=(title or "").strip() or context.title,
            status=ReportStatus.DRAFT,
            source=ReportSource.ONLINE,
            latest_version=0,
            updated_by=actor.user_id,
        )
        self.db.add(report)
        try:
            self.db.flush()
        except IntegrityError:
            # 同一学生同时开两份：唯一索引挡住后到的那一个，先到者就是正确答案。
            self.db.rollback()
            raced = self._by_experiment_student(experiment_id, actor.user_id)
            if raced is None:
                raise
            return raced
        record_operation(
            self.db,
            action="report.create",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"experiment_id": experiment_id, "template_id": report.template_id},
        )
        self.db.commit()
        return report

    def _by_experiment_student(self, experiment_id: int, student_id: int) -> Report | None:
        return self.db.scalar(
            select(Report).where(
                Report.experiment_id == experiment_id, Report.student_id == student_id
            )
        )

    def save_draft(
        self, *, actor: CurrentUser, report_id: int, content: dict[str, object]
    ) -> DraftOutcome:
        """自动保存。

        两个时间参数各管一件事：``report_draft_min_interval_s`` 之内第二次保存直接 429，让
        编辑器拿到确定性的退避信号而不是排队；``report_draft_snapshot_interval_s`` 窗口内的
        连续保存**原地更新同一个草稿版本**，超窗才切新版本，所以一次两小时的编写只留几行
        草稿历史而不是几千行。

        不写审计行：自动保存是编辑器行为而不是教学事件，证据在版本行的时间戳上。
        """
        report = self._load_editable(actor=actor, report_id=report_id, action="draft")
        current = self._latest_version(report)
        now = utc_now()
        if current is not None:
            self._assert_save_interval(report=report, saved_at=current.updated_at, now=now)

        raw = json.dumps(content, ensure_ascii=False, default=str)
        size = len(raw.encode())
        if size > self.settings.report_content_max_bytes:
            raise AppError(
                ErrorCode.VALIDATION_ERROR,
                "报告正文超过长度上限",
                status_code=VALIDATION_STATUS,
                details={
                    "fields": [
                        {
                            # 与 422 的字段定位口径一致（规范第 3 节），前端才能用同一套红线渲染。
                            "field": "body.content",
                            "message": f"序列化后 {size} 字节，"
                            f"上限 {self.settings.report_content_max_bytes} 字节",
                            "type": "content_too_large",
                        }
                    ]
                },
            )
        digest = _content_hash(content)

        within_window = (
            current is not None
            and current.kind == VersionKind.DRAFT
            and (now - current.updated_at).total_seconds()
            < self.settings.report_draft_snapshot_interval_s
        )
        if current is not None and within_window:
            # 原地更新：正文变了就换内容与摘要，没变也只把"最近一次保存"往前推，
            # 限流与窗口判定读的都是这一个时间戳。
            current.content = content
            current.content_hash = digest
            current.updated_at = now
            version = current.version
            coalesced = True
        else:
            version = self._next_version(report)
            self.db.add(
                ReportVersion(
                    report_id=report.id,
                    version=version,
                    kind=VersionKind.DRAFT,
                    content=content,
                    content_hash=digest,
                    created_by=actor.user_id,
                    updated_at=now,
                )
            )
            coalesced = False

        report.updated_by = actor.user_id
        report.updated_at = now
        self.db.commit()
        return DraftOutcome(report=report, version=version, coalesced=coalesced, saved_at=now)

    def _assert_save_interval(self, *, report: Report, saved_at: datetime, now: datetime) -> None:
        """限流判定放在内容校验之前：抖动请求连正文都不该解析。"""
        elapsed = (now - saved_at).total_seconds()
        min_interval = self.settings.report_draft_min_interval_s
        if elapsed < min_interval:
            retry_after = max(1, int(min_interval - elapsed) + 1)
            raise AppError(
                ErrorCode.RATE_LIMITED,
                "自动保存过于频繁",
                details={"report_id": report.id, "retry_after": retry_after},
                headers={"Retry-After": str(retry_after)},
            )

    def _load_editable(self, *, actor: CurrentUser, report_id: int, action: str) -> Report:
        """学生自己的、且处在可编辑状态的那份报告。"""
        report = self._load_own(actor=actor, report_id=report_id)
        if report.status not in EDITABLE_STATES:
            raise state_invalid(report_id, str(report.status), action)
        return report

    def _load_own(self, *, actor: CurrentUser, report_id: int) -> Report:
        """可见性与归属的复检；状态闸由具体动作自己给，不在这里一刀切。"""
        report = self.get_visible(actor=actor, report_id=report_id)
        if not actor.is_admin and report.student_id != actor.user_id:
            raise forbidden({"report_id": report_id})
        return report

    # ------------------------------------------------------------------ 提交与撤回

    def submit(
        self,
        *,
        actor: CurrentUser,
        report_id: int,
        idempotency_key: str | None = None,
    ) -> Report:
        """提交当前草稿：产生一条不可变的提交快照，进入解析队列。

        幂等口径与 #10 一致——同一个键加同一个人等于回放第一次的结果，同一个键被别人用过
        是 409。网络重试因此不会交上两份。

        截止只约束在线提交这一侧。教师退回之后再交不算迟交：退回本身就是教师给的修改机会，
        拿截止把这条路堵死，学生会得到一个谁也完不成的状态。

        状态闸在这里而不是 ``_load_editable`` 里：``EDITABLE_STATES`` 与
        ``ALREADY_SUBMITTED_STATES`` 合起来覆盖全部取值，重复提交因此能得到契约冻结的那句
        "先撤回"，而不是泛泛的状态冲突。
        """
        report = self._load_own(actor=actor, report_id=report_id)
        replay = self._replay_submission(idempotency_key, actor=actor)
        if replay is not None:
            return replay

        self._assert_submittable(report)
        draft = self._latest_version(report)
        if draft is None or not self._has_text(draft.content):
            raise content_empty(report_id)

        duplicate = self._is_duplicate(report, draft.content)
        version = self._next_version(report)
        now = utc_now()
        self.db.add(
            ReportVersion(
                report_id=report.id,
                version=version,
                kind=VersionKind.SUBMISSION,
                content=draft.content,
                content_hash=draft.content_hash or _content_hash(draft.content),
                created_by=actor.user_id,
                updated_at=now,
            )
        )
        report.status = ReportStatus.SUBMITTED
        report.submitted_at = now
        report.submitted_version = version
        report.parse_attempts = 0
        report.updated_by = actor.user_id
        report.updated_at = now
        self.db.add(
            ReportSubmission(
                report_id=report.id,
                version=version,
                idempotency_key=idempotency_key,
                submitted_at=now,
                submitted_by=actor.user_id,
            )
        )
        if duplicate:
            self._open_anomaly(
                report_id=report.id,
                kind=ReportAnomalyKind.DUPLICATE_SUBMISSION,
                error_code=None,
                note=self._duplicate_note(report, now),
            )
        record_operation(
            self.db,
            action="report.submit",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={
                "version": version,
                "experiment_id": report.experiment_id,
                "duplicate": duplicate,
                "idempotency_key": idempotency_key,
            },
        )
        try:
            self.db.commit()
        except IntegrityError:
            # 并发提交同一个幂等键：唯一索引挡住后到的那一个，先到者就是正确结果。
            self.db.rollback()
            if idempotency_key is None:
                raise
            raced = self._submission_by_key(idempotency_key)
            if raced is None:
                raise
            if raced.submitted_by != actor.user_id:
                raise idempotency_conflict(idempotency_key) from None
            return self.get_visible(actor=actor, report_id=raced.report_id)

        self._send(TASK_PROCESS_SUBMISSION, report.id)
        return report

    def _replay_submission(
        self, idempotency_key: str | None, *, actor: CurrentUser
    ) -> Report | None:
        if not idempotency_key:
            return None
        existing = self._submission_by_key(idempotency_key)
        if existing is None:
            return None
        if existing.submitted_by != actor.user_id:
            raise idempotency_conflict(idempotency_key)
        return self.get_visible(actor=actor, report_id=existing.report_id)

    def _submission_by_key(self, key: str) -> ReportSubmission | None:
        return self.db.scalar(
            select(ReportSubmission).where(ReportSubmission.idempotency_key == key)
        )

    def _assert_submittable(self, report: Report) -> None:
        if report.status in ALREADY_SUBMITTED_STATES:
            raise already_submitted(
                report.id, str(report.status), report.submitted_at or report.updated_at
            )
        # 两个集合今天正好互补，这行是让它们在将来新增状态时仍然互补：宁可给一个泛泛的 409，
        # 也不要让一个新状态不知不觉变成"可以直接提交"。
        if report.status not in EDITABLE_STATES:
            raise state_invalid(report.id, str(report.status), "submit")
        context = ExperimentService(self.db).submission_context(report.experiment_id)
        if context is None:
            raise AppError(ErrorCode.NOT_FOUND, "实验任务不存在", status_code=404)
        if context.status != "PUBLISHED":
            raise experiment_not_open(report.experiment_id, context.status)
        # 教师退回的报告不受截止约束：退回即约定的修改窗口，理由见 submit。
        past_due = context.due_at is not None and utc_now() > context.due_at
        if past_due and report.status != ReportStatus.RETURNED:
            raise deadline_passed(report.experiment_id, context.due_at)

    def _is_duplicate(self, report: Report, content: dict[str, object]) -> bool:
        """重复提交判据（spec §3：时间过近或内容高度相似）。

        只与**上一次提交**比：与更早的版本比相似度没有教学意义——学生本来就可能改回几周前的写法。
        """
        previous = report.submitted_version
        if previous is None or report.submitted_at is None:
            return False
        gap = (utc_now() - report.submitted_at).total_seconds()
        if gap < self.settings.report_duplicate_window_s:
            return True
        last = self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report.id, ReportVersion.version == previous
            )
        )
        if last is None:
            return False
        return (
            parsing.similarity(last.content, content) >= self.settings.report_duplicate_similarity
        )

    def _duplicate_note(self, report: Report, now: datetime) -> str:
        gap = (now - report.submitted_at).total_seconds() if report.submitted_at else None
        return (
            f"距上次提交 {round(gap, 1) if gap is not None else '未知'} 秒，"
            f"或正文相似度不低于 {self.settings.report_duplicate_similarity}"
        )

    def withdraw(self, *, actor: CurrentUser, report_id: int) -> Report:
        """撤回。

        只允许从"还没交出去"和"教师退回"两个状态走：已提交的报告进了管线，撤回会让正在算它
        的 Worker 与已经生成的评阅结果失去归属。要改已提交的报告，先让教师退回。

        ``submitted_at`` / ``submitted_version`` 与版本链都不动——撤回的意义是"这次不作数"，
        不是"没发生过"。
        """
        report = self._load_editable(actor=actor, report_id=report_id, action="withdraw")
        if report.status == ReportStatus.WITHDRAWN:
            return report
        report.status = ReportStatus.WITHDRAWN
        report.updated_by = actor.user_id
        report.updated_at = utc_now()
        record_operation(
            self.db,
            action="report.withdraw",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"version": report.latest_version},
        )
        self.db.commit()
        return report

    def rollback(self, *, actor: CurrentUser, report_id: int, to_version: int) -> Report:
        """回到旧版本继续改：复制正文成一条新的 ``ROLLBACK`` 版本，历史一行都不删。"""
        report = self._load_editable(actor=actor, report_id=report_id, action="rollback")
        source = self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report.id, ReportVersion.version == to_version
            )
        )
        if source is None:
            raise version_not_found(report_id, to_version)
        now = utc_now()
        version = self._next_version(report)
        self.db.add(
            ReportVersion(
                report_id=report.id,
                version=version,
                kind=VersionKind.ROLLBACK,
                content=source.content,
                content_hash=source.content_hash,
                created_by=actor.user_id,
                updated_at=now,
            )
        )
        report.updated_by = actor.user_id
        report.updated_at = now
        record_operation(
            self.db,
            action="report.rollback",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"from_version": to_version, "to_version": version},
        )
        self.db.commit()
        return report

    # ------------------------------------------------------------------ 教师侧动作

    def return_to_student(self, *, actor: CurrentUser, report_id: int, note: str | None) -> Report:
        """退回修改：只有"交出去了但还没定论"的报告能退。

        解析中（``PARSING``）刻意不退——那几秒里 Worker 正要写回结果，此时退研究会得到
        "退了但又变回待复核"的怪状态。调用方稍后重试即可，不是数据问题。
        """
        report = self.get_visible(actor=actor, report_id=report_id)
        self._assert_reviewer(actor, report)
        if report.status not in {ReportStatus.SUBMITTED, ReportStatus.AWAITING_REVIEW}:
            raise state_invalid(report_id, str(report.status), "return")
        now = utc_now()
        report.status = ReportStatus.RETURNED
        report.returned_at = now
        report.updated_by = actor.user_id
        report.updated_at = now
        record_operation(
            self.db,
            action="report.return",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"version": report.submitted_version, "note": note},
        )
        self.db.commit()
        return report

    def confirm(self, *, actor: CurrentUser, report_id: int) -> Report:
        """确认报告（待复核 → 已确认）。成绩确认与发布由 #17 接手，这里只管报告本身。"""
        report = self.get_visible(actor=actor, report_id=report_id)
        self._assert_reviewer(actor, report)
        if report.status != ReportStatus.AWAITING_REVIEW:
            raise state_invalid(report_id, str(report.status), "confirm")
        report.status = ReportStatus.CONFIRMED
        report.updated_by = actor.user_id
        report.updated_at = utc_now()
        record_operation(
            self.db,
            action="report.confirm",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"version": report.submitted_version},
        )
        self.db.commit()
        return report

    def mark_published(self, *, actor: CurrentUser, report_ids: Sequence[int]) -> int:
        """#16 发布动作：把 ``CONFIRMED`` 报告推进到 ``PUBLISHED``，已发布的幂等跳过。

        **不自己 commit**——GradeService 要把批次状态与报告状态钉进同一个事务：
        发布一半崩掉只能出现"批次仍未发布"，不能出现"批次发布了但报告还挂着待发布"。
        撤销发布不回退报告状态（grades 基线口径："撤回发布只动 grade_publications.status"）。
        """
        if not report_ids:
            return 0
        rows = list(self.db.scalars(select(Report).where(Report.id.in_(list(report_ids)))).all())
        found = {row.id for row in rows}
        missing = sorted(set(report_ids) - found)
        if missing:
            raise report_not_found(missing[0])
        changed = 0
        for report in rows:
            if report.status is ReportStatus.PUBLISHED:
                continue
            self._assert_reviewer(actor, report)
            if ReportStatus.PUBLISHED not in TRANSITIONS[report.status]:
                raise state_invalid(report.id, str(report.status), "publish")
            report.status = ReportStatus.PUBLISHED
            report.updated_by = actor.user_id
            report.updated_at = utc_now()
            record_operation(
                self.db,
                action="report.publish",
                target_type=AUDIT_TARGET_TYPE,
                actor_id=actor.user_id,
                actor_role=actor.role,
                target_id=report.id,
                detail={"version": report.submitted_version},
            )
            changed += 1
        return changed

    def reparse(self, *, actor: CurrentUser, report_id: int) -> Report:
        """重新解析：把已提交的报告重新排进解析队列。

        这是解析异常的唯一恢复入口，也是 #11 上线之后补算历史导入报告的动作。
        ``parse_attempts`` 归零是刻意的——上一轮的预算是针对上一版实现烧掉的，新实现（或换好的
        文件）值得一份完整预算，而这件事由教师点名发起，审计行里记着是谁按的。
        """
        report = self.get_visible(actor=actor, report_id=report_id)
        self._assert_reviewer(actor, report)
        if report.submitted_version is None or report.status not in {
            ReportStatus.SUBMITTED,
            ReportStatus.AWAITING_REVIEW,
        }:
            raise state_invalid(report_id, str(report.status), "reparse")
        # 待复核回到已提交走的是 TRANSITIONS 里的重排边；解析本身仍由 Worker 推进。
        report.status = ReportStatus.SUBMITTED
        report.parse_attempts = 0
        report.updated_by = actor.user_id
        report.updated_at = utc_now()
        version = report.submitted_version
        record_operation(
            self.db,
            action="report.reparse",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"version": version},
        )
        self.db.commit()
        self._send(TASK_PROCESS_SUBMISSION, report.id)
        return report

    def resolve_anomaly(
        self, *, actor: CurrentUser, anomaly_id: int, note: str | None
    ) -> ReportAnomaly:
        """教师确认"这个异常我看过了/不成立"。异常不消失，只是不再出现在待办里。"""
        anomaly = self.db.get(ReportAnomaly, anomaly_id)
        if anomaly is None:
            raise anomaly_not_found(anomaly_id)
        report = self.get_visible(actor=actor, report_id=anomaly.report_id)
        self._assert_reviewer(actor, report)
        if anomaly.status == AnomalyStatus.RESOLVED:
            return anomaly
        anomaly.status = AnomalyStatus.RESOLVED
        anomaly.resolved_at = utc_now()
        anomaly.resolved_by = actor.user_id
        if note:
            anomaly.note = note
        record_operation(
            self.db,
            action="report.anomaly_resolve",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=report.id,
            detail={"anomaly_id": anomaly.id, "kind": str(anomaly.kind), "note": note},
        )
        self.db.commit()
        return anomaly

    def _assert_reviewer(self, actor: CurrentUser, report: Report) -> None:
        """教师侧动作的角色复检。

        路由已经有 ``require_roles``，这里守的是"没有路由的调用方"——#16/#17 会从自己的 service
        调进来，边界不能只靠装配点。
        """
        if actor.role == ROLE_STUDENT:
            raise forbidden({"report_id": report.id, "required": ["TEACHER", "ADMIN"]})

    # ------------------------------------------------------------------ 名单视图

    def _class_students(self, class_ids: Sequence[int]) -> frozenset[int]:
        return frozenset(TeachingService(self.db).active_student_ids(class_ids))

    def roster_gaps(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[RosterGap], int]:
        """未提交名单：以班级在册名单为分母，减去有有效提交的。

        不落一张"欠交"表是刻意的：报告状态本来就能算出它，复制成第二份账迟早与状态机对不上，
        而"欠交名单不准"是直接的教学事故。撤回过的报告算未提交（当前没有有效提交），
        但把它的状态一起返回，教师能分清"从没动笔"与"交了又撤回"。
        """
        context = ExperimentService(self.db).submission_context(experiment_id)
        if context is None:
            raise AppError(ErrorCode.NOT_FOUND, "实验任务不存在", status_code=404)
        class_ids = (
            context.class_ids
            if actor.is_admin
            else tuple(class_id for class_id in context.class_ids if class_id in actor.class_ids)
        )
        if not class_ids:
            raise forbidden({"experiment_id": experiment_id})

        enrolled = self._class_students(class_ids)
        reports = {
            report.student_id: report
            for report in self.db.scalars(
                select(Report).where(Report.experiment_id == experiment_id)
            ).all()
        }
        pending = sorted(
            student_id
            for student_id in enrolled
            if student_id not in reports
            or reports[student_id].submitted_version is None
            or reports[student_id].status == ReportStatus.WITHDRAWN
        )
        page_ids = pending[(page - 1) * page_size : (page - 1) * page_size + page_size]
        principals = UserService(self.db).principals(page_ids)
        gaps: list[RosterGap] = []
        for student_id in page_ids:
            # 在册名单出自选课表，账号本就在 users 里；查不到只可能是数据被删，
            # 交回空名而不是抛错——欠交名单不该因为一个孤儿行整体打不开。
            principal = principals.get(student_id)
            report = reports.get(student_id)
            gaps.append(
                RosterGap(
                    student_id=student_id,
                    name=principal.name if principal else "",
                    student_no=principal.student_no if principal else None,
                    report_id=report.id if report else None,
                    report_status=str(report.status) if report else None,
                )
            )
        return gaps, len(pending)

    # ------------------------------------------------------------------ 导入

    def import_reports(
        self,
        *,
        actor: CurrentUser,
        experiment_id: int,
        items: Sequence[ImportItem],
        idempotency_key: str | None = None,
    ) -> ImportOutcome:
        """教师单份/批量导入与历史报告导入。

        三条与在线提交不同的口径：

        - **不看提交窗口**：补录历史报告正是它的用途，任务的发布状态与截止时间都拦不住它。
        - **原始时间戳来自条目**：spec 要求历史导入保留原账号、时间与版本链，所以
          ``reports.submitted_at`` 与 ``report_submissions.submitted_at`` 用条带的时间而不是现在。
        - **逐条失败，批次继续**：一份对不上学号不能挡住房间里另外四十份；整体失败才用错误码。

        每条都在自己的 savepoint 里写：并发导入撞到 ``uq_reports_experiment_student`` 时只有
        那一条回滚，其余结果照常入库。
        """
        self._assert_importer(actor)
        if len(items) > self.settings.report_import_max_items:
            raise import_limit_exceeded(len(items), self.settings.report_import_max_items)

        context = ExperimentService(self.db).submission_context(experiment_id)
        if context is None:
            raise AppError(ErrorCode.NOT_FOUND, "实验任务不存在", status_code=404)
        if not actor.is_admin and not set(context.class_ids) & set(actor.class_ids):
            raise forbidden({"experiment_id": experiment_id})
        if context.template_id is None:
            raise template_missing(experiment_id)

        replay = self._replay_batch(idempotency_key, actor=actor)
        if replay is not None:
            return replay

        self._assert_files_importable(actor=actor, items=items)

        batch = ReportImportBatch(
            idempotency_key=idempotency_key,
            experiment_id=experiment_id,
            imported_by=actor.user_id,
            total=len(items),
        )
        self.db.add(batch)
        try:
            self.db.flush()
        except IntegrityError:
            self.db.rollback()
            if idempotency_key is None:
                raise
            raced = self._batch_by_key(idempotency_key)
            if raced is None:
                raise
            if raced.imported_by != actor.user_id:
                raise idempotency_conflict(idempotency_key) from None
            return self._outcome_from_batch(raced)

        students = UserService(self.db).students_by_numbers([item.student_no for item in items])
        enrolled = self._class_students(context.class_ids)
        # 已经存在的报告按学生缓存：一份都不查两次，也保证同批次内第二次导入看到的是第一次的结果。
        reports = {
            report.student_id: report
            for report in self.db.scalars(
                select(Report).where(Report.experiment_id == experiment_id)
            ).all()
        }
        created: list[int] = []
        failed: list[FailedItem] = []
        seen: set[int] = set()

        for item in items:
            student_no = item.student_no.strip()
            principal = students.get(student_no)
            if principal is None:
                failed.append(
                    self._failure(
                        batch=batch,
                        student_no=student_no,
                        student_id=None,
                        file_id=item.file_id,
                        code=ImportItemFailure.STUDENT_NOT_FOUND,
                        reason="学号不存在，或该账号不是学生",
                    )
                )
                continue
            if principal.user_id not in enrolled:
                failed.append(
                    self._failure(
                        batch=batch,
                        student_no=student_no,
                        student_id=principal.user_id,
                        file_id=item.file_id,
                        code=ImportItemFailure.NOT_ENROLLED,
                        reason="该学生不在此实验任务的下发班级内",
                    )
                )
                continue
            if principal.user_id in seen:
                # 同一批次里同一学生两份文件：教师挑选时手滑的概率远高于"确实要覆盖刚导的那份"，
                # 后者由第二次导入完成，批次内不猜哪份更新。
                failed.append(
                    self._failure(
                        batch=batch,
                        student_no=student_no,
                        student_id=principal.user_id,
                        file_id=item.file_id,
                        code=ImportItemFailure.DUPLICATE,
                        reason="同一批次内学号重复",
                    )
                )
                continue
            seen.add(principal.user_id)

            report = reports.get(principal.user_id)
            if report is not None and report.status in {
                ReportStatus.CONFIRMED,
                ReportStatus.PUBLISHED,
            }:
                failed.append(
                    self._failure(
                        batch=batch,
                        student_no=student_no,
                        student_id=principal.user_id,
                        file_id=item.file_id,
                        code=ImportItemFailure.STATE_LOCKED,
                        reason=f"报告已处于 {report.status.value}，导入不覆盖已有定论",
                    )
                )
                continue

            try:
                with self.db.begin_nested():
                    saved = self._import_one(
                        actor=actor,
                        batch=batch,
                        template_id=context.template_id,
                        student_id=principal.user_id,
                        item=item,
                        report=report,
                    )
            except IntegrityError:
                # 唯一索引是最后一道判断：撞到它说明有人在我们读名单之后给这个学生建了报告，
                # 这一条让路，整批不回滚。
                failed.append(
                    self._failure(
                        batch=batch,
                        student_no=student_no,
                        student_id=principal.user_id,
                        file_id=item.file_id,
                        code=ImportItemFailure.DUPLICATE,
                        reason="该学生的报告正被并发写入",
                    )
                )
                continue

            reports[principal.user_id] = saved
            created.append(saved.id)
            self.db.add(
                ReportImportItem(
                    batch_id=batch.id,
                    student_no=student_no,
                    student_id=principal.user_id,
                    file_id=item.file_id,
                    report_id=saved.id,
                    outcome=ImportItemOutcome.CREATED,
                )
            )

        batch.created = len(created)
        batch.failed = len(failed)
        record_operation(
            self.db,
            action="report.import",
            target_type=AUDIT_TARGET_TYPE,
            actor_id=actor.user_id,
            actor_role=actor.role,
            # 一批报告没有单个 target_id 可指：批次 ID 在 detail 里，
            # 逐条结果另有 report_import_items。
            target_id=None,
            detail={
                "batch_id": batch.id,
                "experiment_id": experiment_id,
                "total": batch.total,
                "created": batch.created,
                "failed": batch.failed,
                "idempotency_key": idempotency_key,
            },
        )
        self.db.commit()

        for report_id in created:
            self._send(TASK_PROCESS_SUBMISSION, report_id)
        return ImportOutcome(batch=batch, created=len(created), failed_items=failed)

    def _assert_importer(self, actor: CurrentUser) -> None:
        if actor.role == ROLE_STUDENT:
            raise forbidden({"required": ["TEACHER", "ADMIN"]})

    def _assert_files_importable(self, *, actor: CurrentUser, items: Sequence[ImportItem]) -> None:
        """引用的文件必须真实、可读、属于 REPORT 类别，否则整批不收。

        这不是"某一条失败"而是请求本身拼错了参数：跳过它继续跑，只会得到一个把错误 ID 存进
        批次历史的结果，而批次历史是要拿来回放的。检查发生在建批次行之前，被拒的请求因此
        不留任何痕迹——重传一遍不会因为"上次部分成功"而变成幂等回放。
        """
        rejected: dict[int, str] = {}
        for item in items:
            if item.file_id in rejected:
                continue
            try:
                file = self.files.readable(actor, item.file_id)
            except AppError as exc:
                rejected[item.file_id] = exc.message
                continue
            if str(file.category) != REPORT_FILE_CATEGORY:
                rejected[item.file_id] = f"类别是 {file.category}，报告导入只收 REPORT 类别"
        if rejected:
            raise import_failed(
                "导入引用的文件不可用",
                {"files": [{"file_id": key, "reason": value} for key, value in rejected.items()]},
            )

    def _failure(
        self,
        *,
        batch: ReportImportBatch,
        student_no: str,
        student_id: int | None,
        file_id: int,
        code: ImportItemFailure,
        reason: str,
    ) -> FailedItem:
        """失败既进响应也进表。

        只进响应的话，教师刷新一下就查不到"哪些学生没进来、为什么"，而幂等回放交回的
        必须与第一次是同一份账。
        """
        self.db.add(
            ReportImportItem(
                batch_id=batch.id,
                student_no=student_no,
                student_id=student_id,
                file_id=file_id,
                outcome=ImportItemOutcome.FAILED,
                error_code=code.value,
                reason=reason,
            )
        )
        return FailedItem(
            student_no=student_no, file_id=file_id, error_code=code.value, reason=reason
        )

    def _replay_batch(
        self, idempotency_key: str | None, *, actor: CurrentUser
    ) -> ImportOutcome | None:
        if not idempotency_key:
            return None
        existing = self._batch_by_key(idempotency_key)
        if existing is None:
            return None
        if existing.imported_by != actor.user_id:
            raise idempotency_conflict(idempotency_key)
        return self._outcome_from_batch(existing)

    def _batch_by_key(self, key: str) -> ReportImportBatch | None:
        return self.db.scalar(
            select(ReportImportBatch).where(ReportImportBatch.idempotency_key == key)
        )

    def _outcome_from_batch(self, batch: ReportImportBatch) -> ImportOutcome:
        """幂等回放：交回原批次的逐条结果，而不是把导入再跑一遍。"""
        return ImportOutcome(
            batch=batch,
            created=batch.created,
            failed_items=[
                FailedItem(
                    student_no=item.student_no,
                    file_id=item.file_id,
                    error_code=item.error_code or "",
                    reason=item.reason or "",
                )
                for item in self._batch_items(batch.id)
                if item.outcome == ImportItemOutcome.FAILED
            ],
            replayed=True,
        )

    def _import_one(
        self,
        *,
        actor: CurrentUser,
        batch: ReportImportBatch,
        template_id: int,
        student_id: int,
        item: ImportItem,
        report: Report | None,
    ) -> Report:
        """一条导入落三行：报告（或更新它）、导入版本、提交事件。正文留给 #11 回填。

        文件在批次建立前已由 :meth:`_assert_files_importable` 验过可读与类别，这里只取行本身。
        """
        file = self.files.readable(actor, item.file_id)
        submitted_at = item.submitted_at or utc_now()
        if report is None:
            report = Report(
                experiment_id=batch.experiment_id,
                student_id=student_id,
                template_id=template_id,
                title=file.name[:255],
                status=ReportStatus.DRAFT,
                latest_version=0,
                import_batch_id=batch.id,
                updated_by=actor.user_id,
            )
            self.db.add(report)
            self.db.flush()
        version = self._next_version(report)
        self.db.add(
            ReportVersion(
                report_id=report.id,
                version=version,
                kind=VersionKind.IMPORTED,
                # 原件在 file_id，content 由 #11 的解析器回填；空对象让"还没解析出来"这件事可查询。
                content={},
                content_hash=file.sha256,
                created_by=actor.user_id,
                file_id=file.id,
                updated_at=submitted_at,
            )
        )
        report.status = ReportStatus.SUBMITTED
        # 来源跟着交付物走，不是跟着报告的出生方式走：学生先写了个空壳、教师随后导入原件，
        # 这一版正文的真相在文件里。留在 ONLINE 会让 #11 把结构校验套到空正文上，
        # 也会让"只看导入的"这个筛选漏掉这批里最该被看见的报告。
        report.source = ReportSource.IMPORTED
        report.submitted_at = submitted_at
        report.submitted_version = version
        report.parse_attempts = 0
        report.import_batch_id = batch.id
        report.updated_by = actor.user_id
        report.updated_at = submitted_at
        self.db.add(
            ReportSubmission(
                report_id=report.id,
                version=version,
                submitted_at=submitted_at,
                submitted_by=actor.user_id,
            )
        )
        return report

    def import_batch(
        self, *, actor: CurrentUser, batch_id: int
    ) -> tuple[ReportImportBatch, list[ReportImportItem]]:
        """批次详情：导入的历史与逐条结果，教师复核"哪些进了、哪些为什么没进"看这里。"""
        self._assert_importer(actor)
        batch = self.db.get(ReportImportBatch, batch_id)
        if batch is None:
            raise import_batch_not_found(batch_id)
        if not actor.is_admin and batch.imported_by != actor.user_id:
            raise forbidden({"batch_id": batch_id})
        return batch, self._batch_items(batch.id)

    def _batch_items(self, batch_id: int) -> list[ReportImportItem]:
        return list(
            self.db.scalars(
                select(ReportImportItem)
                .where(ReportImportItem.batch_id == batch_id)
                .order_by(ReportImportItem.id)
            ).all()
        )

    # ------------------------------------------------------------------ 队列侧

    def claim_parse(self, *, report_id: int, max_attempts: int) -> ParseClaim | None:
        """原子领取一次解析；领不到说明它不在待解析状态、正被别人占着，或预算用尽。

        领取即 ``SUBMITTED → PARSING``，与 #10 的行级领取同理：一条带状态条件的 ``UPDATE``
        表达"只有还没开始解析的才归我"，``acks_late`` 的重复投递因此撞不上第二遍。
        要解析哪一版由行上的 ``submitted_version`` 决定，任务参数里没有第二个真相。
        """
        rowcount = _rowcount(
            self.db.execute(
                update(Report)
                .where(
                    Report.id == report_id,
                    Report.status == ReportStatus.SUBMITTED,
                    Report.submitted_version.is_not(None),
                    Report.parse_attempts < max_attempts,
                )
                .values(
                    status=ReportStatus.PARSING,
                    parse_attempts=Report.parse_attempts + 1,
                    updated_at=utc_now(),
                )
                .execution_options(synchronize_session=False)
            )
        )
        self.db.commit()
        if not rowcount:
            return None
        self._forget_loaded_rows()
        row = self.db.execute(
            select(
                Report.id,
                Report.submitted_version,
                Report.source,
                Report.template_id,
                Report.parse_attempts,
                ReportVersion.content,
                ReportVersion.file_id,
            )
            .join(ReportVersion, ReportVersion.report_id == Report.id)
            .where(Report.id == report_id, ReportVersion.version == Report.submitted_version)
        ).first()
        if row is None:
            return None
        return ParseClaim(
            report_id=row[0],
            # 领取条件里已经写了 submitted_version IS NOT NULL，这里只是把行元组的类型收窄。
            version=cast("int", row[1]),
            source=ReportSource(row[2]),
            template_id=row[3],
            content=row[5] if isinstance(row[5], dict) else {},
            file_id=row[6],
            attempts=row[4],
        )

    def complete_parse(self, *, claim: ParseClaim, outcome: ParseOutcome, max_attempts: int) -> str:
        """落解析结果，返回值给任务日志分类：reviewed / deferred / failed / skipped。

        状态推进仍然只在"当前是 PARSING"时发生：教师在此期间把报告退回的话，这次结果作废，
        报告停在退回态——再写一次流转记录反而会让退回消失。
        """
        if outcome.ok:
            if not self._advance(claim.report_id, ReportStatus.AWAITING_REVIEW):
                return "skipped"
            if outcome.content is not None:
                self.db.execute(
                    update(ReportVersion)
                    .where(
                        ReportVersion.report_id == claim.report_id,
                        ReportVersion.version == claim.version,
                    )
                    .values(
                        content=outcome.content,
                        content_hash=_content_hash(outcome.content),
                        updated_at=utc_now(),
                    )
                    .execution_options(synchronize_session=False)
                )
                self._forget_loaded_rows()
            self._resolve_parse_anomalies(claim.report_id)
            self._audit_system(claim, "report.parse_ok", outcome=outcome)
            self.db.commit()
            return "reviewed"

        if outcome.retryable and claim.attempts < max_attempts:
            if not self._advance(claim.report_id, ReportStatus.SUBMITTED):
                return "skipped"
            self._audit_system(claim, "report.parse_defer", outcome=outcome)
            self.db.commit()
            return "deferred"

        if not self._advance(claim.report_id, ReportStatus.AWAITING_REVIEW):
            return "skipped"
        self._open_anomaly(
            report_id=claim.report_id,
            kind=ReportAnomalyKind.PARSE_FAILED,
            error_code=outcome.failure or ParseFailure.STEP_FAILED.value,
            note=outcome.reason,
        )
        self._audit_system(claim, "report.parse_failed", outcome=outcome)
        self.db.commit()
        return "failed"

    def _advance(self, report_id: int, to: ReportStatus) -> bool:
        """条件更新：只有还停在解析中的行才推进。"""
        advanced = (
            _rowcount(
                self.db.execute(
                    update(Report)
                    .where(Report.id == report_id, Report.status == ReportStatus.PARSING)
                    .values(status=to, updated_at=utc_now())
                    .execution_options(synchronize_session=False)
                )
            )
            > 0
        )
        if advanced:
            self._forget_loaded_rows()
        return advanced

    def _forget_loaded_rows(self) -> None:
        """批量写之后让会话里的内存副本过期。

        会话工厂是 ``expire_on_commit=False``，条件 ``UPDATE`` 又绕过 ORM 对象：不补这一步，
        同一个会话里接着读到的还是写之前的状态——教师确认会把刚解析完的报告当成"还在提交"，
        异常视图会留着一条早已自动关掉的 OPEN。Worker 里每步一个短会话碰不到，
        但 #16/#17 会把别的 service 与本模块装进同一个请求会话连着调，边界得在这里收。
        """
        self.db.expire_all()

    def sections_of(self, template_id: int) -> tuple[SectionSpec, ...]:
        """解析器要的章节定义。

        单独包一层是为了让 #11 的解析器不必自己去导入实验模块——登记进 ``parsing`` 的实现
        拿到的仍是对方 service 的公共接口。
        """
        return ExperimentService(self.db).template_sections(template_id)

    def report_snapshot_for_step(self, report_id: int, version: int) -> ReportStepSnapshot | None:
        """按报告与版本号取正文与原件引用，供 #11 ``EVIDENCE_EXTRACT`` 阶段消费。"""
        row = self.db.execute(
            select(
                Report.id,
                Report.source,
                Report.template_id,
                ReportVersion.content,
                ReportVersion.file_id,
            )
            .join(ReportVersion, ReportVersion.report_id == Report.id)
            .where(Report.id == report_id, ReportVersion.version == version)
        ).first()
        if row is None:
            return None
        return ReportStepSnapshot(
            report_id=row[0],
            version=version,
            source=row[1].value if isinstance(row[1], ReportSource) else str(row[1]),
            template_id=row[2],
            content=row[3] if isinstance(row[3], dict) else {},
            file_id=row[4],
        )

    def _audit_system(self, claim: ParseClaim, action: str, *, outcome: ParseOutcome) -> None:
        """Worker 推进的流转也要留痕；``actor_user_id`` 为空即"系统做的"，与人工动作可区分。"""
        record_operation(
            self.db,
            action=action,
            target_type=AUDIT_TARGET_TYPE,
            actor_id=None,
            actor_role=None,
            target_id=claim.report_id,
            detail={
                "version": claim.version,
                "source": str(claim.source),
                "failure": outcome.failure,
                "reason": outcome.reason,
            },
        )

    def _resolve_parse_anomalies(self, report_id: int) -> None:
        """解析成功后自动关掉未处理的解析异常：异常描述的那一步已经做完了。"""
        self.db.execute(
            update(ReportAnomaly)
            .where(
                ReportAnomaly.report_id == report_id,
                ReportAnomaly.kind == ReportAnomalyKind.PARSE_FAILED,
                ReportAnomaly.status == AnomalyStatus.OPEN,
            )
            .values(status=AnomalyStatus.RESOLVED, resolved_at=utc_now())
            .execution_options(synchronize_session=False)
        )

    # ------------------------------------------------------------------ 公共构件

    @property
    def files(self) -> FileService:
        return FileService(self.db, self._storage or _default_storage())

    def _latest_version(self, report: Report) -> ReportVersion | None:
        if report.latest_version <= 0:
            return None
        return self.db.scalar(
            select(ReportVersion).where(
                ReportVersion.report_id == report.id,
                ReportVersion.version == report.latest_version,
            )
        )

    def _next_version(self, report: Report) -> int:
        report.latest_version = report.latest_version + 1
        return report.latest_version

    def _has_text(self, content: object) -> bool:
        return bool(parsing.flatten_text(content).strip())

    def _open_anomaly(
        self,
        *,
        report_id: int,
        kind: ReportAnomalyKind,
        error_code: str | None,
        note: str | None,
    ) -> ReportAnomaly:
        """同一报告同一类异常只留一条 OPEN：重复判定时补备注，而不是堆第二行同样的待办。"""
        existing = self.db.scalar(
            select(ReportAnomaly).where(
                ReportAnomaly.report_id == report_id,
                ReportAnomaly.kind == kind,
                ReportAnomaly.status == AnomalyStatus.OPEN,
            )
        )
        if existing is not None:
            existing.note = note or existing.note
            return existing
        anomaly = ReportAnomaly(
            report_id=report_id,
            kind=kind,
            status=AnomalyStatus.OPEN,
            error_code=error_code,
            note=note,
        )
        self.db.add(anomaly)
        return anomaly

    def _send(self, task_name: str, *args: Any) -> None:
        """投递任务。

        延迟导入：``app.worker`` 会加载模块注册表，写在文件顶部会与本模块形成循环导入。
        """
        from app.worker import celery_app

        celery_app.send_task(task_name, args=list(args))
