"""迁移可重放校验（issue #5 验收要点）。

只有拿到一个可丢弃的 MySQL 库时才运行：``MIGRATION_TEST_URL`` 指向空 schema，
测试在其中执行 ``upgrade head -> downgrade base -> upgrade head``，
并核对 DDL 层的外键与索引数量，确认"迁移可重放、外键与索引齐备"这条验收标准。

本地默认跳过（绝不碰开发库 ``eelab``）；CI 用 MySQL service 容器提供这个空库。
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, make_url

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_TEST_URL = os.environ.get("MIGRATION_TEST_URL", "")

EXPECTED_TABLES = 42
EXPECTED_FOREIGN_KEYS = 100
EXPECTED_DECLARED_INDEXES = 87  # MySQL 会为未覆盖的外键列自动补索引，实际只多不少
# 迁移是一条线性链，新增迁移只在末尾追加，别让这里变成需要人工排序的清单。
REVISION_CHAIN = (
    "429fe21c8dba",
    "ff262f8ea87f",
    "235951d8cbb9",
    "b7e91f4d2a6c",
    "8c1f2b6a4e91",
    "3d7a9c2e1b04",
    "2f6c48ab91d3",
)
HEAD_REVISION = REVISION_CHAIN[-1]

pytestmark = pytest.mark.skipif(
    not MIGRATION_TEST_URL,
    reason="未设置 MIGRATION_TEST_URL（指向空 MySQL schema）时跳过迁移重放校验",
)


def alembic(*args: str) -> str:
    """在子进程里跑 alembic：既贴近运维实际执行方式，也绕开 Settings 的进程内缓存。"""
    env = {**os.environ, "DATABASE_URL": MIGRATION_TEST_URL}
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    output = f"{completed.stdout}{completed.stderr}"
    assert completed.returncode == 0, f"alembic {' '.join(args)} 失败:\n{output}"
    return output


def schema_counts() -> tuple[set[str], int, int]:
    engine = create_engine(MIGRATION_TEST_URL)
    try:
        inspector = inspect(engine)
        tables = {name for name in inspector.get_table_names() if name != "alembic_version"}
        foreign_keys = sum(len(inspector.get_foreign_keys(name)) for name in tables)
        indexes = sum(len(inspector.get_indexes(name)) for name in tables)
        return tables, foreign_keys, indexes
    finally:
        engine.dispose()


@pytest.fixture(scope="module")
def empty_schema() -> Iterator[None]:
    assert make_url(MIGRATION_TEST_URL).database, "MIGRATION_TEST_URL 必须带库名"
    assert schema_counts()[0] == set(), (
        f"{make_url(MIGRATION_TEST_URL).database} 不是空库，拒绝在其上跑迁移重放"
    )
    yield


@pytest.fixture(scope="module")
def upgraded(empty_schema: None) -> None:
    output = alembic("upgrade", "head")
    for revision in REVISION_CHAIN:
        assert revision in output, f"upgrade head 没有执行 {revision}：\n{output}"


def test_models_match_ddl_without_pending_operations(upgraded: None) -> None:
    """有漂移时 ``alembic check`` 返回非零，说明 models.py 与迁移文件已经对不上。"""
    assert "No new upgrade operations detected." in alembic("check")


def test_ddl_carries_every_declared_foreign_key(upgraded: None) -> None:
    """元数据里的外键必须真的落到 DDL 上，否则级联规则只在 ORM 层生效。"""
    tables, foreign_keys, indexes = schema_counts()
    assert len(tables) == EXPECTED_TABLES
    assert foreign_keys == EXPECTED_FOREIGN_KEYS
    assert indexes >= EXPECTED_DECLARED_INDEXES


def test_downgrade_and_replay_round_trip(upgraded: None) -> None:
    """可重放 = 删干净再建一遍仍然成功；这一步同时拦住 1553 那类降级死锁。"""
    alembic("downgrade", "base")
    assert schema_counts()[0] == set()

    alembic("upgrade", "head")
    tables, foreign_keys, _ = schema_counts()
    assert (len(tables), foreign_keys) == (EXPECTED_TABLES, EXPECTED_FOREIGN_KEYS)
    assert HEAD_REVISION in alembic("current")


def test_offline_sql_renders_both_directions(empty_schema: None) -> None:
    """``--sql`` 给 DBA 出评审脚本，必须在没有连接的情况下也能渲染。"""
    upgrade_sql = alembic("upgrade", "base:head", "--sql")
    downgrade_sql = alembic("downgrade", "head:base", "--sql")
    assert upgrade_sql.count("CREATE TABLE") == EXPECTED_TABLES + 1  # 含 alembic_version
    assert downgrade_sql.count("DROP TABLE") == EXPECTED_TABLES
    # 删表会连带删索引，而 MySQL 禁止删除仍被外键使用的索引（1553）：随表消失的索引不写显式删除，
    # 只有补在既有表上的六处才需要在降级里点名，且必须排在断外键之后：
    # #8 的两处 file_id，#9 的 report_versions.file_id 与 reports.import_batch_id，
    # #13 的 task_understanding_job_id，以及 #16 的 grade_publications 幂等键唯一约束
    # （UNIQUE 渲染成 DROP INDEX，它不被任何外键使用，删它不会踩 1553）。
    assert downgrade_sql.count("DROP INDEX") == 6
    assert " ON files" not in downgrade_sql
