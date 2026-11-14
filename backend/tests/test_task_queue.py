"""队列拓扑与行级任务的重试语义（issue #10：失败重试、并发限流、中断恢复）。

不起 Worker、不连 broker：任务函数用 ``task.run.__func__`` 直接调用，注入一个只实现
``request`` 与 ``retry`` 的假 self，把 Celery 的机制层挡在断言之外——被测的是"这一步失败之后
行状态与作业状态变成什么"，不是 Celery 自己会不会重试。
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.modules.ai_review import steps, tasks
from app.modules.ai_review.models import AiReviewJobItem, JobItemStatus, JobStage, JobStatus
from app.modules.ai_review.service import TASK_REVIEW_ITEM, TASK_RUN_JOB, AiReviewService
from app.modules.grades.service import TASK_EXPORT
from app.modules.reports.service import TASK_PROCESS_SUBMISSION
from app.worker import CONSUMED_QUEUES, TASK_QUEUES, celery_app

REPO_ROOT = Path(__file__).resolve().parents[2]
settings = get_settings()


class _Retry(Exception):
    """真实 Celery 由 ``self.retry`` 抛出它来结束本次执行。"""


@contextmanager
def _shared_session(db: Session) -> Iterator[Session]:
    """把"每次状态推进一个独立短事务"折叠到夹具会话上：跑同一段代码，但不连 MySQL。"""
    yield db


class _FakeTask:
    """只实现被测函数用到的那两样：``request.id`` 与 ``retry``。"""

    def __init__(self, *, task_id: str = "celery-task-1") -> None:
        self.request = SimpleNamespace(id=task_id)
        self.countdowns: list[int] = []

    def retry(
        self, exc: BaseException | None = None, countdown: int | None = None, **_: object
    ) -> _Retry:
        self.countdowns.append(int(countdown or 0))
        return _Retry()


class _StubItemTask:
    """替掉行级任务，只看编排任务投了哪些行。"""

    def __init__(self) -> None:
        self.dispatched: list[tuple[int, int]] = []

    def apply_async(self, args: list[int], **_: object) -> None:
        self.dispatched.append((args[0], args[1]))


@pytest.fixture(autouse=True)
def _no_steps() -> Iterator[None]:
    """阶段登记表是进程级全局，用例之间必须干净并在结束时还原既有登记。"""
    saved = dict(steps._STEPS)
    steps.clear_steps()
    yield
    steps.clear_steps()
    steps._STEPS.update(saved)


@pytest.fixture
def worker_db(db: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    monkeypatch.setattr(tasks, "session_scope", partial(_shared_session, db))
    return db


@pytest.fixture
def one_item_job(worker_db, make_user, make_class, make_experiment, make_report, sent_tasks):
    """一个已受理、正好一行待办的作业。"""
    teacher = make_user(ROLE_TEACHER, email="t-queue@example.edu.cn")
    student = make_user(ROLE_STUDENT, email="s-queue@example.edu.cn")
    klass = make_class(teachers=[teacher], students=[student])
    experiment = make_experiment(course_id=klass.course_id)
    report = make_report(experiment_id=experiment.id, student_id=student.id)
    actor = CurrentUser(
        user_id=teacher.id, name=teacher.name, role=ROLE_TEACHER, class_ids=(klass.id,)
    )
    job = AiReviewService(worker_db).submit(actor=actor, report_ids=[report.id])
    item_id = AiReviewService(worker_db).pending_items(job_id=job.id, max_attempts=99)[0]
    return SimpleNamespace(
        db=worker_db,
        job=job,
        item_id=item_id,
        report=report,
        experiment=experiment,
        service=AiReviewService(worker_db),
    )


def _run_item(scene, fake: _FakeTask | None = None) -> _FakeTask:
    self = fake or _FakeTask()
    tasks.review_item.run.__func__(self, scene.job.id, scene.item_id)
    return self


def _row(scene, item_id: int | None = None) -> AiReviewJobItem:
    row = scene.db.get(AiReviewJobItem, item_id or scene.item_id)
    assert row is not None
    return row


# ---------------------------------------------------------------------- 队列拓扑


def test_every_routed_task_name_is_registered() -> None:
    # 自动发现是惰性的，这里走 Worker 启动时的同一个入口，否则断言只覆盖"恰好被导入过"的模块。
    celery_app.loader.import_default_modules()
    registered = set(celery_app.tasks)
    # 路由表的键写错一个字母，任务会被投进没人消费的队列然后静默卡死，只能靠断言挡住。
    assert TASK_QUEUES.keys() <= registered
    assert {
        TASK_RUN_JOB,
        TASK_REVIEW_ITEM,
        TASK_PROCESS_SUBMISSION,
        TASK_EXPORT,
    } == set(TASK_QUEUES)


def test_worker_consumes_every_declared_queue() -> None:
    compose = yaml.safe_load((REPO_ROOT / "deploy" / "docker-compose.yml").read_text("utf-8"))
    command: list[str] = compose["services"]["worker"]["command"]
    consumed = command[command.index("-Q") + 1].split(",")

    assert set(consumed) == set(CONSUMED_QUEUES) == set(TASK_QUEUES.values())
    # 每任务限速只在 fair 调度器下生效，漏了 -O fair 等于没有并发限流。
    assert command[command.index("-O") + 1] == "fair"


def test_nginx_streams_sse_without_buffering() -> None:
    """逐帧下发依赖网关配置：删掉这条 location 或把它排到通用块之后，客户端只会看到最后一帧。"""
    text = (REPO_ROOT / "deploy" / "nginx.conf").read_text("utf-8")
    match = re.search(r"location ~ (\^[^\s]+/events\$) \{([^}]*)\}", text)
    assert match, "deploy/nginx.conf 缺少 SSE 专用 location"
    pattern, body = match.groups()

    assert re.compile(pattern).fullmatch("/api/v1/ai-reviews/jobs/8891/events")
    assert re.compile(pattern).fullmatch("/api/v1/ai-reviews/jobs/abc/events") is None
    assert "proxy_buffering off" in body
    # nginx 取第一条匹配的正则 location，顺序放错了这条整块失效。
    assert match.start() < text.index(r"location ~ ^/(api|docs")


def test_worker_is_tuned_for_at_least_once_delivery() -> None:
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.worker_prefetch_multiplier == 1
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert celery_app.conf.task_default_queue == "default"
    # 贵的模型调用单独限流；编排任务不限，否则一个班要等另一个班。
    assert tasks.review_item.rate_limit == settings.celery_review_rate_limit


def test_backoff_doubles_and_caps() -> None:
    base = settings.celery_retry_backoff_s
    assert tasks._backoff_s(1) == base
    assert tasks._backoff_s(2) == base * 2
    assert tasks._backoff_s(20) == settings.celery_retry_max_backoff_s


# ---------------------------------------------------------------------- 行级任务


def test_review_item_runs_the_pipeline_with_row_context(one_item_job) -> None:
    seen: list[tuple[int, int, int, int]] = []

    @steps.register(JobStage.MODEL_CALL)
    def model_call(ctx: steps.StepContext) -> None:
        seen.append((ctx.report_id, ctx.report_version, ctx.experiment_id, ctx.attempts))

    fake = _run_item(one_item_job)
    one_item_job.db.refresh(one_item_job.job)

    assert seen == [(one_item_job.report.id, 1, one_item_job.experiment.id, 1)]
    assert fake.countdowns == []
    assert (one_item_job.job.status, one_item_job.job.progress) == (JobStatus.COMPLETED, 100)


def test_review_item_records_the_stage_it_enters(one_item_job) -> None:
    observed: list[JobStage] = []

    @steps.register(JobStage.EVIDENCE_EXTRACT)
    def extract(ctx: steps.StepContext) -> None:
        # 阶段实现只拿到 ID、用自己的会话取数，所以这里能读到"进入本阶段时作业写的名字"。
        one_item_job.db.refresh(one_item_job.job)
        observed.append(one_item_job.job.stage)

    _run_item(one_item_job)
    one_item_job.db.refresh(one_item_job.job)

    assert observed == [JobStage.EVIDENCE_EXTRACT]
    # 收尾的阶段名由终局判定覆盖：阶段是给进度条看的快照，不参与"这批算没算完"。
    assert one_item_job.job.stage == JobStage.COMPLETED


def test_transient_failure_defers_the_row_and_reschedules(one_item_job) -> None:
    @steps.register(JobStage.MODEL_CALL)
    def model_call(ctx: steps.StepContext) -> None:
        raise steps.StepTransientError("供应商 429")

    fake = _FakeTask()
    with pytest.raises(_Retry):
        _run_item(one_item_job, fake)

    row = _row(one_item_job)
    # 退回 QUEUED 而不是 FAILED：这一份报告还没被判死刑，只是这次没排上。
    assert (row.status, row.attempts) == (JobItemStatus.QUEUED, 1)
    assert (row.error_code, row.started_at) == ("AI_JOB_STEP_FAILED", None)
    # 退避按行上的 attempts 算，重启之后它还在库里。
    assert fake.countdowns == [tasks._backoff_s(1)]


def test_transient_failure_on_the_last_attempt_is_terminal(one_item_job) -> None:
    service = one_item_job.service
    budget = settings.celery_max_retries
    # 先把预算烧到只剩最后一次领取：真实路径里"用完即终局"发生在领取之后。
    for _ in range(budget - 1):
        assert (
            service.claim_item(
                job_id=one_item_job.job.id, item_id=one_item_job.item_id, max_attempts=budget
            )
            is not None
        )
        service.defer_item(item_id=one_item_job.item_id, error_code="AI_JOB_STEP_FAILED")

    @steps.register(JobStage.MODEL_CALL)
    def model_call(ctx: steps.StepContext) -> None:
        raise steps.StepTransientError("供应商 5xx")

    fake = _FakeTask()
    _run_item(one_item_job, fake)
    one_item_job.db.refresh(one_item_job.job)

    assert (_row(one_item_job).status, _row(one_item_job).error_code) == (
        JobItemStatus.FAILED,
        "AI_JOB_RETRY_EXHAUSTED",
    )
    assert fake.countdowns == []  # 不再排下一次
    assert one_item_job.job.status == JobStatus.FAILED


def test_permanent_failure_keeps_the_reason_thrown(one_item_job) -> None:
    @steps.register(JobStage.MODEL_CALL)
    def model_call(ctx: steps.StepContext) -> None:
        # #12 的供应商码原样入库，前端按码分支，不必解析文案。
        raise steps.StepPermanentError("AI_PROVIDER_QUOTA", "配额用尽")

    fake = _run_item(one_item_job)

    assert (_row(one_item_job).status, _row(one_item_job).error_code) == (
        JobItemStatus.FAILED,
        "AI_PROVIDER_QUOTA",
    )
    assert fake.countdowns == []  # 永久失败不重试：重试只是烧配额


def test_unwired_pipeline_fails_instead_of_reporting_success(one_item_job) -> None:
    fake = _run_item(one_item_job)
    one_item_job.db.refresh(one_item_job.job)

    # 阶段一个都没登记（装错包）必须留下失败痕迹，不能交出一个"全部成功"的空批次。
    assert (_row(one_item_job).status, _row(one_item_job).error_code) == (
        JobItemStatus.FAILED,
        "AI_JOB_STEP_UNWIRED",
    )
    assert one_item_job.job.status == JobStatus.FAILED
    assert fake.countdowns == []


def test_unexpected_exception_is_recorded_then_reraised(one_item_job) -> None:
    @steps.register(JobStage.MODEL_CALL)
    def model_call(ctx: steps.StepContext) -> None:
        raise ValueError("阶段实现自己写错了")

    with pytest.raises(ValueError):
        _run_item(one_item_job)

    # 先落终局再上抛：堆栈留在 Worker 日志里，行状态仍然说得出为什么没算完。
    assert (_row(one_item_job).status, _row(one_item_job).error_code) == (
        JobItemStatus.FAILED,
        "AI_JOB_STEP_FAILED",
    )


def test_finished_row_is_not_reprocessed(one_item_job) -> None:
    service = one_item_job.service
    service.claim_item(job_id=one_item_job.job.id, item_id=one_item_job.item_id, max_attempts=99)
    service.finish_item(item_id=one_item_job.item_id, status=JobItemStatus.SUCCEEDED)
    ran: list[str] = []

    @steps.register(JobStage.MODEL_CALL)
    def model_call(ctx: steps.StepContext) -> None:
        ran.append("ran")

    fake = _run_item(one_item_job)

    # acks_late 的重复投递在领取条件前被挡掉：同一份报告不会被评两次。
    assert ran == []
    assert fake.countdowns == []


# ---------------------------------------------------------------------- 编排任务


def test_run_job_fans_out_pending_items(one_item_job, monkeypatch: pytest.MonkeyPatch) -> None:
    stub = _StubItemTask()
    monkeypatch.setattr(tasks, "review_item", stub)

    tasks.run_job.run.__func__(_FakeTask(task_id="celery-orch-1"), one_item_job.job.id)
    one_item_job.db.refresh(one_item_job.job)

    assert stub.dispatched == [(one_item_job.job.id, one_item_job.item_id)]
    assert (one_item_job.job.status, one_item_job.job.celery_task_id) == (
        JobStatus.RUNNING,
        "celery-orch-1",
    )


def test_run_job_skips_rows_out_of_retry_budget(
    one_item_job, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = one_item_job.service
    stub = _StubItemTask()
    monkeypatch.setattr(tasks, "review_item", stub)
    for _ in range(settings.celery_max_retries):
        service.claim_item(
            job_id=one_item_job.job.id,
            item_id=one_item_job.item_id,
            max_attempts=settings.celery_max_retries,
        )
        service.defer_item(item_id=one_item_job.item_id, error_code="AI_JOB_STEP_FAILED")

    tasks.run_job.run.__func__(_FakeTask(), one_item_job.job.id)

    # 预算用尽的行不再展开，否则一个坏报告会被无限重投。
    assert stub.dispatched == []
