"""ai_review 模块路由表（issue #10 的任务受理、进度查询与恢复）。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。

四个接口都落在 ``public=False`` 的默认保护之下（注册表统一注入会话依赖），再加一层角色守卫：
学生不能发起批量评阅，也读不到别人的任务。评阅结果的字段形状归 #13/#15，这里只交付
"批次 + 进度 + 恢复"这条基础设施。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Response, status
from fastapi.responses import StreamingResponse

from app.api.deps import require_roles
from app.core.config import get_settings
from app.core.response import (
    ApiResponse,
    PageData,
    PageParams,
    get_page_params,
    ok,
    page_of,
)
from app.core.security import ROLE_ADMIN, ROLE_TEACHER, CurrentUser
from app.db.session import session_scope
from app.modules.ai_review.deps import (
    get_ai_review_service,
    get_evidence_analysis_service,
    get_rubric_service,
)
from app.modules.ai_review.evidence_schemas import (
    AnalyzeReportEvidenceRequest,
    EvidenceAnalysisJobRead,
    EvidenceAnalysisResultRead,
    EvidenceRecordRead,
    UncertaintyRecordRead,
)
from app.modules.ai_review.evidence_service import EvidenceAnalysisService
from app.modules.ai_review.models import (
    EvidenceKind,
    RubricStatus,
    UncertaintySeverity,
    UncertaintyStatus,
)
from app.modules.ai_review.progress import stream_progress
from app.modules.ai_review.rubric_schemas import (
    CreateRubricRequest,
    RubricRead,
    RubricVersionDetailRead,
    RubricVersionInput,
    RubricVersionRead,
    UpdateRubricRequest,
)
from app.modules.ai_review.rubric_service import RubricService
from app.modules.ai_review.schemas import (
    CreateReviewJobRequest,
    ResumeReviewJobOut,
    ReviewJobOut,
)
from app.modules.ai_review.service import AiReviewService

router = APIRouter()

AiReviewServiceDep = Annotated[AiReviewService, Depends(get_ai_review_service)]
RubricSvcDep = Annotated[RubricService, Depends(get_rubric_service)]
EvidenceSvc = Annotated[EvidenceAnalysisService, Depends(get_evidence_analysis_service)]
ReviewerDep = Annotated[CurrentUser, Depends(require_roles(ROLE_TEACHER, ROLE_ADMIN))]
PageParamsDep = Annotated[PageParams, Depends(get_page_params)]
SSE_HEADERS = {
    "Cache-Control": "no-cache",
    # 网关侧由 deploy/nginx.conf 的 SSE location 关缓冲；本头是不经过网关时的双保险。
    "X-Accel-Buffering": "no",
}


def get_progress_reader() -> Callable[[int], ReviewJobOut | None]:
    """进度流的取数入口。

    单独做成依赖有两个原因：一次轮询要一个新会话（一条流可能挂几分钟，占着连接不放会把连接池
    耗在读进度上），以及测试要能用夹具会话替换它——否则这条流在单测里连不上库。
    """

    def read(job_id: int) -> ReviewJobOut | None:
        with session_scope() as db:
            return AiReviewService(db).snapshot(job_id=job_id)

    return read


ProgressReaderDep = Annotated[Callable[[int], ReviewJobOut | None], Depends(get_progress_reader)]


@router.post(
    "/jobs",
    response_model=ApiResponse[ReviewJobOut],
    status_code=202,
)
def create_review_job(
    payload: CreateReviewJobRequest,
    service: AiReviewServiceDep,
    actor: ReviewerDep,
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", description="重复提交不排第二遍队；键全局唯一"),
    ] = None,
) -> ApiResponse[ReviewJobOut]:
    """受理一批报告的评阅：落库 + 投递编排任务，不等任何一份算完。

    202 而不是 201：受理成功只代表排进了队列，此时一份都还没算。报告不存在 404，
    越出可见范围整体 403——不是悄悄少评几份。
    """
    job = service.submit(
        actor=actor,
        report_ids=payload.report_ids,
        rubric_version_id=payload.rubric_version_id,
        idempotency_key=idempotency_key,
    )
    return ok(ReviewJobOut.model_validate(job))


@router.get("/jobs/{job_id}", response_model=ApiResponse[ReviewJobOut])
def get_review_job(
    job_id: int,
    service: AiReviewServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ReviewJobOut]:
    """状态快照。断线重连与轮询兜底都走这里，字段与 SSE 每帧的 ``data`` 同源。"""
    job = service.get_visible(actor=actor, job_id=job_id)
    return ok(ReviewJobOut.model_validate(job))


@router.get(
    "/jobs/{job_id}/events",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": "进度事件流：progress / done / failed，空闲每 15 秒一行心跳注释",
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def stream_review_job_events(
    job_id: int,
    service: AiReviewServiceDep,
    actor: ReviewerDep,
    reader: ProgressReaderDep,
) -> StreamingResponse:
    """SSE 进度流，事件结构见 docs/api-conventions.md 第 9 节。

    连上先给一帧当前状态，所以客户端不必额外做一次状态查询才不会错过已经结束的批次；
    跑到 ``SSE_MAX_RUNTIME_S`` 主动收线，由客户端按规范重连。
    """
    service.get_visible(actor=actor, job_id=job_id)  # 权限判一次，后续轮询只读这一行
    settings = get_settings()

    def read() -> dict[str, Any] | None:
        snapshot = reader(job_id)
        return None if snapshot is None else snapshot.model_dump(mode="json")

    return StreamingResponse(
        stream_progress(
            read,
            job_id=job_id,
            poll_s=settings.sse_poll_interval_ms / 1000,
            heartbeat_s=settings.sse_heartbeat_s,
            max_runtime_s=settings.sse_max_runtime_s,
        ),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


@router.post(
    "/jobs/{job_id}/resume", response_model=ApiResponse[ResumeReviewJobOut], status_code=202
)
def resume_review_job(
    job_id: int,
    service: AiReviewServiceDep,
    actor: ReviewerDep,
) -> ApiResponse[ResumeReviewJobOut]:
    """中断后恢复：只重放确实没人管了的行，正在算的一行不动。

    可以反复点：已经 ``SUCCEEDED`` 的行不再重算，恢复的成本只落在未完成的部分。
    没有可重放的行时报 409（``AI_JOB_NOT_RESUMABLE``），免得点了"恢复"却静悄悄。
    """
    settings = get_settings()
    outcome = service.resume(
        actor=actor,
        job_id=job_id,
        max_attempts=settings.celery_max_retries,
        stale_after_s=settings.celery_item_stale_after_s,
    )
    return ok(
        ResumeReviewJobOut(
            job_id=outcome.job_id,
            replayed=len(outcome.replayed),
            skipped_succeeded=outcome.skipped_succeeded,
            skipped_in_flight=outcome.skipped_in_flight,
            skipped_exhausted=outcome.skipped_exhausted,
            status=outcome.status,
        )
    )


@router.post(
    "/reports/{report_id}/evidence-jobs",
    response_model=ApiResponse[EvidenceAnalysisJobRead],
    status_code=status.HTTP_202_ACCEPTED,
    summary="发起固定版本报告的多模态证据分析与数值核验任务",
)
def create_evidence_analysis_job(
    report_id: int,
    payload: AnalyzeReportEvidenceRequest,
    background_tasks: BackgroundTasks,
    service: EvidenceSvc,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> ApiResponse[EvidenceAnalysisJobRead]:
    effective_payload = (
        payload
        if payload.idempotency_key is not None or idempotency_key is None
        else payload.model_copy(update={"idempotency_key": idempotency_key})
    )
    job, created = service.create_or_get_job(report_id, effective_payload)
    if created:
        from app.modules.ai_review.tasks import execute_evidence_analysis_job

        gateway = service.gateway
        background_tasks.add_task(
            execute_evidence_analysis_job,
            job.job_id,
            report_id,
            effective_payload.model_dump(mode="json"),
            gateway_factory=(lambda _session: gateway) if gateway is not None else None,
        )
    return ok(job, message="证据分析任务已受理")


@router.get(
    "/reports/{report_id}/result",
    response_model=ApiResponse[EvidenceAnalysisResultRead],
    summary="获取报告最新 AI 评阅结果（维度建议分 + 证据摘要；result_id 可回看历史）",
)
def get_report_evidence_result(
    report_id: int,
    service: EvidenceSvc,
    result_id: int | None = Query(default=None, ge=1),
) -> ApiResponse[EvidenceAnalysisResultRead]:
    return ok(service.get_latest_report_result(report_id, result_id=result_id))


@router.get(
    "/reports/{report_id}/evidence",
    response_model=ApiResponse[PageData[EvidenceRecordRead]],
    summary="分页获取报告关联的可核查证据（docs/evidence-schema.md 第 5 节）",
)
def list_report_evidence(
    report_id: int,
    service: EvidenceSvc,
    page: PageParamsDep,
    report_version: int | None = Query(default=None, ge=1),
    dimension_id: int | None = Query(default=None, ge=1),
    kind: EvidenceKind | None = Query(default=None),
) -> ApiResponse[PageData[EvidenceRecordRead]]:
    items, total = service.list_report_evidences(
        report_id,
        report_version=report_version,
        dimension_id=dimension_id,
        kind=kind,
        page=page,
    )
    return page_of(items, total, page)


@router.get(
    "/reports/{report_id}/uncertainties",
    response_model=ApiResponse[PageData[UncertaintyRecordRead]],
    summary="分页获取人工复核不确定项（severity 降序、疑点优先级高在前）",
)
def list_report_uncertainties(
    report_id: int,
    service: EvidenceSvc,
    page: PageParamsDep,
    report_version: int | None = Query(default=None, ge=1),
    status_filter: UncertaintyStatus | None = Query(default=None, alias="status"),
    severity: UncertaintySeverity | None = Query(default=None),
) -> ApiResponse[PageData[UncertaintyRecordRead]]:
    items, total = service.list_report_uncertainties(
        report_id,
        report_version=report_version,
        status=status_filter,
        severity=severity,
        page=page,
    )
    return page_of(items, total, page)


# ------------------------------------------------------------------ 量规与版本（#15）


@router.get("/rubrics", response_model=ApiResponse[PageData[RubricRead]])
def list_rubrics(
    service: RubricSvcDep,
    actor: ReviewerDep,
    page: PageParamsDep,
    experiment_id: int | None = Query(default=None, ge=1),
    course_id: int | None = Query(default=None, ge=1),
    status_filter: RubricStatus | None = Query(default=None, alias="status"),
) -> ApiResponse[PageData[RubricRead]]:
    rows, total = service.list_rubrics(
        actor=actor,
        experiment_id=experiment_id,
        course_id=course_id,
        status=status_filter,
        page=page,
    )
    return page_of([RubricRead.model_validate(row) for row in rows], total, page)


@router.post("/rubrics", response_model=ApiResponse[RubricRead], status_code=201)
def create_rubric(
    payload: CreateRubricRequest,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[RubricRead]:
    rubric = service.create_rubric(actor=actor, payload=payload)
    return ok(RubricRead.model_validate(rubric), message="量规已创建（首版为草案）")


@router.get("/rubrics/{rubric_id}", response_model=ApiResponse[RubricRead])
def get_rubric(
    rubric_id: int,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[RubricRead]:
    return ok(RubricRead.model_validate(service.get_visible(actor=actor, rubric_id=rubric_id)))


@router.put("/rubrics/{rubric_id}", response_model=ApiResponse[RubricRead])
def update_rubric(
    rubric_id: int,
    payload: UpdateRubricRequest,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[RubricRead]:
    rubric = service.update_rubric(actor=actor, rubric_id=rubric_id, payload=payload)
    return ok(RubricRead.model_validate(rubric))


@router.delete("/rubrics/{rubric_id}", status_code=204)
def archive_rubric(
    rubric_id: int,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> Response:
    """归档（``ARCHIVED``）而非物删：评分结果外键指向维度行，历史可追溯优先。"""
    service.archive_rubric(actor=actor, rubric_id=rubric_id)
    return Response(status_code=204)


@router.get("/rubrics/{rubric_id}/versions", response_model=ApiResponse[list[RubricVersionRead]])
def list_rubric_versions(
    rubric_id: int,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[list[RubricVersionRead]]:
    rows = service.list_versions(actor=actor, rubric_id=rubric_id)
    return ok([RubricVersionRead.model_validate(row) for row in rows])


@router.post(
    "/rubrics/{rubric_id}/versions",
    response_model=ApiResponse[RubricVersionDetailRead],
    status_code=201,
)
def create_rubric_version(
    rubric_id: int,
    payload: RubricVersionInput,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[RubricVersionDetailRead]:
    """建新草案版本；``dimensions`` 省略时复制最近一版（首版省略则落默认五维）。"""
    version = service.create_version(actor=actor, rubric_id=rubric_id, payload=payload)
    return ok(service.version_detail(version), message="量规新版本已创建（草案）")


@router.get(
    "/rubrics/{rubric_id}/versions/{version}",
    response_model=ApiResponse[RubricVersionDetailRead],
)
def get_rubric_version(
    rubric_id: int,
    version: int,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[RubricVersionDetailRead]:
    row = service.get_version(actor=actor, rubric_id=rubric_id, version=version)
    return ok(service.version_detail(row))


@router.post(
    "/rubrics/{rubric_id}/versions/{version}/confirm",
    response_model=ApiResponse[RubricVersionRead],
)
def confirm_rubric_version(
    rubric_id: int,
    version: int,
    service: RubricSvcDep,
    actor: ReviewerDep,
) -> ApiResponse[RubricVersionRead]:
    """教师确认量规版本：草案生效，旧生效版本转 ``SUPERSEDED``，已确认版本永不原地修改。"""
    row = service.confirm_version(actor=actor, rubric_id=rubric_id, version=version)
    return ok(
        RubricVersionRead.model_validate(row),
        message="量规版本已确认生效，历史评阅结果不受影响",
    )
