"""教师导入与批次历史（issue #9 的第二条入口）。

导入与在线提交的区别全在"批次"这一层，所以断言也按批次形状来写：

- **整批拒 / 逐条拒 的分界**：引用了不存在、还在 PENDING、类别不对或不属于这个人的文件，
  是请求本身拼错了参数，批次行都不建；学号对不上、不在名单、已有定论才是逐条失败。
  把前者也做成逐条失败，就会留下一条把错误 ``file_id`` 记进历史、而且下次回放照样失败的批次行。
- **历史导入不看提交窗口**：补录去年那份报告正是它的用途，拦住它就没有意义。
- **原件时间戳由条目带入**：spec 要求历史导入保留原账号、时间与版本链；用"现在"覆盖它，
  迟交判定与统计就全错了。
- **逐条结果落表**：教师刷新一次还能问"哪些没进来、为什么"，幂等回放交回的也是同一份账。

不起队列、不连对象存储：``files`` 行直接插进夹具会话，``_send`` 由 ``sent_tasks`` 截住。
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import count
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.security import ROLE_ADMIN, ROLE_STUDENT, ROLE_TEACHER, CurrentUser
from app.db.audit import OperationLog
from app.db.types import utc_now
from app.modules.experiments.models import Experiment, ExperimentStatus
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility
from app.modules.reports import service as service_module
from app.modules.reports.errors import ImportItemFailure, ReportErrorCode
from app.modules.reports.models import (
    ImportItemOutcome,
    Report,
    ReportImportBatch,
    ReportImportItem,
    ReportSource,
    ReportStatus,
    ReportSubmission,
    ReportVersion,
    VersionKind,
)
from app.modules.reports.service import TASK_PROCESS_SUBMISSION, ImportItem, ReportService

FILE_SHA = "b" * 64
#: 去年那份报告的原始时间：微秒为零，绑定进 ``DATETIME(3)`` 前后是同一个值。
HISTORY = datetime(2024, 3, 18, 9, 30, tzinfo=UTC)

_file_seq = count(1)


@pytest.fixture
def patch_settings(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Settings]:
    """换掉 service 读到的上限。

    ``ReportService`` 在构造时取一次配置，所以用例要在 ``patch_settings`` 之后才 new service。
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
    """一位任课教师、``students=`` 名在册学生、一个已下发且模板已确认的实验任务。

    文件工厂绑在教师身上：导入的原件本来就是教师上传的，归属判定的用例才有地方插别人的文件。
    """

    def factory(
        *,
        students: int = 2,
        status: str = ExperimentStatus.PUBLISHED,
        due_at: datetime | None = None,
        with_template: bool = True,
    ) -> SimpleNamespace:
        student_rows = [make_user(ROLE_STUDENT) for _ in range(students)]
        teacher = make_user(ROLE_TEACHER)
        klass = make_class(students=student_rows, teachers=[teacher])
        experiment = make_experiment(
            course_id=klass.course_id, status=status, class_ids=[klass.id], due_at=due_at
        )
        template = make_template(experiment_id=experiment.id) if with_template else None

        def file(**kwargs: Any) -> File:
            return _file(db, teacher, **kwargs)

        return SimpleNamespace(
            db=db,
            make_user=make_user,
            students=student_rows,
            teacher=teacher,
            klass=klass,
            experiment=experiment,
            template=template,
            reviewer=_teacher(teacher, klass),
            file=file,
        )

    return factory


def _teacher(user, klass) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_TEACHER, class_ids=(klass.id,))


def _student(user) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_STUDENT)


def _admin(user) -> CurrentUser:
    return CurrentUser(user_id=user.id, name=user.name, role=ROLE_ADMIN)


def _no(user) -> str:
    assert user.student_no is not None
    return user.student_no


def _file(
    db: Session,
    owner,
    *,
    name: str = "单稳态触发器实验报告.docx",
    category: FileCategory = FileCategory.REPORT,
    status: FileStatus = FileStatus.READY,
    visibility: FileVisibility = FileVisibility.PRIVATE,
    sha256: str | None = FILE_SHA,
) -> File:
    ordinal = next(_file_seq)
    row = File(
        owner_user_id=owner.id,
        category=category,
        visibility=visibility,
        status=status,
        name=name,
        storage_key=f"reports/test/{ordinal}/{name}",
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        size_bytes=20_480,
        sha256=sha256,
        uploaded_at=utc_now(),
    )
    db.add(row)
    db.commit()
    return row


def _item(sc: SimpleNamespace, index: int = 0, **kwargs: Any) -> ImportItem:
    kwargs.setdefault("student_no", _no(sc.students[index]))
    kwargs.setdefault("file_id", sc.file().id)
    return ImportItem(**kwargs)


def _versions(db: Session, report_id: int) -> list[ReportVersion]:
    return list(
        db.scalars(
            select(ReportVersion)
            .where(ReportVersion.report_id == report_id)
            .order_by(ReportVersion.version)
        ).all()
    )


def _batches(db: Session) -> list[ReportImportBatch]:
    return list(db.scalars(select(ReportImportBatch).order_by(ReportImportBatch.id)).all())


def _rows(db: Session, batch_id: int) -> list[ReportImportItem]:
    return list(
        db.scalars(
            select(ReportImportItem)
            .where(ReportImportItem.batch_id == batch_id)
            .order_by(ReportImportItem.id)
        ).all()
    )


def _error(code: str) -> _ExpectError:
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


# ---------------------------------------------------------------------- 整批判定


def test_import_is_a_teacher_action(scenes) -> None:
    sc = scenes()

    with _error(ErrorCode.FORBIDDEN.value) as caught:
        ReportService(sc.db).import_reports(
            actor=_student(sc.students[0]),
            experiment_id=sc.experiment.id,
            items=[_item(sc)],
        )
    assert caught.caught is not None
    assert caught.caught.details == {"required": ["TEACHER", "ADMIN"]}


def test_batch_without_a_confirmed_template_is_rejected(scenes) -> None:
    """没有生效模板就没有章节依据，导入进来的原件后面没人能解析。"""
    sc = scenes(with_template=False)

    with _error(ReportErrorCode.TEMPLATE_MISSING.value):
        ReportService(sc.db).import_reports(
            actor=sc.reviewer, experiment_id=sc.experiment.id, items=[_item(sc)]
        )
    assert _batches(sc.db) == []


def test_oversized_batch_is_rejected_before_anything_is_written(scenes, patch_settings) -> None:
    """整体拒绝而不是截断执行：静悄悄少导二十份，教师不会发现，只会当成学生没交。"""
    sc = scenes(students=3)
    patch_settings(report_import_max_items=2)
    service = ReportService(sc.db)

    with _error(ReportErrorCode.IMPORT_LIMIT_EXCEEDED.value) as caught:
        service.import_reports(
            actor=sc.reviewer,
            experiment_id=sc.experiment.id,
            items=[_item(sc, i) for i in range(3)],
        )
    assert caught.caught is not None
    assert caught.caught.details == {"count": 3, "limit": 2}
    assert _batches(sc.db) == []


def test_outsider_teacher_cannot_import(scenes) -> None:
    sc = scenes()
    outsider = sc.make_user(ROLE_TEACHER, email="t-import-outside@example.edu.cn")

    with _error(ErrorCode.FORBIDDEN.value) as caught:
        ReportService(sc.db).import_reports(
            actor=CurrentUser(
                user_id=outsider.id, name=outsider.name, role=ROLE_TEACHER, class_ids=()
            ),
            experiment_id=sc.experiment.id,
            items=[_item(sc)],
        )
    assert caught.caught is not None
    assert caught.caught.details == {"experiment_id": sc.experiment.id}


@pytest.mark.parametrize(
    ("status", "kwargs"),
    [
        pytest.param(ExperimentStatus.ARCHIVED, {"due_at": None}, id="archived"),
        pytest.param(
            ExperimentStatus.PUBLISHED,
            {"due_at": datetime.now(UTC) - timedelta(days=365)},
            id="past-deadline",
        ),
    ],
)
def test_history_import_ignores_the_window(scenes, status, kwargs, sent_tasks) -> None:
    """补录历史报告正是导入的用途：任务的发布状态与截止时间都拦不住它。"""
    sc = scenes(status=status, **kwargs)

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[_item(sc, submitted_at=HISTORY)],
    )

    assert outcome.created == 1
    report = sc.db.get(Report, _rows(sc.db, outcome.batch.id)[0].report_id)
    assert report is not None
    assert report.status is ReportStatus.SUBMITTED


def test_broken_file_reference_rejects_the_whole_batch(scenes, sent_tasks) -> None:
    """引用不存在的文件是请求参数错误：批次行都不该留下，否则回放会把同一个错再交回来。"""
    sc = scenes()

    with _error(ReportErrorCode.IMPORT_FAILED.value) as caught:
        ReportService(sc.db).import_reports(
            actor=sc.reviewer,
            experiment_id=sc.experiment.id,
            items=[ImportItem(student_no=_no(sc.students[0]), file_id=999_999)],
        )
    assert caught.caught is not None
    assert [entry["file_id"] for entry in caught.caught.details["files"]] == [999_999]
    assert _batches(sc.db) == []
    assert sc.db.scalar(select(func.count()).select_from(Report)) == 0
    assert sent_tasks == []


def test_file_that_is_not_ready_or_not_report_is_rejected(scenes) -> None:
    """PENDING 等于桶里可能还没有对象；类别不对则是把课件当报告，两者都不能进批次历史。"""
    sc = scenes()
    pending = sc.file(status=FileStatus.PENDING)
    material = sc.file(category=FileCategory.MATERIAL)

    with _error(ReportErrorCode.IMPORT_FAILED.value) as caught:
        ReportService(sc.db).import_reports(
            actor=sc.reviewer,
            experiment_id=sc.experiment.id,
            items=[
                ImportItem(student_no=_no(sc.students[0]), file_id=pending.id),
                ImportItem(student_no=_no(sc.students[1]), file_id=material.id),
            ],
        )
    reasons = {entry["file_id"]: entry["reason"] for entry in caught.caught.details["files"]}
    assert set(reasons) == {pending.id, material.id}
    assert "REPORT" in reasons[material.id]
    assert _batches(sc.db) == []


def test_another_teachers_file_is_rejected(scenes) -> None:
    sc = scenes()
    colleague = sc.make_user(ROLE_TEACHER, email="t-colleague-file@example.edu.cn")
    private = _file(sc.db, colleague)

    with _error(ReportErrorCode.IMPORT_FAILED.value) as caught:
        ReportService(sc.db).import_reports(
            actor=sc.reviewer,
            experiment_id=sc.experiment.id,
            items=[ImportItem(student_no=_no(sc.students[0]), file_id=private.id)],
        )
    assert caught.caught is not None
    assert [entry["file_id"] for entry in caught.caught.details["files"]] == [private.id]


# ---------------------------------------------------------------------- 一条导入落三行


def test_import_lands_the_report_the_version_and_the_submission(scenes) -> None:
    sc = scenes(students=1)
    original = sc.file(name="李萨如图形.docx")

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[_item(sc, file_id=original.id, submitted_at=HISTORY)],
    )

    item = _rows(sc.db, outcome.batch.id)[0]
    report = sc.db.get(Report, item.report_id)
    assert report is not None
    assert report.source is ReportSource.IMPORTED
    assert report.status is ReportStatus.SUBMITTED
    # 标题取自原件文件名：教师导四十份时不会逐份打字，而"文件名即报告名"符合直觉。
    assert report.title == "李萨如图形.docx"
    assert report.import_batch_id == outcome.batch.id
    assert report.submitted_version == report.latest_version == 1

    version = _versions(sc.db, report.id)[0]
    assert version.kind is VersionKind.IMPORTED
    assert version.file_id == original.id
    # 正文要等 #11 的解析器回填，空对象让"还没解析出来"这件事可查询；摘要用的是原件。
    assert version.content == {}
    assert version.content_hash == FILE_SHA
    assert version.updated_at == HISTORY

    # 原始时间戳由条目带入，而不是"导入的那一刻"。
    assert report.submitted_at == HISTORY
    submission = sc.db.scalars(
        select(ReportSubmission).where(ReportSubmission.report_id == report.id)
    ).one()
    assert submission.submitted_at == HISTORY
    # 提交人是教师：历史导入没有"学生自己点提交"这件事，冒充学生会污染迟交判定。
    assert submission.submitted_by == sc.teacher.id


def test_imported_reports_are_queued_for_parsing(scenes, sent_tasks) -> None:
    sc = scenes(students=3)

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[_item(sc, i) for i in range(3)],
    )

    assert outcome.created == 3
    # 投递在提交之后：任务一落地就可能被别的 Worker 抢走，行必须已经可见。
    assert [name for name, _ in sent_tasks] == [TASK_PROCESS_SUBMISSION] * 3
    assert {int(args[0]) for _, args in sent_tasks} == {
        row.report_id for row in _rows(sc.db, outcome.batch.id) if row.report_id
    }


def test_import_of_a_draft_replaces_it_in_place(scenes, make_report, make_version) -> None:
    """学生写了个空壳、教师手上有原件：同一份报告往前加一版，不新建第二条记录。"""
    sc = scenes(students=1)
    drafted = make_report(
        experiment_id=sc.experiment.id, student_id=sc.students[0].id, status=ReportStatus.DRAFT
    )
    make_version(drafted, version=1, kind=VersionKind.DRAFT)

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[_item(sc)],
    )

    assert outcome.created == 1
    report = sc.db.get(Report, drafted.id)
    assert report is not None
    assert report.source is ReportSource.IMPORTED
    assert report.status is ReportStatus.SUBMITTED
    # 草稿版还在：历史一行都不删是这一层的底线，否则"学生当时写了什么"就问不出来了。
    assert [row.kind for row in _versions(sc.db, report.id)] == [
        VersionKind.DRAFT,
        VersionKind.IMPORTED,
    ]


@pytest.mark.parametrize(
    "state", [ReportStatus.CONFIRMED, ReportStatus.PUBLISHED], ids=("confirmed", "published")
)
def test_import_does_not_overwrite_a_concluded_report(scenes, make_report, state) -> None:
    """已定论的报告由导入悄悄顶掉，等于覆盖掉教师已经签过的结论。"""
    sc = scenes(students=1)
    concluded = make_report(
        experiment_id=sc.experiment.id, student_id=sc.students[0].id, status=state
    )
    before = concluded.latest_version

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer, experiment_id=sc.experiment.id, items=[_item(sc)]
    )

    assert outcome.created == 0
    item = _rows(sc.db, outcome.batch.id)[0]
    assert item.outcome is ImportItemOutcome.FAILED
    assert item.error_code == ImportItemFailure.STATE_LOCKED.value
    assert str(state) in item.reason
    sc.db.refresh(concluded)
    assert concluded.latest_version == before


# ---------------------------------------------------------------------- 逐条失败


def test_one_bad_student_does_not_stop_the_batch(scenes, make_user) -> None:
    """一份对不上学号不该挡住房间里另外四十份（规范第 4 节的批量部分失败口径）。"""
    sc = scenes(students=2)
    outsider_student = make_user(ROLE_STUDENT, email="s-not-enrolled@example.edu.cn")
    good = _item(sc)
    unknown = ImportItem(student_no="S000000", file_id=sc.file().id)
    not_enrolled = ImportItem(student_no=_no(outsider_student), file_id=sc.file().id)

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[unknown, good, not_enrolled],
    )

    assert (outcome.created, len(outcome.failed_items)) == (1, 2)
    assert [item.error_code for item in outcome.failed_items] == [
        ImportItemFailure.STUDENT_NOT_FOUND.value,
        ImportItemFailure.NOT_ENROLLED.value,
    ]
    assert outcome.failed_items[0].student_no == "S000000"
    # 批次计数由表说了算，不是"响应里有几条就算几条"。
    assert (outcome.batch.total, outcome.batch.created, outcome.batch.failed) == (3, 1, 2)


def test_duplicate_student_inside_one_batch_keeps_the_first(scenes) -> None:
    """同批次同一个人两份文件：教师挑选时手滑的概率远高于"确实要覆盖刚导的那份"。"""
    sc = scenes(students=1)
    first = _item(sc)
    second = ImportItem(student_no=first.student_no, file_id=sc.file().id)

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer, experiment_id=sc.experiment.id, items=[first, second]
    )

    assert outcome.created == 1
    assert [item.error_code for item in outcome.failed_items] == [ImportItemFailure.DUPLICATE.value]
    assert "同一批次" in outcome.failed_items[0].reason


def test_a_non_student_account_with_a_student_number_is_not_imported(scenes, make_user) -> None:
    """学号字段只有学生会有，但角色判定留在导入侧：拿教师 ID 建一份归属错误的报告更难查。"""
    sc = scenes(students=1)
    teacher_no = make_user(ROLE_TEACHER, student_no="T20240001")

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[ImportItem(student_no=_no(teacher_no), file_id=sc.file().id)],
    )

    assert [item.error_code for item in outcome.failed_items] == [
        ImportItemFailure.STUDENT_NOT_FOUND.value
    ]
    assert "不是学生" in outcome.failed_items[0].reason


def test_failure_reasons_are_still_there_after_a_refresh(scenes) -> None:
    """失败既进响应也进表：只进响应的话，刷新一下就查不到"哪些学生没进来、为什么"。"""
    sc = scenes(students=1)

    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[
            _item(sc),
            ImportItem(student_no="S999999", file_id=sc.file().id),
        ],
    )
    sc.db.expunge_all()

    batch, items = ReportService(sc.db).import_batch(actor=sc.reviewer, batch_id=outcome.batch.id)
    assert (batch.total, batch.created, batch.failed) == (2, 1, 1)
    assert [(row.outcome, row.student_no, row.error_code) for row in items] == [
        (ImportItemOutcome.CREATED, _no(sc.students[0]), None),
        (ImportItemOutcome.FAILED, "S999999", ImportItemFailure.STUDENT_NOT_FOUND.value),
    ]
    # 成功行指回报告，失败行没有报告可指；学号按请求原样留着。
    assert items[0].report_id is not None
    assert items[1].report_id is None


# ---------------------------------------------------------------------- 幂等与历史


def test_idempotency_key_replays_the_item_by_item_result(scenes, sent_tasks) -> None:
    """网络重试不该导第二遍：同一个键交回第一次的逐条结果，一条都不重做。"""
    sc = scenes(students=2)
    service = ReportService(sc.db)
    items = [_item(sc, 0), ImportItem(student_no="S999999", file_id=sc.file().id)]

    first = service.import_reports(
        actor=sc.reviewer, experiment_id=sc.experiment.id, items=items, idempotency_key="imp-0001"
    )
    delivered = list(sent_tasks)
    replay = service.import_reports(
        actor=sc.reviewer, experiment_id=sc.experiment.id, items=items, idempotency_key="imp-0001"
    )

    assert replay.replayed is True
    assert replay.batch.id == first.batch.id
    assert replay.created == first.created == 1
    assert [item.error_code for item in replay.failed_items] == [
        ImportItemFailure.STUDENT_NOT_FOUND.value
    ]
    assert len(_batches(sc.db)) == 1
    assert sent_tasks == delivered


def test_idempotency_key_is_not_shared_between_teachers(scenes) -> None:
    sc = scenes()
    colleague = sc.make_user(ROLE_TEACHER, email="t-key@example.edu.cn")
    service = ReportService(sc.db)
    service.import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[_item(sc)],
        idempotency_key="imp-0002",
    )

    with _error(ReportErrorCode.IDEMPOTENCY_CONFLICT.value) as caught:
        service.import_reports(
            actor=_teacher(colleague, sc.klass),
            experiment_id=sc.experiment.id,
            items=[_item(sc)],
            idempotency_key="imp-0002",
        )
    assert caught.caught is not None
    assert caught.caught.details == {"idempotency_key": "imp-0002"}


def test_two_imports_without_a_key_are_two_batches(scenes) -> None:
    """没有键就没有回放：第二次是"教师又导了一遍"，按覆盖处理而不是当成重试。"""
    sc = scenes(students=1)

    first = ReportService(sc.db).import_reports(
        actor=sc.reviewer, experiment_id=sc.experiment.id, items=[_item(sc)]
    )
    second = ReportService(sc.db).import_reports(
        actor=sc.reviewer, experiment_id=sc.experiment.id, items=[_item(sc)]
    )

    assert second.replayed is False
    assert second.batch.id != first.batch.id
    assert [batch.id for batch in _batches(sc.db)] == [first.batch.id, second.batch.id]
    # 第二次仍是"created"：同一个学生、同一份报告，只是往前加了一版并重新进队列。
    assert second.created == 1
    assert sc.db.scalar(select(func.count()).select_from(Report)) == 1
    assert _rows(sc.db, second.batch.id)[0].report_id == _rows(sc.db, first.batch.id)[0].report_id


def test_batch_history_is_the_importers_or_admin(scenes) -> None:
    sc = scenes()
    batch_id = (
        ReportService(sc.db)
        .import_reports(actor=sc.reviewer, experiment_id=sc.experiment.id, items=[_item(sc)])
        .batch.id
    )
    colleague = _teacher(sc.make_user(ROLE_TEACHER, email="t-history@example.edu.cn"), sc.klass)

    with _error(ErrorCode.FORBIDDEN.value) as caught:
        ReportService(sc.db).import_batch(actor=colleague, batch_id=batch_id)
    assert caught.caught is not None
    assert caught.caught.details == {"batch_id": batch_id}

    admin = _admin(sc.make_user(ROLE_ADMIN, email="a-import@example.edu.cn"))
    assert ReportService(sc.db).import_batch(actor=admin, batch_id=batch_id)[0].id == batch_id

    with _error(ReportErrorCode.IMPORT_BATCH_NOT_FOUND.value):
        ReportService(sc.db).import_batch(actor=sc.reviewer, batch_id=999_999)


def test_import_leaves_one_batch_level_audit_row(scenes) -> None:
    """一批报告没有单个 ``target_id`` 可指：批次 ID 在 detail 里，逐条结果另有表。

    报告行自己也带着 ``import_batch_id`` 指回批次，所以"这份是谁导进来的"两头都问得出来，
    不必为四十份报告写四十条内容相同的审计。
    """
    sc = scenes(students=2)
    outcome = ReportService(sc.db).import_reports(
        actor=sc.reviewer,
        experiment_id=sc.experiment.id,
        items=[_item(sc, 0), _item(sc, 1)],
    )

    logs = list(
        sc.db.scalars(select(OperationLog).where(OperationLog.action == "report.import")).all()
    )
    assert len(logs) == 1
    assert logs[0].actor_user_id == sc.teacher.id
    assert logs[0].actor_role == ROLE_TEACHER
    assert logs[0].target_type == "report"
    assert logs[0].target_id is None
    assert logs[0].detail["batch_id"] == outcome.batch.id
    assert logs[0].detail["created"] == 2
    assert logs[0].detail["failed"] == 0


def test_imported_report_is_not_a_roster_gap(scenes) -> None:
    """补录完，欠交名单就该短一行——这是教师判断"这批导成功了吗"的实际入口。"""
    sc = scenes(students=2)
    service = ReportService(sc.db)
    before, total = service.roster_gaps(actor=sc.reviewer, experiment_id=sc.experiment.id)
    assert total == 2

    service.import_reports(actor=sc.reviewer, experiment_id=sc.experiment.id, items=[_item(sc, 0)])

    after, total = service.roster_gaps(actor=sc.reviewer, experiment_id=sc.experiment.id)
    assert total == 1
    assert [gap.student_id for gap in after] == [sc.students[1].id]
    assert [gap.student_id for gap in before] == [sc.students[0].id, sc.students[1].id]
