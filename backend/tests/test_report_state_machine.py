"""报告状态机与版本轨迹（issue #9 的验收主体）。

三层断言，因为这三件事的失败方式不同：

- **业务边**：``submit / draft / withdraw / rollback / return / confirm / reparse`` 的状态守卫
  逐状态点名。全表覆盖是唯一能挡住"给某个状态开了条没声明的边"的写法——那种改动的症状是
  教师面前出现一份永远定不下结论的报告。
- **版本事实**：提交钉不可变快照、回滚把旧正文往前复制、自动保存在合并窗口内原地更新，
  历史一行都不删。
- **异常标记**：重复提交与解析失败叠在状态之上（``report_anomalies``），不进状态列。

不起队列、不开 broker：状态推进的判断依据全在行上，所以行状态必须能在没有 Worker 的情况下断言。
队列侧的 ``SUBMITTED → PARSING → AWAITING_REVIEW`` 由 ``test_report_parse.py`` 负责。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.db.audit import OperationLog
from app.db.types import utc_now
from app.modules.experiments.models import Experiment, ExperimentStatus
from app.modules.reports import service as service_module
from app.modules.reports.errors import ReportErrorCode
from app.modules.reports.models import (
    AnomalyStatus,
    Report,
    ReportAnomaly,
    ReportAnomalyKind,
    ReportSource,
    ReportStatus,
    ReportSubmission,
    ReportVersion,
    VersionKind,
)
from app.modules.reports.parsing import ParseOutcome
from app.modules.reports.service import (
    EDITABLE_STATES,
    TASK_PROCESS_SUBMISSION,
    TRANSITIONS,
    ReportService,
)

A_TEXT: dict[str, object] = {
    "sections": {
        "purpose": {"text": "实验目的：掌握单稳态触发器的参数计算方法，观察输出脉宽随 RC 的变化"},
        "result": {"text": "实验结论：实测脉宽与理论值偏差 3.3%，在允许的元件误差范围内"},
    }
}
B_TEXT: dict[str, object] = {
    "sections": {
        "purpose": {"text": "实验目的：用示波器观察李萨如图形，并由图形的切点数推算频率比"},
        "result": {"text": "实验结论：频率比为 2:1 时图形稳定，横向与纵向灵敏度需分别校准"},
    }
}

#: 契约冻结的重复提交文案（docs/api-contract-draft.md 第 12 节）。
SUBMIT_FIRST = "该报告已提交，如需修改请先撤回"


@pytest.fixture
def patch_settings(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Settings]:
    """换掉 service 读到的阈值。

    不动环境变量：``get_settings`` 是进程级缓存，改环境会让同一次运行里的其他用例看到别的配置。
    """

    def factory(**overrides: object) -> Settings:
        merged = get_settings().model_copy(update=overrides)
        monkeypatch.setattr(service_module, "get_settings", lambda: merged)
        return merged

    return factory


@pytest.fixture
def scenes(
    db: Session,
    make_user: Callable[..., Any],
    make_class: Callable[..., Any],
    make_experiment: Callable[..., Experiment],
    make_template: Callable[..., Any],
) -> Callable[..., SimpleNamespace]:
    """学生、任课教师、已下发且模板已确认的实验任务；``students=`` 决定名单人数。"""

    def factory(
        *,
        status: str = ExperimentStatus.PUBLISHED,
        due_at: datetime | None = None,
        students: int = 1,
    ) -> SimpleNamespace:
        student_rows = [make_user(ROLE_STUDENT) for _ in range(students)]
        teacher = make_user(ROLE_TEACHER)
        klass = make_class(students=student_rows, teachers=[teacher])
        experiment = make_experiment(
            course_id=klass.course_id, status=status, class_ids=[klass.id], due_at=due_at
        )
        template = make_template(experiment_id=experiment.id)
        return SimpleNamespace(
            db=db,
            make_user=make_user,
            students=student_rows,
            student=student_rows[0],
            teacher=teacher,
            klass=klass,
            experiment=experiment,
            template=template,
            actor=_student(student_rows[0]),
            reviewer=_teacher(teacher, klass),
        )

    return factory


def _student(user) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_STUDENT)


def _teacher(user, klass) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_TEACHER, class_ids=(klass.id,))


def _admin(user) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_ADMIN)


def _rows(db: Session, report_id: int) -> list[ReportVersion]:
    return list(
        db.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report_id)
            .order_by(ReportVersion.version)
        ).all()
    )


def _anomalies(db: Session, report_id: int) -> list[ReportAnomaly]:
    return list(
        db.scalars(
            select(ReportAnomaly)
            .where(ReportAnomaly.report_id == report_id)
            .order_by(ReportAnomaly.id)
        ).all()
    )


def _trace(db: Session, report_id: int) -> list[OperationLog]:
    return list(
        db.scalars(
            select(OperationLog)
            .where(OperationLog.target_type == "report", OperationLog.target_id == report_id)
            .order_by(OperationLog.id)
        ).all()
    )


def _last_version(db: Session, report: Report) -> ReportVersion:
    row = db.scalars(
        select(ReportVersion)
        .where(ReportVersion.report_id == report.id)
        .order_by(ReportVersion.version.desc())
        .limit(1)
    ).first()
    assert row is not None
    return row


def _backdate(db: Session, report: Report, *, seconds: int) -> ReportVersion:
    """把最近一版的"最近保存时间"往前挪：合并窗口与草稿限流都以它为准。"""
    row = _last_version(db, report)
    row.updated_at = utc_now() - timedelta(seconds=seconds)
    db.commit()
    db.expire_all()
    return row


def _opened(sc: SimpleNamespace) -> tuple[ReportService, Report]:
    """create + 一次自动保存：状态机的可编辑起点由真实入口建立，而不是夹具硬塞。"""
    service = ReportService(sc.db)
    report = service.create(actor=sc.actor, experiment_id=sc.experiment.id, title="单稳态触发器")
    service.save_draft(actor=sc.actor, report_id=report.id, content=A_TEXT)
    return service, report


def _seeded(make_report: Callable[..., Report], sc: SimpleNamespace, state: ReportStatus) -> Report:
    """把报告直接摆到指定状态，并备齐该状态本该有的事实。

    交出去之后的状态才有 ``submitted_version``：重新解析与重复提交的判定都读它，
    没交过的状态留空，才不会把"从没提交过"测成"可以重排"。
    """
    submitted = state not in {ReportStatus.DRAFT, ReportStatus.RETURNED, ReportStatus.WITHDRAWN}
    report = make_report(
        experiment_id=sc.experiment.id,
        student_id=sc.student.id,
        status=ReportStatus.DRAFT,
        version=0,
    )
    ReportService(sc.db).save_draft(actor=sc.actor, report_id=report.id, content=A_TEXT)
    report = sc.db.get(Report, report.id)
    assert report is not None
    if submitted:
        report.submitted_version = report.latest_version
        report.submitted_at = utc_now() - timedelta(days=1)
    report.status = state
    sc.db.commit()
    sc.db.expire_all()
    return report


def _error(code: str) -> _ExpectError:
    """短写法：断言错误码本身，消息与 details 在需要它的用例里单独点。"""
    return _ExpectError(code)


class _ExpectError:
    def __init__(self, code: str) -> None:
        self.code = code
        self.caught: AppError | None = None

    def __enter__(self) -> _ExpectError:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        assert exc_type is AppError, f"期望 {self.code}，实际抛出 {exc_type}"
        assert isinstance(exc, AppError)
        assert exc.code == self.code, f"期望 {self.code}，实际 {exc.code}：{exc.message}"
        self.caught = exc
        return True


# ---------------------------------------------------------------------- 提交


def test_submit_pins_a_snapshot_and_enqueues_parsing(scenes, sent_tasks) -> None:
    sc = scenes()
    service, report = _opened(sc)

    submitted = service.submit(actor=sc.actor, report_id=report.id)

    assert submitted.status is ReportStatus.SUBMITTED
    assert submitted.submitted_version == 2
    assert submitted.submitted_at is not None
    assert submitted.source is ReportSource.ONLINE
    # 草稿版与提交版分两行：学生之后怎么改，都改不掉"交上去的那一版"。
    assert [row.kind for row in _rows(sc.db, report.id)] == [
        VersionKind.DRAFT,
        VersionKind.SUBMISSION,
    ]
    event = sc.db.scalars(select(ReportSubmission)).one()
    assert (event.report_id, event.version, event.submitted_by) == (report.id, 2, sc.student.id)
    assert sent_tasks == [(TASK_PROCESS_SUBMISSION, (report.id,))]


def test_submit_rejects_empty_content(scenes) -> None:
    sc = scenes()
    service = ReportService(sc.db)
    report = service.create(actor=sc.actor, experiment_id=sc.experiment.id, title=None)

    with _error(ReportErrorCode.CONTENT_EMPTY.value):
        service.submit(actor=sc.actor, report_id=report.id)


def test_second_submit_answers_with_the_frozen_message(scenes) -> None:
    """重复提交用契约冻结的那句提示，而不是泛泛的状态冲突。

    它是这批接口里最容易被网络重试撞上的一种；答"状态不允许"只会让学生再点一次提交。
    """
    sc = scenes()
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)

    with _error(ReportErrorCode.ALREADY_SUBMITTED.value) as caught:
        service.submit(actor=sc.actor, report_id=report.id)

    error = caught.caught
    assert error is not None
    assert error.status_code == 409
    assert error.message == SUBMIT_FIRST
    assert error.details["status"] == ReportStatus.SUBMITTED.value
    # AppError.details 不过 pydantic，直接进 JSONResponse，所以时间必须是文本。
    assert isinstance(error.details["submitted_at"], str)


@pytest.mark.parametrize(
    "state",
    [
        ReportStatus.SUBMITTED,
        ReportStatus.PARSING,
        ReportStatus.AWAITING_REVIEW,
        ReportStatus.CONFIRMED,
        ReportStatus.PUBLISHED,
    ],
)
def test_every_state_past_submission_says_the_same(
    state: ReportStatus, scenes, make_report
) -> None:
    """交出去之后的五个状态答同一句"先撤回"：逐状态写分支迟早漏一个。"""
    sc = scenes()
    report = _seeded(make_report, sc, state)

    with _error(ReportErrorCode.ALREADY_SUBMITTED.value) as caught:
        ReportService(sc.db).submit(actor=sc.actor, report_id=report.id)
    assert caught.caught is not None
    assert caught.caught.message == SUBMIT_FIRST


def test_archived_experiment_is_not_open(scenes) -> None:
    sc = scenes()
    service, report = _opened(sc)
    sc.experiment.status = ExperimentStatus.ARCHIVED
    sc.db.commit()

    with _error(ReportErrorCode.EXPERIMENT_NOT_OPEN.value) as caught:
        service.submit(actor=sc.actor, report_id=report.id)
    assert caught.caught is not None
    assert caught.caught.details["status"] == ExperimentStatus.ARCHIVED.value


def test_closed_experiment_is_not_open(scenes) -> None:
    sc = scenes(status=ExperimentStatus.CLOSED)
    service, report = _opened(sc)

    with _error(ReportErrorCode.EXPERIMENT_NOT_OPEN.value):
        service.submit(actor=sc.actor, report_id=report.id)


def test_deadline_blocks_online_submission(scenes) -> None:
    sc = scenes(due_at=utc_now() - timedelta(days=1))
    service, report = _opened(sc)

    with _error(ReportErrorCode.DEADLINE_PASSED.value) as caught:
        service.submit(actor=sc.actor, report_id=report.id)
    assert caught.caught is not None
    assert caught.caught.details["due_at"] is not None


def test_returned_report_is_accepted_after_the_deadline(scenes) -> None:
    """退回即教师约定的修改窗口，拿截止堵死它会得到一个谁也完不成的状态。"""
    sc = scenes(due_at=utc_now() - timedelta(days=1))
    service, report = _opened(sc)
    report.status = ReportStatus.RETURNED
    sc.db.commit()

    assert service.submit(actor=sc.actor, report_id=report.id).status is ReportStatus.SUBMITTED


def test_withdrawn_report_can_be_resubmitted_by_its_owner(scenes) -> None:
    sc = scenes()
    service, report = _opened(sc)
    service.withdraw(actor=sc.actor, report_id=report.id)

    assert service.submit(actor=sc.actor, report_id=report.id).status is ReportStatus.SUBMITTED


def test_other_students_report_is_not_writable(scenes) -> None:
    """越出归属一律 AUTH_FORBIDDEN，不说"存在但不可写"（#6 的口径）。"""
    sc = scenes(students=2)
    service, report = _opened(sc)
    other = _student(sc.students[1])

    for call in (
        lambda: service.submit(actor=other, report_id=report.id),
        lambda: service.save_draft(actor=other, report_id=report.id, content=B_TEXT),
        lambda: service.withdraw(actor=other, report_id=report.id),
    ):
        with _error(ErrorCode.FORBIDDEN.value):
            call()


# ---------------------------------------------------------------------- 幂等


def test_idempotency_key_replays_the_first_submission(scenes, sent_tasks) -> None:
    """断言"没多出一版"而不是"响应长得一样"——重试的后果本来就该在库上看。"""
    sc = scenes()
    service, report = _opened(sc)
    first = service.submit(actor=sc.actor, report_id=report.id, idempotency_key="sub-1")
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    service.withdraw(actor=sc.actor, report_id=report.id)

    replayed = service.submit(actor=sc.actor, report_id=report.id, idempotency_key="sub-1")

    assert replayed.submitted_version == first.submitted_version
    assert replayed.status is ReportStatus.WITHDRAWN
    assert len(_rows(sc.db, report.id)) == 2
    assert sc.db.query(ReportSubmission).count() == 1
    # 回放不重投：那一版已经在管线里了。
    assert sent_tasks == [(TASK_PROCESS_SUBMISSION, (report.id,))]


def test_idempotency_key_is_not_shared_between_students(scenes) -> None:
    sc = scenes(students=2)
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id, idempotency_key="mine")

    other = _student(sc.students[1])
    theirs = service.create(actor=other, experiment_id=sc.experiment.id, title=None)
    service.save_draft(actor=other, report_id=theirs.id, content=A_TEXT)

    with _error(ReportErrorCode.IDEMPOTENCY_CONFLICT.value):
        service.submit(actor=other, report_id=theirs.id, idempotency_key="mine")


# ---------------------------------------------------------------------- 草稿合并与限流


def test_autosave_coalesces_inside_the_snapshot_window(scenes) -> None:
    """窗口内原地更新同一行：一次两小时的编写留几行草稿，而不是几千行。"""
    sc = scenes()
    service, report = _opened(sc)
    _backdate(sc.db, report, seconds=30)

    outcome = service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)

    assert outcome.coalesced is True
    assert outcome.version == 1
    assert report.latest_version == 1
    rows = _rows(sc.db, report.id)
    assert len(rows) == 1
    assert rows[0].content == B_TEXT
    assert rows[0].kind is VersionKind.DRAFT


def test_autosave_opens_a_new_version_outside_the_window(scenes, patch_settings) -> None:
    """超窗切新版：相隔很久的两次保存往往是两个写作阶段，得把间隔留在历史上。"""
    sc = scenes()
    settings = patch_settings(report_draft_min_interval_s=0)
    service, report = _opened(sc)
    _backdate(sc.db, report, seconds=settings.report_draft_snapshot_interval_s + 60)

    outcome = service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)

    assert outcome.coalesced is False
    assert outcome.version == 2
    assert [row.kind for row in _rows(sc.db, report.id)] == [
        VersionKind.DRAFT,
        VersionKind.DRAFT,
    ]


def test_autosave_throttles_a_second_write_with_retry_after(scenes, patch_settings) -> None:
    sc = scenes()
    patch_settings(report_draft_min_interval_s=120)
    service, report = _opened(sc)

    with _error(ErrorCode.RATE_LIMITED.value) as caught:
        service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)

    error = caught.caught
    assert error is not None
    assert error.status_code == 429
    assert error.details["retry_after"] >= 1
    # 限流给的是退避时间而不是业务失败：编辑器据此决定下一次什么时候存。
    assert error.headers == {"Retry-After": str(error.details["retry_after"])}
    assert len(_rows(sc.db, report.id)) == 1


def test_oversized_content_is_a_validation_error(scenes, patch_settings) -> None:
    sc = scenes()
    patch_settings(report_content_max_bytes=64)
    service = ReportService(sc.db)
    report = service.create(actor=sc.actor, experiment_id=sc.experiment.id, title=None)

    with _error(ErrorCode.VALIDATION_ERROR.value) as caught:
        service.save_draft(actor=sc.actor, report_id=report.id, content={"t": "字" * 200})
    assert caught.caught is not None
    assert caught.caught.details["fields"][0]["type"] == "content_too_large"


# ---------------------------------------------------------------------- 撤回、回滚、退回、确认


def test_withdraw_before_submission_and_twice_is_harmless(scenes) -> None:
    sc = scenes()
    service, report = _opened(sc)

    withdrawn = service.withdraw(actor=sc.actor, report_id=report.id)
    again = service.withdraw(actor=sc.actor, report_id=report.id)

    assert withdrawn.status is ReportStatus.WITHDRAWN
    assert again.status is ReportStatus.WITHDRAWN
    # 第二次是同一事实的重述，轨迹里不该多出一条撤回。
    assert [row.action for row in _trace(sc.db, report.id)].count("report.withdraw") == 1


def test_withdraw_rejected_once_the_report_left_for_review(scenes) -> None:
    """正在算与已定论的报告不能由学生撤回，否则评阅工作会被甩掉。"""
    sc = scenes()
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)

    with _error(ReportErrorCode.STATE_INVALID.value) as caught:
        service.withdraw(actor=sc.actor, report_id=report.id)
    assert caught.caught is not None
    assert caught.caught.details["action"] == "withdraw"


def test_rollback_copies_the_old_body_forward(scenes, patch_settings) -> None:
    """回滚往前复制一版，不删历史：教师要看的是完整写作过程，不是学生的后悔。"""
    sc = scenes()
    settings = patch_settings(report_draft_min_interval_s=0)
    service, report = _opened(sc)
    _backdate(sc.db, report, seconds=settings.report_draft_snapshot_interval_s + 60)
    service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)

    rolled = service.rollback(actor=sc.actor, report_id=report.id, to_version=1)

    rows = _rows(sc.db, report.id)
    assert [row.kind for row in rows] == [
        VersionKind.DRAFT,
        VersionKind.DRAFT,
        VersionKind.ROLLBACK,
    ]
    assert [row.version for row in rows] == [1, 2, 3]
    assert rolled.latest_version == 3
    assert rolled.status is ReportStatus.DRAFT
    assert rows[-1].content == rows[0].content
    assert rows[-1].content_hash == rows[0].content_hash


def test_rollback_to_missing_version(scenes) -> None:
    sc = scenes()
    service, report = _opened(sc)

    with _error(ReportErrorCode.VERSION_NOT_FOUND.value):
        service.rollback(actor=sc.actor, report_id=report.id, to_version=99)


def test_return_moves_an_awaiting_report_back_to_the_student(scenes, make_report) -> None:
    sc = scenes()
    report = _seeded(make_report, sc, ReportStatus.AWAITING_REVIEW)

    returned = ReportService(sc.db).return_to_student(
        actor=sc.reviewer, report_id=report.id, note="数据表缺单位"
    )

    assert returned.status is ReportStatus.RETURNED
    assert returned.returned_at is not None


def test_return_rejected_while_parsing(scenes, make_report) -> None:
    """解析中不退：那一版马上要有结果，中途退回会得到"退了又变回待复核"的怪状态。"""
    sc = scenes()
    report = _seeded(make_report, sc, ReportStatus.PARSING)

    with _error(ReportErrorCode.STATE_INVALID.value) as caught:
        ReportService(sc.db).return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    assert caught.caught is not None
    assert caught.caught.details["action"] == "return"


def test_confirm_needs_a_conclusion_to_be_pending(scenes, make_report) -> None:
    sc = scenes()
    report = _seeded(make_report, sc, ReportStatus.SUBMITTED)

    with _error(ReportErrorCode.STATE_INVALID.value) as caught:
        ReportService(sc.db).confirm(actor=sc.reviewer, report_id=report.id)
    assert caught.caught is not None
    assert caught.caught.details["action"] == "confirm"


def test_confirm_takes_the_report_out_of_the_queue(scenes, make_report) -> None:
    sc = scenes()
    report = _seeded(make_report, sc, ReportStatus.AWAITING_REVIEW)

    confirmed = ReportService(sc.db).confirm(actor=sc.reviewer, report_id=report.id)

    assert confirmed.status is ReportStatus.CONFIRMED


def test_student_cannot_do_reviewer_actions(scenes, make_report) -> None:
    """路由有 require_roles，这里守的是没有路由的调用方：#16/#17 会从自己的 service 调进来。"""
    sc = scenes(students=2)
    mine = _seeded(make_report, sc, ReportStatus.AWAITING_REVIEW)
    service = ReportService(sc.db)
    outsider = _student(sc.students[1])

    for call in (
        lambda: service.return_to_student(actor=outsider, report_id=mine.id, note=None),
        lambda: service.confirm(actor=outsider, report_id=mine.id),
        lambda: service.reparse(actor=outsider, report_id=mine.id),
    ):
        with _error(ErrorCode.FORBIDDEN.value):
            call()


def test_reparse_resets_the_budget_and_requeues(scenes, make_report, sent_tasks) -> None:
    """重新解析是解析异常的唯一恢复入口，也是 #11 上线后补算历史导入报告的动作。"""
    sc = scenes()
    report = _seeded(make_report, sc, ReportStatus.AWAITING_REVIEW)
    report.parse_attempts = 3
    sc.db.commit()
    sent_tasks.clear()

    reparsed = ReportService(sc.db).reparse(actor=sc.reviewer, report_id=report.id)

    assert reparsed.status is ReportStatus.SUBMITTED
    assert reparsed.parse_attempts == 0
    assert sent_tasks == [(TASK_PROCESS_SUBMISSION, (report.id,))]


def test_reparse_rejects_reports_that_never_submitted(scenes, make_report) -> None:
    """没交过的报告没有可解析的版本，重排等于让 Worker 去猜要算哪一版。"""
    sc = scenes()
    report = make_report(experiment_id=sc.experiment.id, student_id=sc.student.id, status="DRAFT")

    with _error(ReportErrorCode.STATE_INVALID.value) as caught:
        ReportService(sc.db).reparse(actor=sc.reviewer, report_id=report.id)
    assert caught.caught is not None
    assert caught.caught.details["action"] == "reparse"


def test_reparse_rejects_a_confirmed_report(scenes, make_report) -> None:
    """已确认的报告要先由 #17 撤销结论，重新解析不该绕过它。"""
    sc = scenes()
    report = _seeded(make_report, sc, ReportStatus.CONFIRMED)

    with _error(ReportErrorCode.STATE_INVALID.value):
        ReportService(sc.db).reparse(actor=sc.reviewer, report_id=report.id)


# ---------------------------------------------------------------------- 状态机全表


#: ``状态 × 动作`` 的唯一答案表。``OK`` 表示按声明的边推进，其余给错误码；
#: 撤回态对教师不可见，所以教师动作在那里是越权而不是状态冲突。
TABLE: dict[ReportStatus, dict[str, str]] = {
    ReportStatus.DRAFT: {
        "submit": "OK",
        "draft": "OK",
        "withdraw": "OK",
        "rollback": "OK",
        "return": ReportErrorCode.STATE_INVALID.value,
        "confirm": ReportErrorCode.STATE_INVALID.value,
        "reparse": ReportErrorCode.STATE_INVALID.value,
    },
    ReportStatus.SUBMITTED: {
        "submit": ReportErrorCode.ALREADY_SUBMITTED.value,
        "draft": ReportErrorCode.STATE_INVALID.value,
        "withdraw": ReportErrorCode.STATE_INVALID.value,
        "rollback": ReportErrorCode.STATE_INVALID.value,
        "return": "OK",
        "confirm": ReportErrorCode.STATE_INVALID.value,
        # 重排边：回到已提交再进队列，状态值不变。
        "reparse": "SELF",
    },
    ReportStatus.PARSING: {
        "submit": ReportErrorCode.ALREADY_SUBMITTED.value,
        "draft": ReportErrorCode.STATE_INVALID.value,
        "withdraw": ReportErrorCode.STATE_INVALID.value,
        "rollback": ReportErrorCode.STATE_INVALID.value,
        "return": ReportErrorCode.STATE_INVALID.value,
        "confirm": ReportErrorCode.STATE_INVALID.value,
        "reparse": ReportErrorCode.STATE_INVALID.value,
    },
    ReportStatus.AWAITING_REVIEW: {
        "submit": ReportErrorCode.ALREADY_SUBMITTED.value,
        "draft": ReportErrorCode.STATE_INVALID.value,
        "withdraw": ReportErrorCode.STATE_INVALID.value,
        "rollback": ReportErrorCode.STATE_INVALID.value,
        "return": "OK",
        "confirm": "OK",
        # 待复核重新进队列时状态值会变（→ SUBMITTED），这条边在 TRANSITIONS 里点过名。
        "reparse": "OK",
    },
    ReportStatus.CONFIRMED: {
        "submit": ReportErrorCode.ALREADY_SUBMITTED.value,
        "draft": ReportErrorCode.STATE_INVALID.value,
        "withdraw": ReportErrorCode.STATE_INVALID.value,
        "rollback": ReportErrorCode.STATE_INVALID.value,
        "return": ReportErrorCode.STATE_INVALID.value,
        "confirm": ReportErrorCode.STATE_INVALID.value,
        "reparse": ReportErrorCode.STATE_INVALID.value,
    },
    ReportStatus.RETURNED: {
        "submit": "OK",
        "draft": "OK",
        "withdraw": "OK",
        "rollback": "OK",
        "return": ReportErrorCode.STATE_INVALID.value,
        "confirm": ReportErrorCode.STATE_INVALID.value,
        "reparse": ReportErrorCode.STATE_INVALID.value,
    },
    ReportStatus.PUBLISHED: {
        "submit": ReportErrorCode.ALREADY_SUBMITTED.value,
        "draft": ReportErrorCode.STATE_INVALID.value,
        "withdraw": ReportErrorCode.STATE_INVALID.value,
        "rollback": ReportErrorCode.STATE_INVALID.value,
        "return": ReportErrorCode.STATE_INVALID.value,
        "confirm": ReportErrorCode.STATE_INVALID.value,
        "reparse": ReportErrorCode.STATE_INVALID.value,
    },
    ReportStatus.WITHDRAWN: {
        "submit": "OK",
        "draft": "OK",
        "withdraw": "SELF",
        "rollback": "OK",
        "return": ErrorCode.FORBIDDEN.value,
        "confirm": ErrorCode.FORBIDDEN.value,
        "reparse": ErrorCode.FORBIDDEN.value,
    },
}

#: 成功时报告应当落到的状态；``SELF`` 表示原地不动，``draft`` 与 ``rollback`` 只动版本。
TARGET: dict[str, ReportStatus] = {
    "submit": ReportStatus.SUBMITTED,
    "withdraw": ReportStatus.WITHDRAWN,
    "return": ReportStatus.RETURNED,
    "confirm": ReportStatus.CONFIRMED,
    "reparse": ReportStatus.SUBMITTED,
}

ACTIONS = ("submit", "draft", "withdraw", "rollback", "return", "confirm", "reparse")


def _run(action: str, service: ReportService, sc: SimpleNamespace, report: Report) -> Report:
    actor = sc.actor if action in {"submit", "draft", "withdraw", "rollback"} else sc.reviewer
    if action == "submit":
        return service.submit(actor=actor, report_id=report.id)
    if action == "draft":
        return service.save_draft(actor=actor, report_id=report.id, content=B_TEXT).report
    if action == "withdraw":
        return service.withdraw(actor=actor, report_id=report.id)
    if action == "rollback":
        return service.rollback(actor=actor, report_id=report.id, to_version=1)
    if action == "return":
        return service.return_to_student(actor=actor, report_id=report.id, note=None)
    if action == "confirm":
        return service.confirm(actor=actor, report_id=report.id)
    return service.reparse(actor=actor, report_id=report.id)


@pytest.mark.parametrize("state", list(ReportStatus))
@pytest.mark.parametrize("action", ACTIONS)
def test_state_machine_has_no_undeclared_edge(
    state: ReportStatus, action: str, scenes, make_report, sent_tasks, patch_settings
) -> None:
    """七动作 × 八状态：要么按声明的边走，要么给出表里那个错误码，不许有第三种答案。

    逐个状态点名是唯一能挡住"给某个状态偷偷开一条边"的写法。
    """
    sc = scenes()
    # 草稿限流与状态机无关：这一层只关心"这一步能不能做"。
    patch_settings(report_draft_min_interval_s=0)
    report = _seeded(make_report, sc, state)
    service = ReportService(sc.db)
    expected = TABLE[state][action]

    if expected in {"OK", "SELF"}:
        moved = _run(action, service, sc, report)
        assert moved.id == report.id
        if action not in TARGET:
            # draft / rollback 只加版本，状态原地不动：改了状态就等于替学生做了决定。
            assert moved.status is state, (state, action, moved.status)
        else:
            assert moved.status is (state if expected == "SELF" else TARGET[action])
        return

    with _error(expected) as caught:
        _run(action, service, sc, report)
    error = caught.caught
    assert error is not None
    if error.code == ReportErrorCode.STATE_INVALID.value:
        assert error.details["action"] == action


def test_table_agrees_with_the_declared_edges() -> None:
    """表与 ``TRANSITIONS`` 必须讲同一个故事，否则文档第 13 节就是一张假图。"""
    for state, outcomes in TABLE.items():
        assert set(outcomes) == set(ACTIONS)
        for action, outcome in outcomes.items():
            # ``SELF`` 是幂等返回或重排回队列，状态值没动，本来就不是一条边；
            # ``draft`` / ``rollback`` 只动版本。两者都不该被当成边写进 TRANSITIONS。
            if action not in TARGET or outcome != "OK":
                continue
            assert TARGET[action] in TRANSITIONS[state], (state, action)
    # 学生可编辑的三个状态正是表里 submit 通过的三个。
    editable = {state for state, row in TABLE.items() if row["submit"] == "OK"}
    assert editable == set(EDITABLE_STATES)


def test_transition_table_covers_every_state() -> None:
    """TRANSITIONS 是状态机的本体：死态、队列边与新增取值都在这里点名。"""
    assert set(TRANSITIONS) == set(ReportStatus)
    assert TRANSITIONS[ReportStatus.PARSING] == frozenset()
    assert TRANSITIONS[ReportStatus.PUBLISHED] == frozenset()
    assert TRANSITIONS[ReportStatus.DRAFT] == frozenset(
        {ReportStatus.SUBMITTED, ReportStatus.WITHDRAWN}
    )
    assert TRANSITIONS[ReportStatus.AWAITING_REVIEW] == frozenset(
        {ReportStatus.CONFIRMED, ReportStatus.RETURNED, ReportStatus.SUBMITTED}
    )
    # 队列侧的 SUBMITTED → PARSING → AWAITING_REVIEW 由领取条件与条件更新负责，
    # 不是调用方能请求的跳转，因此不许出现在业务边里。
    assert all(ReportStatus.PARSING not in edges for edges in TRANSITIONS.values())


# ---------------------------------------------------------------------- 异常标记


def test_duplicate_submission_within_the_window_is_flagged(scenes, patch_settings) -> None:
    """时间过近即判重复，不看内容："刚交完又点一次"本来就是重试。"""
    sc = scenes()
    patch_settings(report_draft_min_interval_s=0)
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)

    service.submit(actor=sc.actor, report_id=report.id)

    rows = _anomalies(sc.db, report.id)
    assert [row.kind for row in rows] == [ReportAnomalyKind.DUPLICATE_SUBMISSION]
    assert rows[0].status is AnomalyStatus.OPEN
    assert rows[0].error_code is None
    assert "距上次提交" in (rows[0].note or "")
    assert report.status is ReportStatus.SUBMITTED


def test_similar_content_outside_the_window_is_still_flagged(scenes, patch_settings) -> None:
    """隔得久但正文没改，同样是重复：判据是"时间或相似度"，不是"时间且相似度"。"""
    sc = scenes()
    patch_settings(
        report_draft_min_interval_s=0, report_duplicate_window_s=1, report_duplicate_similarity=0.5
    )
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    report.submitted_at = utc_now() - timedelta(seconds=10)
    sc.db.commit()

    service.submit(actor=sc.actor, report_id=report.id)

    assert [row.kind for row in _anomalies(sc.db, report.id)] == [
        ReportAnomalyKind.DUPLICATE_SUBMISSION
    ]


def test_different_content_outside_the_window_is_clean(scenes, patch_settings) -> None:
    """改了内容且隔得够久就是正常修改，不该在异常队列里占一行。"""
    sc = scenes()
    patch_settings(
        report_draft_min_interval_s=0, report_duplicate_window_s=1, report_duplicate_similarity=0.9
    )
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    report.submitted_at = utc_now() - timedelta(days=1)
    sc.db.commit()
    service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)

    service.submit(actor=sc.actor, report_id=report.id)

    assert _anomalies(sc.db, report.id) == []


def test_repeated_anomaly_of_one_kind_keeps_a_single_open_row(scenes, patch_settings) -> None:
    """同一类异常只留一条待办：重复判定时补备注，而不是堆第二行一模一样的东西。"""
    sc = scenes()
    patch_settings(report_draft_min_interval_s=0, report_duplicate_window_s=1)
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    for _ in range(3):
        service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
        service.submit(actor=sc.actor, report_id=report.id)

    assert len(_anomalies(sc.db, report.id)) == 1


def test_resolve_keeps_the_anomaly_and_stops_it_being_a_todo(scenes, patch_settings) -> None:
    """异常不消失，只是不再出现在待办里：处理记录本身就是追溯的一部分。"""
    sc = scenes()
    patch_settings(report_draft_min_interval_s=0)
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    service.submit(actor=sc.actor, report_id=report.id)
    anomaly = _anomalies(sc.db, report.id)[0]

    resolved = service.resolve_anomaly(actor=sc.reviewer, anomaly_id=anomaly.id, note="两次同一份")

    assert resolved.status is AnomalyStatus.RESOLVED
    assert resolved.resolved_by == sc.teacher.id
    assert resolved.note == "两次同一份"
    assert service.open_anomalies(report.id) == []
    # 第二次处理不再留痕：处理记录一次就够，重复点"已处理"不该刷出一条新审计。
    again = service.resolve_anomaly(actor=sc.reviewer, anomaly_id=anomaly.id, note=None)
    assert again.resolved_at == resolved.resolved_at
    assert [row.action for row in _trace(sc.db, report.id)].count("report.anomaly_resolve") == 1


def test_anomaly_list_filters_by_experiment_kind_and_report(scenes, patch_settings) -> None:
    """验收项"异常报告可集中筛选"：按实验、按类型、按报告都能收窄。"""
    sc = scenes()
    patch_settings(report_draft_min_interval_s=0)
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    service.submit(actor=sc.actor, report_id=report.id)
    anomaly = _anomalies(sc.db, report.id)[0]

    assert service.list_anomalies(actor=sc.reviewer)[1] == 1
    assert service.list_anomalies(actor=sc.reviewer, experiment_id=sc.experiment.id)[1] == 1
    assert service.list_anomalies(actor=sc.reviewer, report_id=report.id)[1] == 1
    assert service.list_anomalies(actor=sc.reviewer, kind=ReportAnomalyKind.PARSE_FAILED)[1] == 0
    assert service.list_anomalies(actor=sc.reviewer, experiment_id=sc.experiment.id + 999)[1] == 0
    # 处理过的不属于待办，但仍能按历史查回来。
    service.resolve_anomaly(actor=sc.reviewer, anomaly_id=anomaly.id, note=None)
    assert service.list_anomalies(actor=sc.reviewer)[1] == 0
    assert service.list_anomalies(actor=sc.reviewer, status=None)[1] == 1


# ---------------------------------------------------------------------- 追溯与名单


def test_every_transition_leaves_one_trace(scenes, patch_settings) -> None:
    """验收项"状态流转全程可追溯"：人工动作有 actor，Worker 推进的行 actor 为空。"""
    sc = scenes()
    patch_settings(report_draft_min_interval_s=0)
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)

    claim = service.claim_parse(report_id=report.id, max_attempts=3)
    assert claim is not None
    assert claim.version == 2 == report.submitted_version
    assert service.complete_parse(claim=claim, outcome=ParseOutcome(ok=True), max_attempts=3)

    service.return_to_student(actor=sc.reviewer, report_id=report.id, note="补一张图")
    service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)
    service.submit(actor=sc.actor, report_id=report.id)
    claim = service.claim_parse(report_id=report.id, max_attempts=3)
    assert claim is not None
    service.complete_parse(claim=claim, outcome=ParseOutcome(ok=True), max_attempts=3)
    service.confirm(actor=sc.reviewer, report_id=report.id)

    rows = _trace(sc.db, report.id)
    assert [row.action for row in rows] == [
        "report.create",
        "report.submit",
        "report.parse_ok",
        "report.return",
        "report.submit",
        "report.parse_ok",
        "report.confirm",
    ]
    # 自动保存不写审计：它是编辑器行为，不是教学事件，证据在版本行的时间戳上。
    assert "report.draft" not in {row.action for row in rows}
    assert [row.action for row in rows if row.actor_user_id is None] == [
        "report.parse_ok",
        "report.parse_ok",
    ]
    assert {row.actor_role for row in rows if row.actor_user_id} == {ROLE_STUDENT, ROLE_TEACHER}


def test_read_side_returns_the_trace_and_the_pinned_body(scenes) -> None:
    """验收项"提交那一刻的正文可回放"：之后改出来的新版不能顶掉提交快照。"""
    sc = scenes()
    service, report = _opened(sc)
    submitted = service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    _backdate(sc.db, report, seconds=400)
    service.save_draft(actor=sc.actor, report_id=report.id, content=B_TEXT)

    versions, total = service.versions(actor=sc.actor, report_id=report.id)
    assert total == 3
    assert [row.version for row in versions] == [3, 2, 1]  # 新版在前
    pinned = service.version_detail(
        actor=sc.actor, report_id=report.id, version=submitted.submitted_version or 0
    )
    assert pinned.content == A_TEXT
    assert pinned.kind is VersionKind.SUBMISSION

    events, events_total = service.events(actor=sc.actor, report_id=report.id)
    # create + submit + return 三行，最新在前；自动保存不留痕。
    assert events_total == 3
    assert [row.action for row in events] == ["report.return", "report.submit", "report.create"]

    with _error(ReportErrorCode.VERSION_NOT_FOUND.value):
        service.version_detail(actor=sc.actor, report_id=report.id, version=99)


def test_detail_carries_latest_body_and_open_anomalies(scenes) -> None:
    sc = scenes()
    service, report = _opened(sc)

    row, version, anomalies = service.detail(actor=sc.actor, report_id=report.id)

    assert row.id == report.id
    assert version is not None and version.version == 1
    assert anomalies == []


def test_roster_gaps_lists_students_without_a_valid_submission(scenes, make_report) -> None:
    """未提交不落一张表：名单减状态就能算，复制成第二份账迟早和状态机对不上。"""
    sc = scenes(students=3)
    service = ReportService(sc.db)
    submitted = service.create(actor=sc.actor, experiment_id=sc.experiment.id, title=None)
    service.save_draft(actor=sc.actor, report_id=submitted.id, content=A_TEXT)
    service.submit(actor=sc.actor, report_id=submitted.id)
    drafted = make_report(
        experiment_id=sc.experiment.id, student_id=sc.students[1].id, status=ReportStatus.DRAFT
    )

    gaps, total = service.roster_gaps(actor=sc.reviewer, experiment_id=sc.experiment.id)

    assert total == 2
    assert {gap.student_id for gap in gaps} == {sc.students[1].id, sc.students[2].id}
    assert {gap.report_id for gap in gaps} == {drafted.id, None}
    assert all(gap.student_no for gap in gaps)


def test_withdrawn_report_counts_as_missing_but_keeps_its_status(scenes) -> None:
    """教师要看的是"现在没有有效提交"，但得能分清没动笔与交了又撤回。"""
    sc = scenes()
    service, report = _opened(sc)
    service.submit(actor=sc.actor, report_id=report.id)
    service.return_to_student(actor=sc.reviewer, report_id=report.id, note=None)
    service.withdraw(actor=sc.actor, report_id=report.id)

    gaps, total = service.roster_gaps(actor=sc.reviewer, experiment_id=sc.experiment.id)

    assert total == 1
    assert gaps[0].student_id == sc.student.id
    assert gaps[0].report_id == report.id
    assert gaps[0].report_status == ReportStatus.WITHDRAWN.value


def test_roster_gaps_is_paged(scenes) -> None:
    sc = scenes(students=3)
    service = ReportService(sc.db)

    first, total = service.roster_gaps(
        actor=sc.reviewer, experiment_id=sc.experiment.id, page=1, page_size=2
    )
    second, _ = service.roster_gaps(
        actor=sc.reviewer, experiment_id=sc.experiment.id, page=2, page_size=2
    )

    assert total == 3
    assert len(first) == 2
    assert len(second) == 1


def test_outsider_teacher_cannot_read_the_roster(scenes) -> None:
    """名单范围按教师所属班级判定，跨班看别人的欠交名单属于越权。"""
    sc = scenes()
    outsider = sc.make_user(ROLE_TEACHER, email="t-roster-outside@example.edu.cn")
    # 这位教师名下是别的班（class_ids 为空即"没有任何班的下发关系"），
    # 用 _teacher(outsider, sc.klass) 会变成同班同事，那条路必须走不通才算守住。
    actor = CurrentUser(user_id=outsider.id, name=outsider.name, role=ROLE_TEACHER, class_ids=())

    with _error(ErrorCode.FORBIDDEN.value) as caught:
        ReportService(sc.db).roster_gaps(actor=actor, experiment_id=sc.experiment.id)
    assert caught.caught is not None
    assert caught.caught.details == {"experiment_id": sc.experiment.id}


def test_admin_sees_the_roster_without_being_a_member(scenes) -> None:
    sc = scenes()
    admin = _admin(sc.make_user(ROLE_ADMIN))

    gaps, total = ReportService(sc.db).roster_gaps(actor=admin, experiment_id=sc.experiment.id)

    assert total == 1
    assert gaps[0].student_id == sc.student.id


def test_missing_report_is_named_by_id(scenes) -> None:
    sc = scenes()
    admin = _admin(sc.make_user(ROLE_ADMIN))

    with _error(ReportErrorCode.NOT_FOUND.value) as caught:
        ReportService(sc.db).get_visible(actor=admin, report_id=999_999)
    assert caught.caught is not None
    assert caught.caught.details == {"report_id": 999_999}
