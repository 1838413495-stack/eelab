"""reports 模块路由表（issue #9 的提交、导入与版本状态管理）。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。

角色矩阵写在路由的 ``dependencies`` 上（#6 的口径），数据范围由 service 判定，两者共同构成
#20 路由守卫与按钮级控制的依据。要点：

- **学生侧只有五个动作**：开报告、存草稿、提交、撤回、回滚。回滚产生新版本而不是删历史，
  所以它不需要教师同意——学生能撤销的只有自己写的那一版。
- **教师侧不改正文**：退回、确认、重新解析都是状态推进。写学生交付物属于另一条线（#16 批语）。
- **静态路径先声明**：``/anomalies``、``/import``、``/roster-gaps`` 必须排在 ``/{report_id}``
  之前，否则 ``GET /reports/anomalies`` 会先撞上 ``report_id: int`` 变成 422。
- ``POST /reports/import`` 返回 **200** 而不是 201：响应体是这批的处理结果（含逐条失败原因）。
  规范第 4 节把批量部分失败定在 200 + ``data.failed_items``，用 201 反而要前端去猜
  "部分失败算不算创建成功"。
- 自动保存的 429 带 ``Retry-After``，编辑器据此退避，而不是继续按秒敲。
- ``GET /reports/{id}`` 与提交响应都带未处理异常：重复提交与解析失败是叠在线性状态上的标记，
  只靠 ``status`` 表达不出来（见 docs/api-conventions.md 第 13 节）。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query

from app.api.deps import CurrentUserDep, require_roles
from app.core.response import ApiResponse, PageData, PageParams, get_page_params, ok, page_of
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.modules.reports.deps import get_report_service
from app.modules.reports.models import (
    AnomalyStatus,
    ReportAnomalyKind,
    ReportSource,
    ReportStatus,
)
from app.modules.reports.schemas import (
    IDEMPOTENCY_KEY_MAX_LENGTH,
    CreateReportRequest,
    DraftOut,
    ImportBatchOut,
    ImportFailedItemOut,
    ImportItemOut,
    ImportOut,
    ImportRequest,
    ReportAnomalyOut,
    ReportDetailOut,
    ReportEventOut,
    ReportOut,
    ReportVersionDetailOut,
    ReportVersionOut,
    ResolveAnomalyRequest,
    ReturnRequest,
    RollbackRequest,
    RosterGapOut,
    SaveDraftRequest,
)
from app.modules.reports.service import ImportItem, ImportOutcome, ReportService

router = APIRouter()

ReportServiceDep = Annotated[ReportService, Depends(get_report_service)]
StudentDep = Annotated[CurrentUser, Depends(require_roles(ROLE_STUDENT))]
ReviewerDep = Annotated[CurrentUser, Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))]


# ---------------------------------------------------------------------- 编写与提交


@router.post("", response_model=ApiResponse[ReportOut], status_code=201)
def create_report(
    payload: CreateReportRequest,
    service: ReportServiceDep,
    actor: StudentDep,
) -> ApiResponse[ReportOut]:
    """按实验任务开一份报告。

    一人一实验一份：已经有就返回同一份（仍是 201）。客户端只关心拿到 ID 好进编辑器，
    把"重复打开报告"做成一次失败会让刷新页面变成一次报错。
    """
    report = service.create(actor=actor, experiment_id=payload.experiment_id, title=payload.title)
    return ok(ReportOut.model_validate(report))


@router.patch("/{report_id}/draft", response_model=ApiResponse[DraftOut])
def save_draft(
    report_id: int,
    payload: SaveDraftRequest,
    service: ReportServiceDep,
    actor: StudentDep,
) -> ApiResponse[DraftOut]:
    """自动保存。合并窗口内原地更新同一个草稿版本，超窗才切新版本。

    频率上限（``REPORT_DRAFT_MIN_INTERVAL_S``）用 429 表达：请求本身没错，错的是节奏，
    用 422 会把"存太快了"混进"正文写错了"里去。
    """
    outcome = service.save_draft(actor=actor, report_id=report_id, content=payload.content)
    return ok(
        DraftOut(
            report_id=outcome.report.id,
            version=outcome.version,
            coalesced=outcome.coalesced,
            status=outcome.report.status,
            saved_at=outcome.saved_at,
        )
    )


@router.post("/{report_id}/submit", response_model=ApiResponse[ReportDetailOut])
def submit_report(
    report_id: int,
    service: ReportServiceDep,
    actor: StudentDep,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            max_length=IDEMPOTENCY_KEY_MAX_LENGTH,
            description="网络重试不交第二遍；键代表这次提交动作，全局唯一",
        ),
    ] = None,
) -> ApiResponse[ReportDetailOut]:
    """提交当前草稿：钉一个不可变版本，进入解析队列。

    响应带正文与未处理异常，学生因此能当场看到"这次被判成重复提交"，而不是等教师来问。
    """
    submitted = service.submit(actor=actor, report_id=report_id, idempotency_key=idempotency_key)
    return ok(_detail_out(service, actor, submitted.id))


@router.post("/{report_id}/withdraw", response_model=ApiResponse[ReportOut])
def withdraw_report(
    report_id: int,
    service: ReportServiceDep,
    actor: StudentDep,
) -> ApiResponse[ReportOut]:
    """撤回。已进管线的报告要先由教师退回，撤回不能把正在算的工作甩掉。"""
    return ok(ReportOut.model_validate(service.withdraw(actor=actor, report_id=report_id)))


@router.post("/{report_id}/rollback", response_model=ApiResponse[ReportOut])
def rollback_report(
    report_id: int,
    payload: RollbackRequest,
    service: ReportServiceDep,
    actor: StudentDep,
) -> ApiResponse[ReportOut]:
    """回到某一版：复制成新的可编辑版本，历史一行都不删。"""
    return ok(
        ReportOut.model_validate(
            service.rollback(actor=actor, report_id=report_id, to_version=payload.to_version)
        )
    )


# ---------------------------------------------------------------------- 教师侧动作


@router.post("/{report_id}/return", response_model=ApiResponse[ReportOut])
def return_report(
    report_id: int,
    payload: ReturnRequest,
    service: ReportServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ReportOut]:
    """退回学生修改。正在解析的报告不收：那一版马上要有结果，中途退回会丢解析结论。"""
    return ok(
        ReportOut.model_validate(
            service.return_to_student(actor=actor, report_id=report_id, note=payload.note)
        )
    )


@router.post("/{report_id}/confirm", response_model=ApiResponse[ReportOut])
def confirm_report(
    report_id: int,
    service: ReportServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ReportOut]:
    """确认评价结论（#16 写定分数后调用同一口径），报告离开待复核。"""
    return ok(ReportOut.model_validate(service.confirm(actor=actor, report_id=report_id)))


@router.post("/{report_id}/reparse", response_model=ApiResponse[ReportOut], status_code=202)
def reparse_report(
    report_id: int,
    service: ReportServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ReportOut]:
    """重新解析：把报告送回队列，同时清零重试预算。

    202 与 #10 的受理同理——返回时什么都还没算，进度看 ``GET /reports/{id}`` 的状态与异常。
    #11 接入文件解析后，积压的 ``REPORT_PARSE_UNWIRED`` 异常就是靠这个入口补算的。
    """
    return ok(ReportOut.model_validate(service.reparse(actor=actor, report_id=report_id)))


# ---------------------------------------------------------------------- 导入


@router.post("/import", response_model=ApiResponse[ImportOut])
def import_reports(
    payload: ImportRequest,
    service: ReportServiceDep,
    actor: ReviewerDep,
    idempotency_key: Annotated[
        str | None,
        Header(
            alias="Idempotency-Key",
            max_length=IDEMPOTENCY_KEY_MAX_LENGTH,
            description="同一个键重放第一次的逐条结果，不会导第二遍",
        ),
    ] = None,
) -> ApiResponse[ImportOut]:
    """教师单份/批量导入与历史报告导入。

    部分失败仍是 200：一份对不上学号不该挡住房间里另外四十份。整体不收的情况才用错误码
    （条数超限、文件 ID 不存在、实验任务没有生效模板）。
    """
    outcome = service.import_reports(
        actor=actor,
        experiment_id=payload.experiment_id,
        items=[
            ImportItem(
                student_no=item.student_no,
                file_id=item.file_id,
                submitted_at=item.submitted_at,
            )
            for item in payload.items
        ],
        idempotency_key=idempotency_key,
    )
    return ok(_import_out(outcome))


@router.get("/import/batches/{batch_id}", response_model=ApiResponse[ImportBatchOut])
def get_import_batch(
    batch_id: int,
    service: ReportServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ImportBatchOut]:
    """批次历史与逐条结果：导入之后回来查"哪些进了、哪些为什么没进"看这里。"""
    batch, items = service.import_batch(actor=actor, batch_id=batch_id)
    out = ImportBatchOut.model_validate(batch)
    out.items = [ImportItemOut.model_validate(item) for item in items]
    return ok(out)


# ---------------------------------------------------------------------- 集中视图与读


@router.get("/anomalies", response_model=ApiResponse[PageData[ReportAnomalyOut]])
def list_anomalies(
    service: ReportServiceDep,
    actor: ReviewerDep,
    kind: Annotated[
        ReportAnomalyKind | None, Query(description="DUPLICATE_SUBMISSION / PARSE_FAILED")
    ] = None,
    status: Annotated[
        AnomalyStatus | None,
        Query(
            description="异常待办传 OPEN；省略则连已处理的历史一起返回。"
            "缺省不过滤而不是默认 OPEN：查询参数要能表达全部三种取值，"
            "而 ``null`` 在 URL 里没法写，默认成 OPEN 就等于把历史记录封在库里。"
        ),
    ] = None,
    experiment_id: Annotated[int | None, Query()] = None,
    report_id: Annotated[int | None, Query()] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[ReportAnomalyOut]]:
    """异常队列（验收项"异常报告可集中筛选"）。

    只有两类落库的异常：重复提交与解析异常。"未提交"走 ``GET /reports/roster-gaps``——
    它能由名单与状态现算，复制成异常表就是第二份迟早对不上的账。
    """
    rows, total = service.list_anomalies(
        actor=actor,
        report_id=report_id,
        experiment_id=experiment_id,
        kind=kind,
        status=status,
        page=page.page,
        page_size=page.page_size,
    )
    return page_of([ReportAnomalyOut.model_validate(row) for row in rows], total, page)


@router.post("/anomalies/{anomaly_id}/resolve", response_model=ApiResponse[ReportAnomalyOut])
def resolve_anomaly(
    anomaly_id: int,
    payload: ResolveAnomalyRequest,
    service: ReportServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ReportAnomalyOut]:
    """标记异常已处理。异常行不删：处理记录本身就是追溯的一部分。"""
    return ok(
        ReportAnomalyOut.model_validate(
            service.resolve_anomaly(actor=actor, anomaly_id=anomaly_id, note=payload.note)
        )
    )


@router.get("/roster-gaps", response_model=ApiResponse[PageData[RosterGapOut]])
def list_roster_gaps(
    service: ReportServiceDep,
    actor: ReviewerDep,
    experiment_id: Annotated[int, Query(description="按实验任务看下发班级的在册名单")],
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[RosterGapOut]]:
    """未提交名单：班级在册名单减去有有效提交的，撤回过的算未提交但带上状态。"""
    rows, total = service.roster_gaps(
        actor=actor, experiment_id=experiment_id, page=page.page, page_size=page.page_size
    )
    return page_of([RosterGapOut.model_validate(row) for row in rows], total, page)


@router.get("", response_model=ApiResponse[PageData[ReportOut]])
def list_reports(
    service: ReportServiceDep,
    actor: CurrentUserDep,
    experiment_id: Annotated[int | None, Query()] = None,
    status: Annotated[ReportStatus | None, Query(description="报告状态，见规范第 13 节")] = None,
    source: Annotated[ReportSource | None, Query(description="ONLINE / IMPORTED")] = None,
    has_anomaly: Annotated[
        bool | None, Query(description="true 只看带未处理异常的，false 只看干净的")
    ] = None,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[ReportOut]]:
    """学生看自己的，教师看下发班级名单内的（已撤回的不出现），管理员看全部。"""
    rows, total = service.list_visible(
        actor=actor,
        experiment_id=experiment_id,
        status=status,
        source=source,
        has_anomaly=has_anomaly,
        page=page.page,
        page_size=page.page_size,
    )
    return page_of([ReportOut.model_validate(row) for row in rows], total, page)


@router.get("/{report_id}", response_model=ApiResponse[ReportDetailOut])
def get_report(
    report_id: int,
    service: ReportServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[ReportDetailOut]:
    """详情：最新一版正文 + 未处理异常。"""
    return ok(_detail_out(service, actor, report_id))


@router.get("/{report_id}/versions", response_model=ApiResponse[PageData[ReportVersionOut]])
def list_versions(
    report_id: int,
    service: ReportServiceDep,
    actor: CurrentUserDep,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[ReportVersionOut]]:
    """版本历史，新版在前。正文要按版本号另取，翻页不拖 JSON。"""
    rows, total = service.versions(
        actor=actor, report_id=report_id, page=page.page, page_size=page.page_size
    )
    return page_of([ReportVersionOut.model_validate(row) for row in rows], total, page)


@router.get("/{report_id}/versions/{version}", response_model=ApiResponse[ReportVersionDetailOut])
def get_version(
    report_id: int,
    version: int,
    service: ReportServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[ReportVersionDetailOut]:
    """某一版的正文（验收项"提交那一刻的正文可回放"）。"""
    return ok(
        ReportVersionDetailOut.model_validate(
            service.version_detail(actor=actor, report_id=report_id, version=version)
        )
    )


@router.get("/{report_id}/events", response_model=ApiResponse[PageData[ReportEventOut]])
def list_events(
    report_id: int,
    service: ReportServiceDep,
    actor: CurrentUserDep,
    page: PageParams = Depends(get_page_params),
) -> ApiResponse[PageData[ReportEventOut]]:
    """流转轨迹（验收项"状态流转全程可追溯"）。

    ``actor_user_id`` 为空的行是 Worker 推进的，与人工动作区分得开。
    """
    rows, total = service.events(
        actor=actor, report_id=report_id, page=page.page, page_size=page.page_size
    )
    return page_of([ReportEventOut.model_validate(row) for row in rows], total, page)


# ---------------------------------------------------------------------- 投影


def _detail_out(service: ReportService, actor: CurrentUser, report_id: int) -> ReportDetailOut:
    """详情响应体：行 + 最新一版正文 + 未处理异常。

    正文取自哪一版由 service 决定（``detail``），提交响应与详情接口因此共用同一条规则；
    路由只负责摊平成契约结构。
    """
    report, version, anomalies = service.detail(actor=actor, report_id=report_id)
    out = ReportDetailOut.model_validate(report)
    out.content = version.content if version is not None else None
    out.anomalies = [ReportAnomalyOut.model_validate(row) for row in anomalies]
    return out


def _import_out(outcome: ImportOutcome) -> ImportOut:
    batch = outcome.batch
    return ImportOut(
        batch_id=batch.id,
        experiment_id=batch.experiment_id,
        total=batch.total,
        created=batch.created,
        failed=batch.failed,
        replayed=outcome.replayed,
        failed_items=[
            ImportFailedItemOut(
                student_no=item.student_no,
                file_id=item.file_id,
                error_code=item.error_code,
                reason=item.reason,
            )
            for item in outcome.failed_items
        ],
    )
