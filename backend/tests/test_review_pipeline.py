"""评阅作业状态机：受理、领取、重试、汇总与恢复（issue #10 的验收主体）。

用 SQLite 夹具会话直接驱动 service，不开 broker、不起 Worker：验收要点是"中断后可恢复"，
而恢复的判断依据全在行状态里，所以行状态必须在没有队列的情况下也能被断言。
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from datetime import timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.db.types import utc_now
from app.modules.ai_review import steps
from app.modules.ai_review.models import (
    AiReviewJob,
    AiReviewJobItem,
    JobItemStatus,
    JobStage,
    JobStatus,
)
from app.modules.ai_review.service import AiReviewService
from app.modules.experiments.models import Experiment
from app.modules.reports.models import Report, ReportStatus
from app.modules.teaching.models import TeachingClass
from app.modules.users.models import User


class _Scene:
    """一个有名单的班 + 一个实验 + N 份已提交报告：ai_review 所有入口都要的这点前情。"""

    def __init__(
        self,
        db: Session,
        make_experiment: Callable[..., Experiment],
        make_report: Callable[..., Report],
        teacher: User,
        students: list[User],
        klass: TeachingClass,
        experiment: Experiment,
        reports: list[Report],
    ) -> None:
        self.db = db
        self._make_experiment = make_experiment
        self._make_report = make_report
        self.teacher = teacher
        self.students = students
        self.klass = klass
        self.experiment = experiment
        self.reports = reports
        self.actor = CurrentUser(
            user_id=teacher.id,
            name=teacher.name,
            role=ROLE_TEACHER,
            class_ids=(klass.id,),
        )

    def add_experiment(self) -> Experiment:
        return self._make_experiment(course_id=self.klass.course_id)

    def add_report(self, student: User, *, experiment: Experiment | None = None) -> Report:
        return self._make_report(
            experiment_id=(experiment or self.experiment).id, student_id=student.id
        )


@pytest.fixture
def review_course(db, make_user, make_class, make_experiment, make_report) -> Callable[..., _Scene]:
    """铺一个"一位教师带 N 个学生、每人一份已提交报告"的场景。

    学生一定进名单：评阅范围由班级成员决定，夹具漏掉这一步只会得到 403，而那不是被测意图。
    """

    def factory(*, tag: str, students: int = 1) -> _Scene:
        teacher = make_user(ROLE_TEACHER, email=f"t-{tag}@example.edu.cn")
        student_rows = [
            make_user(ROLE_STUDENT, email=f"s-{tag}-{i}@example.edu.cn") for i in range(students)
        ]
        klass = make_class(teachers=[teacher], students=student_rows)
        experiment = make_experiment(course_id=klass.course_id)
        reports = [
            make_report(experiment_id=experiment.id, student_id=student.id)
            for student in student_rows
        ]
        return _Scene(
            db, make_experiment, make_report, teacher, student_rows, klass, experiment, reports
        )

    return factory


@pytest.fixture(autouse=True)
def _no_steps() -> Iterator[None]:
    """阶段登记表是进程级全局，用例之间必须干净并在结束时还原既有登记。"""
    saved = dict(steps._STEPS)
    steps.clear_steps()
    yield
    steps.clear_steps()
    steps._STEPS.update(saved)


def _admin(user: User) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_ADMIN)


def _items(db: Session, job_id: int) -> list[AiReviewJobItem]:
    return list(
        db.scalars(
            select(AiReviewJobItem)
            .where(AiReviewJobItem.job_id == job_id)
            .order_by(AiReviewJobItem.id)
        ).all()
    )


def _ids(reports: list[Report]) -> list[int]:
    return [report.id for report in reports]


def _submit(
    db: Session, actor: CurrentUser, report_ids: list[int], **kwargs: object
) -> AiReviewJob:
    return AiReviewService(db).submit(actor=actor, report_ids=report_ids, **kwargs)


def _ctx() -> steps.StepContext:
    return steps.StepContext(
        job_id=1, item_id=2, report_id=3, report_version=4, experiment_id=5, attempts=1
    )


# ---------------------------------------------------------------------- 受理


def test_submit_creates_one_row_per_report(review_course, sent_tasks) -> None:
    scene = review_course(tag="rows", students=3)
    db = scene.db

    job = _submit(db, scene.actor, _ids(scene.reports))

    assert job.status == JobStatus.QUEUED
    assert job.total == 3
    assert job.progress == 0
    assert [item.status for item in _items(db, job.id)] == [JobItemStatus.QUEUED] * 3
    # 受理只投一个编排任务：一次请求里发几百条消息，等于让 HTTP 线程为 broker 买单。
    assert sent_tasks == [("ai_review.run_job", (job.id,))]


def test_submit_pins_the_submitted_version(review_course, sent_tasks) -> None:
    scene = review_course(tag="pin")
    db = scene.db
    report = scene.reports[0]
    # 提交过第 4 版，之后又存了第 5 版草稿：评阅必须钉住提交的那一版。
    report.submitted_version = 4
    report.latest_version = 5
    db.commit()

    job = _submit(db, scene.actor, [report.id])

    # 任务跑完后学生又交了新版，旧任务的结果仍要能解释它评的是哪一版。
    assert _items(db, job.id)[0].report_version == 4


def test_submit_rejects_unsubmitted_reports(review_course, sent_tasks) -> None:
    scene = review_course(tag="draft")
    db = scene.db
    draft = scene.reports[0]
    draft.status = ReportStatus.DRAFT
    draft.submitted_version = None
    db.commit()

    with pytest.raises(AppError) as excinfo:
        _submit(db, scene.actor, [draft.id])

    # 没提交过的报告没有可评的内容；报"不存在或未提交"，而不是悄悄建一个空跑的任务。
    assert excinfo.value.code == "AI_JOB_REPORTS_NOT_FOUND"
    assert excinfo.value.details == {"report_ids": [draft.id]}
    assert sent_tasks == []


def test_submit_rejects_reports_outside_scope(review_course, sent_tasks) -> None:
    scene = review_course(tag="scope")
    outsider = review_course(tag="scope-foreign")
    hidden = outsider.reports[0]

    with pytest.raises(AppError) as excinfo:
        _submit(scene.db, scene.actor, [hidden.id])

    assert excinfo.value.code == "AUTH_FORBIDDEN"
    # 越界要指名是哪几份，并且整体拒绝：悄悄少评几份是最难发现的那类错。
    assert excinfo.value.details == {"report_ids": [hidden.id]}
    assert sent_tasks == []


def test_submit_reports_missing_and_mixed_experiments(review_course, sent_tasks) -> None:
    scene = review_course(tag="mix")
    db = scene.db
    other_experiment = scene.add_experiment()
    second = scene.add_report(scene.students[0], experiment=other_experiment)

    with pytest.raises(AppError) as missing:
        _submit(db, scene.actor, [scene.reports[0].id, 999_999])
    assert missing.value.code == "AI_JOB_REPORTS_NOT_FOUND"

    with pytest.raises(AppError) as mixed:
        _submit(db, scene.actor, [scene.reports[0].id, second.id])
    assert mixed.value.code == "COMMON_VALIDATION_ERROR"
    assert mixed.value.details == {
        "experiment_ids": sorted([scene.experiment.id, other_experiment.id])
    }
    assert sent_tasks == []


def test_same_idempotency_key_returns_the_same_job(review_course, sent_tasks) -> None:
    scene = review_course(tag="idem")
    db = scene.db
    service = AiReviewService(db)

    first = service.submit(
        actor=scene.actor, report_ids=[scene.reports[0].id], idempotency_key="6f1c-0001"
    )
    replay = service.submit(
        actor=scene.actor, report_ids=[scene.reports[0].id], idempotency_key="6f1c-0001"
    )

    assert replay.id == first.id
    # 重放不再投队列，否则前端的重试按钮会变成重复计费开关。
    assert sent_tasks == [("ai_review.run_job", (first.id,))]


def test_idempotency_key_owned_by_another_account_conflicts(review_course, sent_tasks) -> None:
    scene = review_course(tag="key")
    other = review_course(tag="key-other")
    service = AiReviewService(scene.db)
    service.submit(
        actor=scene.actor, report_ids=[scene.reports[0].id], idempotency_key="shared-key"
    )

    with pytest.raises(AppError) as excinfo:
        # 管理员本来看得见一切，但也不能占用别人的键：键是"同一件事"的证据，不是权限凭证。
        service.submit(
            actor=_admin(other.teacher),
            report_ids=[scene.reports[0].id],
            idempotency_key="shared-key",
        )
    assert excinfo.value.code == "AI_JOB_IDEMPOTENCY_CONFLICT"
    assert excinfo.value.details == {"idempotency_key": "shared-key"}


# ---------------------------------------------------------------------- 领取与汇总


def test_claim_is_exclusive_and_bounded_by_attempts(review_course, sent_tasks) -> None:
    scene = review_course(tag="claim")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    item = _items(db, job.id)[0]
    service = AiReviewService(db)

    claimed = service.claim_item(job_id=job.id, item_id=item.id, max_attempts=3)
    assert claimed is not None
    assert (claimed.attempts, claimed.experiment_id) == (1, scene.experiment.id)

    # 第二次领取同一行必须失败：重复投递在 acks_late 下是常态，不是异常。
    assert service.claim_item(job_id=job.id, item_id=item.id, max_attempts=3) is None

    service.finish_item(item_id=item.id, status=JobItemStatus.SUCCEEDED)
    # 已成功的行永远不再被领，即便重试预算还有剩余。
    assert service.claim_item(job_id=job.id, item_id=item.id, max_attempts=3) is None


def test_progress_and_terminal_status_from_row_states(review_course, sent_tasks) -> None:
    scene = review_course(tag="prog", students=4)
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)
    items = _items(db, job.id)

    service.claim_item(job_id=job.id, item_id=items[0].id, max_attempts=3)
    service.finish_item(item_id=items[0].id, status=JobItemStatus.SUCCEEDED)
    db.refresh(job)
    assert (job.status, job.progress, job.succeeded) == (JobStatus.RUNNING, 25, 1)

    service.finish_item(
        item_id=items[1].id, status=JobItemStatus.FAILED, error_code="AI_JOB_STEP_FAILED"
    )
    db.refresh(job)
    # 还有两行没跑完，此时不能给终局：进度只到 50。
    assert (job.status, job.progress, job.failed) == (JobStatus.RUNNING, 50, 1)

    for item in items[2:]:
        service.finish_item(item_id=item.id, status=JobItemStatus.SUCCEEDED)
    db.refresh(job)
    assert (job.status, job.stage) == (JobStatus.PARTIAL_FAILED, JobStage.COMPLETED)
    assert job.progress == 100
    assert job.error_code == "AI_JOB_STEP_FAILED"
    assert job.finished_at is not None


def test_all_failed_job_reports_failed_not_partial(review_course, sent_tasks) -> None:
    scene = review_course(tag="allfail")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)

    service.finish_item(
        item_id=_items(db, job.id)[0].id,
        status=JobItemStatus.FAILED,
        error_code="AI_JOB_RETRY_EXHAUSTED",
    )
    db.refresh(job)
    assert (job.status, job.stage) == (JobStatus.FAILED, JobStage.FAILED)
    assert job.error_code == "AI_JOB_RETRY_EXHAUSTED"


# ---------------------------------------------------------------------- 阶段登记表


def test_pipeline_walks_registered_stages_in_order() -> None:
    seen: list[str] = []

    @steps.register(JobStage.EVIDENCE_EXTRACT)
    def extract(ctx: steps.StepContext) -> None:
        seen.append(f"extract:{ctx.report_id}")

    @steps.register(JobStage.MATERIAL_PARSE)
    def parse(ctx: steps.StepContext) -> None:
        seen.append(f"parse:{ctx.report_id}")

    stages: list[JobStage] = []
    steps.run_pipeline(_ctx(), stages.append)

    # 登记顺序不影响执行顺序，流水线顺序由 PIPELINE 说了算。
    assert seen == ["parse:3", "extract:3"]
    assert stages == [JobStage.MATERIAL_PARSE, JobStage.EVIDENCE_EXTRACT]
    assert steps.wired_stages() == (JobStage.MATERIAL_PARSE, JobStage.EVIDENCE_EXTRACT)


def test_pipeline_refuses_to_report_success_when_nothing_is_registered() -> None:
    with pytest.raises(steps.StepPermanentError) as excinfo:
        steps.run_pipeline(_ctx(), lambda stage: None)
    # 一个阶段都没登记 = 装错了包。这种情况报成功比报失败危险得多。
    assert excinfo.value.reason == "AI_JOB_STEP_UNWIRED"


def test_double_registration_keeps_the_first_stage_implementation() -> None:
    calls: list[str] = []

    @steps.register(JobStage.MODEL_CALL)
    def first(ctx: steps.StepContext) -> None:
        calls.append("first")

    with pytest.raises(RuntimeError, match="MODEL_CALL"):

        @steps.register(JobStage.MODEL_CALL)
        def second(ctx: steps.StepContext) -> None:
            calls.append("second")

    # 重复登记必须当场报错，而且不能把先登记的实现悄悄换掉。
    assert steps.wired_stages() == (JobStage.MODEL_CALL,)
    steps.run_pipeline(_ctx(), lambda stage: None)
    assert calls == ["first"]


# ---------------------------------------------------------------------- 恢复


def test_resume_replays_only_unattended_rows(review_course, sent_tasks) -> None:
    scene = review_course(tag="resume", students=3)
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)
    items = _items(db, job.id)
    # 模拟 Worker 被 kill -9：一行算完、一行卡在 RUNNING、一行还没开始。
    service.claim_item(job_id=job.id, item_id=items[0].id, max_attempts=3)
    service.finish_item(item_id=items[0].id, status=JobItemStatus.SUCCEEDED)
    service.claim_item(job_id=job.id, item_id=items[1].id, max_attempts=3)
    sent_tasks.clear()

    outcome = service.resume(actor=scene.actor, job_id=job.id, max_attempts=3, stale_after_s=900)

    # 刚被领取的那行还在时间窗口内，恢复不碰它：重排会让同一份报告被评两次。
    assert outcome.skipped_in_flight == 1
    assert outcome.skipped_succeeded == 1
    assert outcome.replayed == (items[2].id,)
    assert sent_tasks == [("ai_review.review_item", (job.id, items[2].id))]


def test_resume_reclaims_rows_left_running_past_the_deadline(review_course, sent_tasks) -> None:
    scene = review_course(tag="stale")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)
    item = _items(db, job.id)[0]
    service.claim_item(job_id=job.id, item_id=item.id, max_attempts=3)
    # 把这一行的开始时间推到陈旧窗口之外，等价于"Worker 早就没了"。
    item.started_at = utc_now() - timedelta(seconds=3600)
    db.commit()
    sent_tasks.clear()

    outcome = service.resume(actor=scene.actor, job_id=job.id, max_attempts=3, stale_after_s=900)

    assert outcome.replayed == (item.id,)
    db.refresh(item)
    # attempts 保留原值：恢复不等于给这一行重新发一次预算。
    assert (item.status, item.attempts) == (JobItemStatus.QUEUED, 1)
    assert sent_tasks == [("ai_review.review_item", (job.id, item.id))]


def test_resume_gives_up_when_nothing_can_be_replayed(review_course, sent_tasks) -> None:
    scene = review_course(tag="done")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)
    service.finish_item(item_id=_items(db, job.id)[0].id, status=JobItemStatus.SUCCEEDED)

    with pytest.raises(AppError) as excinfo:
        service.resume(actor=scene.actor, job_id=job.id, max_attempts=3, stale_after_s=900)
    assert excinfo.value.code == "AI_JOB_NOT_RESUMABLE"
    # 409 之外什么都没发生：一个算完的批次不该因为多点了一次"恢复"又跑一遍。
    assert sent_tasks == [("ai_review.run_job", (job.id,))]


def test_resume_does_not_replay_rows_out_of_retry_budget(review_course, sent_tasks) -> None:
    scene = review_course(tag="budget")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)
    item = _items(db, job.id)[0]
    # 三轮"领取 → 暂时失败退回"，把这一行的重试预算正好用完。
    for _ in range(3):
        assert service.claim_item(job_id=job.id, item_id=item.id, max_attempts=3) is not None
        service.defer_item(item_id=item.id, error_code="AI_JOB_STEP_FAILED")
    service.finish_item(
        item_id=item.id, status=JobItemStatus.FAILED, error_code="AI_JOB_RETRY_EXHAUSTED"
    )

    with pytest.raises(AppError) as excinfo:
        service.resume(actor=scene.actor, job_id=job.id, max_attempts=3, stale_after_s=900)
    assert excinfo.value.code == "AI_JOB_NOT_RESUMABLE"
    assert excinfo.value.details == {"job_id": job.id, "status": "FAILED"}
    db.refresh(item)
    assert item.attempts == 3


# ---------------------------------------------------------------------- 可见性与快照


def test_admin_sees_every_job_and_teacher_only_their_own(review_course, sent_tasks) -> None:
    scene = review_course(tag="own")
    other = review_course(tag="own-other")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)

    assert service.get_visible(actor=_admin(other.teacher), job_id=job.id).id == job.id
    # 同班同事也不行：批量任务里混着几个班的学生，按课程放开等于互看评阅口径。
    with pytest.raises(AppError) as excinfo:
        service.get_visible(actor=other.actor, job_id=job.id)
    assert excinfo.value.code == "AUTH_FORBIDDEN"
    assert excinfo.value.details == {"job_id": job.id}


def test_snapshot_shape_matches_the_stream_payload(review_course, sent_tasks) -> None:
    scene = review_course(tag="snap")
    db = scene.db
    job = _submit(db, scene.actor, _ids(scene.reports))
    service = AiReviewService(db)

    payload = service.snapshot(job_id=job.id).model_dump(mode="json")

    assert payload["id"] == job.id
    assert payload["status"] == "QUEUED"
    assert payload["error_code"] is None
    # 时间必须是规范第 5 节的定宽毫秒 Z 结尾；SSE 帧与 REST 快照共用这份序列化。
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", payload["updated_at"])
    assert service.snapshot(job_id=999_999) is None
