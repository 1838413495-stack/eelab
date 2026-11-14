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
from datetime import timedelta

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("LOG_LEVEL", "WARNING")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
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
from app.modules.auth import models as _auth_models  # noqa: F401  建表需要 auth_sessions
from app.modules.auth.models import AuthSession
from app.modules.experiments import models as _experiments_models  # noqa: F401
from app.modules.grades import models as _grades_models  # noqa: F401
from app.modules.reports import models as _reports_models  # noqa: F401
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


_COUNTERS: dict[str, int] = {}


def _next(key: str) -> int:
    """给测试数据生成互不冲突的编号：唯一索引（学号、邮箱、班名）在同一次运行里会重复建数据。"""
    _COUNTERS[key] = _COUNTERS.get(key, 0) + 1
    return _COUNTERS[key]
