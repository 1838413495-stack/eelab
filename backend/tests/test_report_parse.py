"""解析接缝、内置结构校验与解析任务（issue #9 的交付边界）。

#9 交的是骨架：正文怎么变成可评阅的结构，由 ``parsing`` 按**来源**登记实现，#11 往里填
PDF/Word 的还原逻辑。所以这里测的是接缝本身：

- **派发与登记**：在线报告有内置校验器，导入文件在 #11 登记之前判 ``REPORT_PARSE_UNWIRED``
  异常——静默放行会让一批空正文的报告进评阅，而重复登记必须启动时就炸。
- **结构校验只查结构**：必填章节缺席、容器形状不对、章节键非法。写得够不够是评分的事。
- **结果怎么落账**：暂时失败退回队列不建异常；预算用尽或永久失败带异常进待复核；
  解析成功自动关掉异常，教师不需要手工清尾巴。
- **任务侧的投递语义**：``acks_late`` 会重复投递，领取失败必须是空操作；先改行状态再 ``retry``，
  否则重投落在别的 Worker 上时那行还停在 PARSING，这份报告永远解析不完。

不起 Worker、不连 broker：任务函数用 ``task.run.__func__`` 直接调用，注入一个只实现
``request`` 与 ``retry`` 的假 self，把 Celery 机制层挡在断言之外。
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.db.audit import OperationLog
from app.modules.experiments.service import SectionSpec
from app.modules.reports import parsing, tasks
from app.modules.reports.errors import ParseFailure
from app.modules.reports.models import (
    AnomalyStatus,
    ReportAnomaly,
    ReportAnomalyKind,
    ReportSource,
    ReportStatus,
)
from app.modules.reports.parsing import ParseContext, ParseOutcome
from app.modules.reports.service import ReportService

GOOD: dict[str, object] = {
    "sections": {
        "purpose": {"text": "实验目的：掌握单稳态触发器的参数计算方法"},
        "result": {"text": "实验结论：实测脉宽与理论值偏差 3.3%"},
    }
}
BLANK: dict[str, object] = {
    "sections": {"purpose": {"text": "实验目的：用示波器观察李萨如图形"}, "result": {"text": ""}}
}
SPEC = SectionSpec(key="purpose", title="实验目的", answer_type="TEXT", required=True)
SPEC_RESULT = SectionSpec(key="result", title="实验结论", answer_type="TEXT", required=True)


@pytest.fixture(autouse=True)
def _registry() -> Iterator[None]:
    """登记表是进程级全局：用例登记完必须还原，否则后面的用例拿到一个假解析器。"""
    saved = {source: parsing.parser_for(source) for source in ReportSource}
    yield
    parsing.clear_parsers()
    for source, parser in saved.items():
        if parser is not None:
            parsing.register(source)(parser)


@pytest.fixture
def wire() -> Callable[[ReportSource, Any], None]:
    """换成一个假解析器（在线报告要的是"解析这一步的结果"，不是真的版面还原）。"""

    def factory(source: ReportSource, fn: Any) -> None:
        parsing.clear_parsers()
        parsing.register(source)(fn)

    return factory


def _ctx(
    *,
    content: dict[str, object] | None = None,
    source: ReportSource = ReportSource.ONLINE,
    sections: tuple[SectionSpec, ...] = (SPEC, SPEC_RESULT),
    file_id: int | None = None,
) -> ParseContext:
    return ParseContext(
        report_id=7,
        version=1,
        source=source,
        content=GOOD if content is None else content,
        file_id=file_id,
        sections=sections,
    )


# ---------------------------------------------------------------------- 接缝


def test_online_and_imported_are_both_wired() -> None:
    """#11 接入后在线校验器与导入解析器均已登记在案。"""
    assert parsing.wired_sources() == (ReportSource.ONLINE, ReportSource.IMPORTED)
    assert parsing.parser_for(ReportSource.IMPORTED) is not None


def test_an_unwired_source_is_named_instead_of_guessing_a_default() -> None:
    parsing.clear_parsers()
    outcome = parsing.parse(_ctx(source=ReportSource.IMPORTED, content={}, file_id=41))

    assert outcome.ok is False
    assert outcome.failure == ParseFailure.UNWIRED.value
    assert "IMPORTED" in (outcome.reason or "")
    # 未接通不是"再试一次就好"：队列自己转圈只会烧重试预算。
    assert outcome.retryable is False


def test_double_registration_fails_at_import_time() -> None:
    """两个模块静默互相覆盖，排查成本远高于启动时炸一次。"""

    def another(ctx: ParseContext) -> ParseOutcome:
        return ParseOutcome(ok=True)

    with pytest.raises(RuntimeError, match="validate_online"):
        parsing.register(ReportSource.ONLINE)(another)
    assert parsing.wired_sources() == (ReportSource.ONLINE, ReportSource.IMPORTED)


def test_the_parser_gets_the_sections_pinned_at_submission() -> None:
    """解析器只拿到 ID 与章节定义，自己去取数：把正文塞进消息等于造第二个真相。"""
    seen: list[ParseContext] = []

    def extract(ctx: ParseContext) -> ParseOutcome:
        seen.append(ctx)
        return ParseOutcome(ok=True)

    parsing.clear_parsers()
    parsing.register(ReportSource.IMPORTED)(extract)
    outcome = parsing.parse(_ctx(source=ReportSource.IMPORTED, content={}, file_id=41))

    assert outcome.ok is True
    assert seen[0].file_id == 41
    assert seen[0].content == {}
    assert [spec.key for spec in seen[0].sections] == ["purpose", "result"]


# ---------------------------------------------------------------------- 结构校验


def test_valid_online_content_passes_the_builtin_validator() -> None:
    assert parsing.parse(_ctx()) == ParseOutcome(ok=True)


def test_a_missing_required_section_is_the_absence_that_matters() -> None:
    """必填缺席=证据定位没有锚点；可选缺席只是那一栏没内容。"""
    outcome = parsing.parse(_ctx(content={"sections": {"purpose": {"text": "目的"}}}))

    assert outcome.failure == ParseFailure.INVALID_CONTENT.value
    assert "必填章节缺席：result" in (outcome.reason or "")

    optional = parsing.parse(
        _ctx(content={"sections": {"purpose": {"text": "目的"}}}, sections=(SPEC,))
    )
    assert optional.ok is True


def test_an_empty_required_section_is_a_grading_problem_not_a_structure_problem() -> None:
    """留空交给 #12/#13 扣分，异常队列里出现的才都是教师真需要处理的东西。"""
    assert parsing.parse(_ctx(content=BLANK)) == ParseOutcome(ok=True)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        pytest.param(
            {"sections": [{"key": "purpose", "text": "甲"}, {"key": "result", "text": "乙"}]},
            None,
            id="array-of-keyed-objects",
        ),
        pytest.param(
            {"sections": [{"text": "没有键"}]},
            "章节数组的元素必须是带 key 的对象",
            id="array-element-without-key",
        ),
        pytest.param({"sections": "两段话"}, "既不是对象也不是数组", id="sections-is-a-string"),
        pytest.param({}, "必填章节缺席", id="no-sections-at-all"),
    ],
)
def test_the_sections_container_shape(content, expected) -> None:
    outcome = parsing.parse(_ctx(content=content))

    if expected is None:
        assert outcome.ok is True
    else:
        assert expected in (outcome.reason or "")


def test_an_oversized_section_key_is_rejected() -> None:
    """章节键上限与模板列宽对齐，超长的键在证据定位里一定寻不到。"""
    long_key = "k" * (parsing.MAX_SECTION_KEY_LENGTH + 1)

    outcome = parsing.parse(_ctx(content={"sections": {long_key: {"text": "正文"}}}))

    assert "章节键长度非法" in (outcome.reason or "")


def test_similarity_compares_text_not_block_order() -> None:
    """重复提交判据关心学生有没有改过，不关心编辑器有没有把块重新排一遍。"""
    reordered = {
        "sections": {
            "result": {"text": "实验结论：实测脉宽与理论值偏差 3.3%"},
            "purpose": {"text": "实验目的：掌握单稳态触发器的参数计算方法"},
        }
    }
    other = {
        "sections": {
            "purpose": {"text": "实验目的：用拉伸法测量金属丝的杨氏模量"},
            "result": {"text": "实验结论：杨氏模量为 2.0e11 Pa，与手册值一致"},
        }
    }

    assert parsing.similarity(GOOD, reordered) == 1.0
    assert parsing.similarity(GOOD, other) < 1.0
    # 空正文比不出任何重叠：判重复靠的是时间窗口，这条兜底保证相似度不会替它说谎。
    assert parsing.similarity(GOOD, {}) == 0.0
    assert parsing.similarity({}, {}) == 1.0


# ---------------------------------------------------------------------- 队列侧落账


@pytest.fixture
def scene(
    db: Session,
    make_user: Callable[..., Any],
    make_class: Callable[..., Any],
    make_experiment: Callable[..., Any],
    make_template: Callable[..., Any],
) -> SimpleNamespace:
    """一位教师与一名学生，外加一份已提交、结构正确的在线报告。"""

    student = make_user(ROLE_STUDENT, email="s-parse@example.edu.cn")
    teacher = make_user(ROLE_TEACHER, email="t-parse@example.edu.cn")
    klass = make_class(students=[student], teachers=[teacher])
    experiment = make_experiment(course_id=klass.course_id, class_ids=[klass.id])
    template = make_template(experiment_id=experiment.id)
    actor = CurrentUser(user_id=student.id, name=student.name, role=ROLE_STUDENT)
    reviewer = CurrentUser(
        user_id=teacher.id, name=teacher.name, role=ROLE_TEACHER, class_ids=(klass.id,)
    )
    service = ReportService(db)
    report = service.create(actor=actor, experiment_id=experiment.id, title="单稳态触发器")
    service.save_draft(actor=actor, report_id=report.id, content=GOOD)
    submitted = service.submit(actor=actor, report_id=report.id)
    return SimpleNamespace(
        db=db,
        service=service,
        student=student,
        teacher=teacher,
        klass=klass,
        experiment=experiment,
        template=template,
        actor=actor,
        reviewer=reviewer,
        report=submitted,
    )


def _anomalies(db: Session, report_id: int) -> list[ReportAnomaly]:
    return list(
        db.scalars(
            select(ReportAnomaly)
            .where(ReportAnomaly.report_id == report_id)
            .order_by(ReportAnomaly.id)
        ).all()
    )


def _actions(db: Session, report_id: int) -> list[str]:
    return [
        row.action
        for row in db.scalars(
            select(OperationLog)
            .where(OperationLog.target_type == "report", OperationLog.target_id == report_id)
            .order_by(OperationLog.id)
        ).all()
    ]


def _context_for(claim: Any, service: ReportService) -> ParseContext:
    """把领取上下文换成解析器的输入，走的是任务里同一条取值路径。"""
    return ParseContext(
        report_id=claim.report_id,
        version=claim.version,
        source=claim.source,
        content=claim.content,
        file_id=claim.file_id,
        sections=service.sections_of(claim.template_id),
    )


def _requeue(scene: SimpleNamespace, **values: Any) -> None:
    """把行摆回"待解析"，模拟上一个 Worker 已经落库的结果。"""
    for name, value in values.items():
        setattr(scene.report, name, value)
    scene.db.commit()


def test_a_wired_parse_moves_the_report_into_review(scene) -> None:
    service = scene.service
    claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
    assert claim is not None

    result = service.complete_parse(
        claim=claim, outcome=parsing.parse(_context_for(claim, service)), max_attempts=3
    )

    assert result == "reviewed"
    scene.db.refresh(scene.report)
    assert scene.report.status is ReportStatus.AWAITING_REVIEW
    # 解析不留异常，也不留人工动作：流转表里那条 report.parse_ok 的 actor 是空的。
    assert _anomalies(scene.db, scene.report.id) == []
    assert _actions(scene.db, scene.report.id) == [
        "report.create",
        "report.submit",
        "report.parse_ok",
    ]
    assert (
        scene.db.scalar(
            select(OperationLog.actor_user_id).where(OperationLog.action == "report.parse_ok")
        )
        is None
    )


def test_imported_reports_wait_for_the_parser_without_blocking_review(scene) -> None:
    """未接通也要进待复核并留下异常：报告看得见，#11 上线后一次"重新解析"就补算完。"""
    parsing.clear_parsers()
    service = scene.service
    _requeue(scene, source=ReportSource.IMPORTED)
    claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
    assert claim is not None

    result = service.complete_parse(
        claim=claim, outcome=parsing.parse(_context_for(claim, service)), max_attempts=3
    )

    assert result == "failed"
    scene.db.refresh(scene.report)
    assert scene.report.status is ReportStatus.AWAITING_REVIEW
    assert [
        (row.kind, row.status, row.error_code) for row in _anomalies(scene.db, scene.report.id)
    ] == [(ReportAnomalyKind.PARSE_FAILED, AnomalyStatus.OPEN, ParseFailure.UNWIRED.value)]


def test_reparse_after_the_parser_lands_closes_the_anomaly(scene, sent_tasks) -> None:
    """异常的整个生命周期：未接通建异常 → 登记解析器 → 重新解析自动关掉它。"""
    parsing.clear_parsers()
    service = scene.service
    _requeue(scene, source=ReportSource.IMPORTED)
    claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
    assert claim is not None
    service.complete_parse(
        claim=claim, outcome=parsing.parse(_context_for(claim, service)), max_attempts=3
    )

    def extract(ctx: ParseContext) -> ParseOutcome:
        return ParseOutcome(ok=True)

    parsing.register(ReportSource.IMPORTED)(extract)
    service.reparse(actor=scene.reviewer, report_id=scene.report.id)
    claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
    assert claim is not None

    result = service.complete_parse(
        claim=claim, outcome=parsing.parse(_context_for(claim, service)), max_attempts=3
    )

    assert result == "reviewed"
    rows = _anomalies(scene.db, scene.report.id)
    assert [row.status for row in rows] == [AnomalyStatus.RESOLVED]
    # 自动关闭不算教师处理过：resolved_by 留空，与 /anomalies/{id}/resolve 分得开。
    assert rows[0].resolved_by is None
    assert rows[0].resolved_at is not None


def test_a_retryable_failure_returns_to_the_queue_without_an_anomaly(scene) -> None:
    """对象存储抖一下值得重试；重试期间不留异常，教师看到的仍然是"在排队"。"""
    service = scene.service
    outcome = ParseOutcome.failed(ParseFailure.FILE_UNREADABLE, "对象存储 503", retryable=True)

    for attempt in (1, 2):
        claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
        assert claim is not None and claim.attempts == attempt
        assert service.complete_parse(claim=claim, outcome=outcome, max_attempts=3) == "deferred"
        scene.db.refresh(scene.report)
        assert scene.report.status is ReportStatus.SUBMITTED
        assert _anomalies(scene.db, scene.report.id) == []

    claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
    assert claim is not None
    assert service.complete_parse(claim=claim, outcome=outcome, max_attempts=3) == "failed"
    scene.db.refresh(scene.report)
    assert (scene.report.status, scene.report.parse_attempts) == (
        ReportStatus.AWAITING_REVIEW,
        3,
    )
    assert _anomalies(scene.db, scene.report.id)[0].error_code == (
        ParseFailure.FILE_UNREADABLE.value
    )


def test_a_report_out_of_the_retry_budget_is_never_claimed(scene) -> None:
    """预算写在行上而不是内存里：重启之后它还在，坏报告不会被无限重投。"""
    service = scene.service
    _requeue(scene, status=ReportStatus.SUBMITTED, parse_attempts=3)

    assert service.claim_parse(report_id=scene.report.id, max_attempts=3) is None
    scene.db.refresh(scene.report)
    # 领不到就一行都不动：不许留下没人认领的 PARSING。
    assert (scene.report.status, scene.report.parse_attempts) == (ReportStatus.SUBMITTED, 3)


def test_the_anomaly_note_is_replaced_rather_than_stacked(scene) -> None:
    """同一报告同一类异常只留一条 OPEN：堆两行同样的待办只会让教师点两次。"""
    service = scene.service
    for reason in ("对象存储 503", "版面还原超时"):
        _requeue(scene, status=ReportStatus.SUBMITTED)
        claim = service.claim_parse(report_id=scene.report.id, max_attempts=9)
        assert claim is not None
        service.complete_parse(
            claim=claim,
            outcome=ParseOutcome.failed(ParseFailure.STEP_FAILED, reason),
            max_attempts=1,
        )

    rows = _anomalies(scene.db, scene.report.id)
    assert len(rows) == 1
    assert rows[0].note == "版面还原超时"


def test_results_are_dropped_when_the_report_left_parsing(scene) -> None:
    """教师在中途把报告退回了：结果作废，报告停在退回态，不覆盖人工判断。"""
    service = scene.service
    claim = service.claim_parse(report_id=scene.report.id, max_attempts=3)
    assert claim is not None
    _requeue(scene, status=ReportStatus.RETURNED)

    result = service.complete_parse(claim=claim, outcome=ParseOutcome(ok=True), max_attempts=3)

    assert result == "skipped"
    scene.db.refresh(scene.report)
    assert scene.report.status is ReportStatus.RETURNED
    assert "report.parse_ok" not in _actions(scene.db, scene.report.id)


# ---------------------------------------------------------------------- 任务侧


class _FakeTask:
    """只实现被测函数用到的那两样：``retry`` 与它记下来的倒计时。"""

    def __init__(self) -> None:
        self.countdowns: list[int] = []

    def retry(self, exc: Exception | None = None, countdown: int | None = None) -> Exception:
        self.countdowns.append(int(countdown or 0))
        return RuntimeError("本次执行结束")


@pytest.fixture
def worker_db(db: Session, monkeypatch: pytest.MonkeyPatch) -> Session:
    """把"每步一个短事务"折叠到夹具会话：跑同一段代码，但不连 MySQL。"""

    @contextmanager
    def shared():
        yield db

    monkeypatch.setattr(tasks, "session_scope", shared)
    return db


def _run(report_id: int, fake: _FakeTask | None = None) -> tuple[str, _FakeTask]:
    self = fake or _FakeTask()
    result = tasks.process_submission.run.__func__(self, report_id)
    return str(result), self


def test_the_task_hands_a_submitted_report_to_the_parser(worker_db, scene) -> None:
    result, fake = _run(scene.report.id)

    assert result == "reviewed"
    assert fake.countdowns == []
    worker_db.refresh(scene.report)
    assert scene.report.status is ReportStatus.AWAITING_REVIEW
    assert _anomalies(worker_db, scene.report.id) == []


def test_a_second_delivery_of_the_same_report_is_a_no_op(worker_db, scene) -> None:
    """``acks_late`` 一定会重复投递：第二次既不改状态也不建异常。"""
    _run(scene.report.id)
    before = _actions(worker_db, scene.report.id)

    result, fake = _run(scene.report.id)

    assert result == "skipped"
    assert fake.countdowns == []
    assert _actions(worker_db, scene.report.id) == before


def test_a_deferred_parse_retries_after_the_row_is_back_in_the_queue(
    worker_db, scene, wire
) -> None:
    def flaky(ctx: ParseContext) -> ParseOutcome:
        return ParseOutcome.failed(ParseFailure.FILE_UNREADABLE, "对象存储 503", retryable=True)

    wire(ReportSource.ONLINE, flaky)
    fake = _FakeTask()
    with pytest.raises(RuntimeError):
        _run(scene.report.id, fake)

    worker_db.refresh(scene.report)
    # 顺序不能反：先重投再改状态，重投落在别的 Worker 上时那行还是 PARSING，领取条件把它挡在外面。
    assert scene.report.status is ReportStatus.SUBMITTED
    assert scene.report.parse_attempts == 1
    assert fake.countdowns == [tasks._backoff_s(1)]
    assert _anomalies(worker_db, scene.report.id) == []


def test_the_backoff_doubles_and_caps() -> None:
    base = tasks.settings.celery_retry_backoff_s
    assert tasks._backoff_s(1) == base
    assert tasks._backoff_s(3) == base * 4
    # 不封顶的话一次等待就是几十分钟，进度条再也不动。
    assert tasks._backoff_s(20) == tasks.settings.celery_retry_max_backoff_s


def test_an_unexpected_parser_exception_becomes_an_open_anomaly(worker_db, scene, wire) -> None:
    def broken(ctx: ParseContext) -> ParseOutcome:
        raise ValueError("解析器自己写错了")

    wire(ReportSource.ONLINE, broken)
    fake = _FakeTask()

    result, _ = _run(scene.report.id, fake)

    worker_db.refresh(scene.report)
    rows = _anomalies(worker_db, scene.report.id)
    # 未预期异常不重投：重投只会撞在领取条件上空转，而异常队列让这份报告看得见。
    assert result == "failed"
    assert fake.countdowns == []
    assert (scene.report.status, rows[0].error_code) == (
        ReportStatus.AWAITING_REVIEW,
        ParseFailure.STEP_FAILED.value,
    )
    assert "解析器自己写错了" in (rows[0].note or "")


def test_the_task_carries_only_the_report_id_and_parses_the_newest_snapshot(
    worker_db, scene, wire, sent_tasks
) -> None:
    """消息里没有版本号：积压时它先过期，而"要解析哪一版"本来写在行上。"""
    seen: list[int] = []

    def capture(ctx: ParseContext) -> ParseOutcome:
        seen.append(ctx.version)
        return ParseOutcome(ok=True)

    wire(ReportSource.ONLINE, capture)
    # 队列里那条旧消息还没被消费，教师已经把报告退回、学生又交了一版。
    first_snapshot = scene.report.submitted_version
    service = ReportService(worker_db)
    service.return_to_student(actor=scene.reviewer, report_id=scene.report.id, note=None)
    service.submit(actor=scene.actor, report_id=scene.report.id)

    result, _ = _run(scene.report.id)

    assert result == "reviewed"
    worker_db.refresh(scene.report)
    assert scene.report.submitted_version == first_snapshot + 1
    assert seen == [scene.report.submitted_version]
