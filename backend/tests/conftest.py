"""测试夹具。

单元层不依赖 MySQL：``db_client`` 用 SQLite 内存库顶掉 ``get_db``，让鉴权与账号用例在 CI
和开发机上都能秒级执行；真正的 DDL、外键与索引由 ``tests/test_migrations.py`` 在 MySQL
service 容器里校验。

#6 之后，需要登录态的模块（#7、#8、#9、#10、#16）直接用 ``make_user`` / ``make_class`` /
``bearer`` 三个夹具组装身份，不必各自重复登录流程。
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator, Sequence
from datetime import datetime, timedelta

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_LEVEL", "WARNING")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from sqlalchemy.types import BigInteger

from app.core.security import hash_password, new_session_token
from app.db import audit  # noqa: F401  审计表在 app.db 层，不挂在业务模块下
from app.db.base import Base
from app.db.session import get_db
from app.db.types import utc_now
from app.main import create_app
from app.modules.ai_review import models as _ai_review_models  # noqa: F401
from app.modules.ai_review.service import AiReviewService
from app.modules.auth import models as _auth_models  # noqa: F401  建表需要 auth_sessions
from app.modules.auth.models import AuthSession
from app.modules.experiments.models import (
    Experiment,
    ExperimentClassTarget,
    ExperimentStatus,
    ReportTemplate,
    ReportTemplateSection,
    SectionAnswerType,
    TemplateStatus,
)
from app.modules.grades import models as _grades_models  # noqa: F401
from app.modules.grades.service import GradeService
from app.modules.reports.models import Report, ReportStatus, ReportVersion, VersionKind
from app.modules.reports.service import ReportService
from app.modules.review import models as _review_models  # noqa: F401
from app.modules.teaching.models import (
    ClassStudent,
    ClassTeacher,
    Course,
    TeachingClass,
)
from app.modules.users.models import User, UserRole, UserStatus


@compiles(BigInteger, "sqlite")
def _bigint_as_integer(type_: BigInteger, compiler: object, **kw: object) -> str:
    """SQLite 只对 ``INTEGER PRIMARY KEY`` 自增，BIGINT 主键会写出 NULL id；生产仍是 MySQL。"""
    return "INTEGER"


@pytest.fixture
def app():
    return create_app()


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def engine() -> Iterator[object]:
    sqlite_engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(sqlite_engine)
    yield sqlite_engine
    sqlite_engine.dispose()


@pytest.fixture
def db(engine) -> Iterator[Session]:
    # 夹具会话与请求会话是两个 Session，只有提交后的数据才互相可见。
    session = Session(engine, expire_on_commit=False, autoflush=False)
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def db_client(db) -> Iterator[TestClient]:
    application = create_app()

    def override_get_db() -> Iterator[Session]:
        yield db

    application.dependency_overrides[get_db] = override_get_db
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture
def make_user(db: Session) -> Callable[..., User]:
    def factory(
        role: str,
        *,
        name: str | None = None,
        student_no: str | None = None,
        email: str | None = None,
        password: str | None = None,
        status: UserStatus = UserStatus.ACTIVE,
    ) -> User:
        ordinal = _next(f"user:{role}")
        # 学号只属于学生：教师与管理员用邮箱登录，占着唯一索引位反而挡住房号复用。
        login = student_no or (f"S{ordinal:05d}" if role == UserRole.STUDENT.value else None)
        row = User(
            name=name or f"{role}测试用户{ordinal}",
            role=UserRole(role),
            status=status,
            student_no=login,
            email=email or f"{role.lower()}{ordinal}@example.edu.cn",
            password_hash=hash_password(password) if password else None,
        )
        db.add(row)
        db.commit()
        return row

    return factory


@pytest.fixture
def make_class(db: Session) -> Callable[..., TeachingClass]:
    """建一门课加一个班，并把学生与教师挂进名单；返回班级行。"""

    def factory(
        *,
        students: Sequence[User] = (),
        teachers: Sequence[User] = (),
    ) -> TeachingClass:
        ordinal = _next("class")
        course = Course(
            code=f"EE{ordinal:04d}",
            name=f"实验课程{ordinal}",
            academic_year="2026-2027",
            semester=1,
        )
        db.add(course)
        db.flush()
        teaching_class = TeachingClass(course_id=course.id, name=f"教学班{ordinal}")
        db.add(teaching_class)
        db.flush()
        for student in students:
            db.add(ClassStudent(class_id=teaching_class.id, student_id=student.id))
        for teacher in teachers:
            db.add(ClassTeacher(class_id=teaching_class.id, teacher_id=teacher.id))
        db.commit()
        return teaching_class

    return factory


@pytest.fixture
def bearer(db: Session) -> Callable[..., dict[str, str]]:
    """直接签发会话并返回请求头。

    口令校验有专门的用例，其余用例不必每个都跑一次 60 万轮 PBKDF2。
    """

    def factory(user: User, *, ttl_seconds: int = 3600) -> dict[str, str]:
        token, token_hash = new_session_token()
        db.add(
            AuthSession(
                user_id=user.id,
                token_hash=token_hash,
                expires_at=utc_now() + timedelta(seconds=ttl_seconds),
            )
        )
        db.commit()
        return {"Authorization": f"Bearer {token}"}

    return factory


@pytest.fixture
def make_experiment(db: Session) -> Callable[..., Experiment]:
    """在指定课程下建实验任务；``course_id`` 用 :func:`make_class` 返回值里的即可。

    ``class_ids`` 写下发范围（``experiment_class_targets``）：#9 的可见范围、名单差分与
    导入判定都以它为准，不传就等于一个班都没下发。
    """

    def factory(
        *,
        course_id: int,
        title: str | None = None,
        status: str = ExperimentStatus.PUBLISHED,
        class_ids: Sequence[int] = (),
        due_at: datetime | None = None,
    ) -> Experiment:
        ordinal = _next("experiment")
        experiment = Experiment(
            course_id=course_id,
            title=title or f"实验任务 {ordinal}",
            status=ExperimentStatus(status),
            due_at=due_at,
        )
        db.add(experiment)
        db.flush()
        for class_id in class_ids:
            db.add(ExperimentClassTarget(experiment_id=experiment.id, class_id=class_id))
        db.commit()
        return experiment

    return factory


@pytest.fixture
def make_template(db: Session) -> Callable[..., ReportTemplate]:
    """建一份模板及其章节，默认直接生效。

    章节是 #9 结构校验的依据，所以键与"是否必填"要能被用例点名——只给一个空模板的话，
    "缺必填章节"这类判定就没法写。
    """

    def factory(
        *,
        experiment_id: int,
        sections: Sequence[tuple[str, bool]] = (("purpose", True), ("result", True)),
        status: str = TemplateStatus.CONFIRMED,
        version: int | None = None,
    ) -> ReportTemplate:
        template = ReportTemplate(
            experiment_id=experiment_id,
            version=version if version is not None else _next(f"template:{experiment_id}"),
            name=f"测试模板{experiment_id}",
            status=TemplateStatus(status),
        )
        db.add(template)
        db.flush()
        for order, (key, required) in enumerate(sections):
            db.add(
                ReportTemplateSection(
                    template_id=template.id,
                    key=key,
                    title=f"章节 {key}",
                    answer_type=SectionAnswerType.TEXT,
                    required=required,
                    sort_order=order,
                )
            )
        db.commit()
        return template

    return factory


@pytest.fixture
def make_version(db: Session) -> Callable[..., ReportVersion]:
    """直接塞一版正文。

    状态机用例要的是"已经有内容"这个事实，而不是再走一遍自动保存；``updated_at`` 可以点名，
    草稿合并窗口与提交限流才测得准。
    """

    def factory(
        report: Report,
        *,
        version: int | None = None,
        kind: str = VersionKind.DRAFT,
        content: dict[str, object] | None = None,
        file_id: int | None = None,
        updated_at: datetime | None = None,
    ) -> ReportVersion:
        row = ReportVersion(
            report_id=report.id,
            version=version if version is not None else report.latest_version + 1,
            kind=VersionKind(kind),
            content=(
                content
                if content is not None
                else {"sections": {"purpose": {"text": "目的"}, "result": {"text": "结论"}}}
            ),
            content_hash="0" * 64,
            file_id=file_id,
        )
        db.add(row)
        report.latest_version = row.version
        db.flush()
        if updated_at is not None:
            row.updated_at = updated_at
        db.commit()
        return row

    return factory


@pytest.fixture
def make_report(db: Session) -> Callable[..., Report]:
    """建一份报告。

    模板按实验懒建：``reports.template_id`` 非空，但模板本身几乎不是被测对象，
    让每个用例都手搓一条 ``report_templates`` 只会淹没真正的断言。
    """

    def factory(
        *,
        experiment_id: int,
        student_id: int,
        status: str = ReportStatus.SUBMITTED,
        version: int = 1,
    ) -> Report:
        template = db.scalar(
            select(ReportTemplate).where(ReportTemplate.experiment_id == experiment_id)
        )
        if template is None:
            template = ReportTemplate(
                experiment_id=experiment_id,
                version=1,
                name="测试模板",
                status=TemplateStatus.CONFIRMED,
            )
            db.add(template)
            db.flush()
        submitted = None if status == ReportStatus.DRAFT else version
        report = Report(
            experiment_id=experiment_id,
            student_id=student_id,
            template_id=template.id,
            title=f"报告 {experiment_id}-{student_id}",
            status=ReportStatus(status),
            latest_version=version,
            submitted_version=submitted,
        )
        db.add(report)
        db.commit()
        return report

    return factory


@pytest.fixture
def sent_tasks(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, tuple[object, ...]]]:
    """截住队列投递。

    单元测试不开 broker（CI 也只有 MySQL service 容器），这里只记录"投了哪个任务、
    带什么参数"，让受理与恢复的用例能断言投递本身。#9 的提交与导入同样会投递解析任务，
    #17 的成绩导出也走同一条接缝，三个 service 一起换掉，用例才不会在 ``send_task`` 上撞连接超时。
    """
    calls: list[tuple[str, tuple[object, ...]]] = []

    def fake_send(self: object, task_name: str, *args: object) -> None:
        calls.append((task_name, args))

    monkeypatch.setattr(AiReviewService, "_send", fake_send)
    monkeypatch.setattr(ReportService, "_send", fake_send)
    monkeypatch.setattr(GradeService, "_send", fake_send)
    return calls


_COUNTERS: dict[str, int] = {}


def _next(key: str) -> int:
    """给测试数据生成互不冲突的编号：唯一索引（学号、邮箱、班名）在同一次运行里会重复建数据。"""
    _COUNTERS[key] = _COUNTERS.get(key, 0) + 1
    return _COUNTERS[key]
