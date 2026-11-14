"""数据模型不变量（issue #5）。

这些检查只读 ``Base.metadata``，不连数据库，因此在无 MySQL 的 CI 里也能挡住四类漂移：
命名超出 MySQL 64 字符标识符上限、JSON 字段越出"报告内容与动态量规"的授权范围、
新增枚举值写成小写导致状态值与接口契约不一致，以及手写迁移里的 ENUM 词表顺序与模型错位。
"""

from __future__ import annotations

import importlib
import re
from pathlib import Path

import pytest
from sqlalchemy import JSON, BigInteger, CheckConstraint, Enum, Index, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase

from app.db import (
    ai_audit,  # noqa: F401  模型调用流水在 app.db 层，不挂在业务模块下
    audit,  # noqa: F401  审计表在 app.db 层，不挂在业务模块下
)
from app.db.base import Base
from app.db.types import UTCDateTime

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MODULES_DIR = BACKEND_ROOT / "app" / "modules"

# issue #5 只授权两处 JSON：报告内容（结构随模板变化）与动态量规（维度定义随版本变化）。
# operation_logs.detail 是审计载荷，ai_evidences.locator 是标注定位（供 #29 UI 线扩展）；
# 后两条属于已评审的扩展，扩充白名单必须同步 docs/data-model.md。
JSON_COLUMN_WHITELIST = {
    ("ai_evidences", "locator"),
    ("operation_logs", "detail"),
    ("report_versions", "content"),
    ("rubric_versions", "config"),
}

# #5 验收要点"历史版本与操作记录表就位"：版本化行 + 审计流水，#9/#13/#17 都读它们。
HISTORY_AND_AUDIT_TABLES = {
    "operation_logs",
    "report_templates",
    "report_versions",
    "rubric_versions",
}


def _collect_tables_by_module() -> dict[str, set[str]]:
    mapping: dict[str, set[str]] = {}
    for path in sorted(MODULES_DIR.glob("*/models.py")):
        name = path.parent.name
        module = importlib.import_module(f"app.modules.{name}.models")
        mapping[name] = {
            model.__mapper__.local_table.name
            for model in vars(module).values()
            if isinstance(model, type)
            and issubclass(model, DeclarativeBase)
            and hasattr(model, "__mapper__")
        }
    return mapping


# 导入即登记，避免依赖用例执行顺序把元数据凑齐。
TABLES_BY_MODULE = _collect_tables_by_module()


def _unique_keys() -> set[tuple[str, tuple[str, ...]]]:
    return {
        (table.name, tuple(column.name for column in constraint.columns))
        for table in Base.metadata.tables.values()
        for constraint in table.constraints
        if isinstance(constraint, UniqueConstraint)
    }


def _index_keys() -> set[tuple[str, tuple[str, ...]]]:
    return {
        (table.name, tuple(column.name for column in index.columns))
        for table in Base.metadata.tables.values()
        for index in table.indexes
        if isinstance(index, Index)
    }


def test_metadata_covers_every_module_model() -> None:
    """``alembic/env.py`` 漏导入某个 models.py 会让 autogenerate 静默漏表。"""
    env_source = (BACKEND_ROOT / "alembic" / "env.py").read_text(encoding="utf-8")
    missing_imports = [
        name
        for name in TABLES_BY_MODULE
        if f"from app.modules.{name} import models" not in env_source
    ]
    assert not missing_imports, f"alembic/env.py 未导入这些模块的 models: {missing_imports}"

    mapped = {table for tables in TABLES_BY_MODULE.values() for table in tables}
    # 公共审计表属于 app.db 层，不挂在任何业务模块下。
    assert set(Base.metadata.tables) == mapped | {"operation_logs", "ai_model_call_logs"}


def test_no_module_table_is_owned_twice() -> None:
    """跨模块重复建表会让两份模型互相覆盖，迁移只能保住后导入的那个。"""
    seen: dict[str, str] = {}
    for module_name, tables in TABLES_BY_MODULE.items():
        for table in tables:
            assert table not in seen, f"{table} 同时属于 {seen[table]} 与 {module_name}"
            seen[table] = module_name


def test_identifier_lengths_fit_mysql_limit() -> None:
    names: list[str] = []
    for table in Base.metadata.tables.values():
        names.extend(index.name for index in table.indexes)
        names.extend(constraint.name for constraint in table.constraints)
    too_long = sorted(name for name in names if len(name) > 64)
    assert not too_long, f"标识符超过 MySQL 上限 64 字符: {too_long}"


def test_constraint_names_are_unique_within_scope() -> None:
    """索引名在表内唯一；外键名在库内唯一（MySQL 把外键名当作 schema 级对象）。"""
    for table in Base.metadata.tables.values():
        index_names = [index.name for index in table.indexes]
        assert len(index_names) == len(set(index_names)), table.name
        constraint_names = [constraint.name for constraint in table.constraints]
        assert len(constraint_names) == len(set(constraint_names)), table.name

    foreign_key_names = [
        foreign_key.constraint.name
        for table in Base.metadata.tables.values()
        for column in table.columns
        for foreign_key in column.foreign_keys
    ]
    duplicates = sorted(
        name for name in set(foreign_key_names) if foreign_key_names.count(name) > 1
    )
    assert not duplicates, f"外键名重复: {duplicates}"


def test_every_foreign_key_declares_delete_and_update_rules() -> None:
    """隐式 NO ACTION 会让删用户这类操作在生产里直接失败，规则必须写死在模型上。"""
    for table in Base.metadata.tables.values():
        for column in table.columns:
            for foreign_key in column.foreign_keys:
                target = f"{table.name}.{column.name}"
                assert foreign_key.ondelete is not None, f"{target} 缺少 ondelete"
                assert foreign_key.onupdate is not None, f"{target} 缺少 onupdate"


def test_json_columns_stay_inside_the_whitelist() -> None:
    found = {
        (table.name, column.name)
        for table in Base.metadata.tables.values()
        for column in table.columns
        if isinstance(column.type, JSON)
    }
    assert found == JSON_COLUMN_WHITELIST


def test_enum_values_are_upper_snake_case() -> None:
    pattern = re.compile(r"^[A-Z][A-Z0-9]*(_[A-Z0-9]+)*$")
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if isinstance(column.type, Enum):
                bad = [value for value in column.type.enums if not pattern.match(value)]
                assert not bad, f"{table.name}.{column.name} 枚举值不合规: {bad}"


# 手改枚举词表的迁移：位置漂移在 MySQL 上是静默的数据损坏，词表必须与模型逐位一致。
ENUM_WORD_TABLES = [
    (
        "b7e91f4d2a6c_report_submission.py",
        "STATUS_NEW",
        ("reports", "status"),
    ),
    (
        "2f6c48ab91d3_publication_draft_batches.py",
        "PUBLICATION_NEW",
        ("grade_publications", "status"),
    ),
]


@pytest.mark.parametrize(("migration_file", "constant", "column_ref"), ENUM_WORD_TABLES)
def test_migration_enum_word_table_matches_the_model_order(
    migration_file: str, constant: str, column_ref: tuple[str, str]
) -> None:
    """MySQL 的 ENUM 按位置存取：手写的词表与模型声明顺序差一项，历史行就静默读成另一个状态，
    而测试用的 SQLite 把 ENUM 存成 VARCHAR，事后看不出错位。"""
    source = (BACKEND_ROOT / "alembic" / "versions" / migration_file).read_text(encoding="utf-8")
    block = re.search(rf"{constant} = \((.*?)\)", source, re.DOTALL)
    assert block, f"迁移里找不到 {constant}，词表若换了写法需同步这条检查"
    declared = re.findall(r'"([A-Z][A-Z0-9_]*)"', block.group(1))
    status_column = Base.metadata.tables[column_ref[0]].columns[column_ref[1]]
    assert declared == list(status_column.type.enums), (
        f"迁移词表 {declared} 与模型 {list(status_column.type.enums)} 顺序不一致"
    )


def test_time_columns_use_the_utc_type() -> None:
    """DATETIME 裸列会写进本机时区，读出来就是错的时间。"""
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if column.name.endswith("_at"):
                assert isinstance(column.type, UTCDateTime), f"{table.name}.{column.name}"


def test_every_table_has_int64_primary_key() -> None:
    for table in Base.metadata.tables.values():
        primary_key = list(table.primary_key.columns)
        assert [column.name for column in primary_key] == ["id"], table.name
        assert isinstance(primary_key[0].type, BigInteger), table.name


def test_every_table_is_named_and_indexed_by_convention() -> None:
    for table in Base.metadata.tables.values():
        assert re.match(r"^[a-z][a-z0-9_]*$", table.name), table.name
        assert table.primary_key.name == f"pk_{table.name}"
        for constraint in table.constraints:
            if isinstance(constraint, UniqueConstraint):
                columns = [column.name for column in constraint.columns]
                if len(columns) == 1:
                    assert constraint.name == f"uq_{table.name}_{columns[0]}", constraint.name
            if isinstance(constraint, CheckConstraint):
                assert constraint.name.startswith(f"ck_{table.name}_"), constraint.name


def test_history_and_audit_tables_are_present() -> None:
    missing = HISTORY_AND_AUDIT_TABLES - set(Base.metadata.tables)
    assert not missing, f"历史版本或操作记录表缺失: {sorted(missing)}"


def test_unique_constraints_cover_business_keys() -> None:
    """全量设置与幂等提交接口靠这些唯一键做 upsert，缺一个就会写出重复行。"""
    expected = {
        ("ai_review_job_items", ("job_id", "report_id")),
        ("ai_review_jobs", ("idempotency_key",)),
        ("class_students", ("class_id", "student_id")),
        ("class_teachers", ("class_id", "teacher_id")),
        ("experiment_class_targets", ("experiment_id", "class_id")),
        ("grade_publication_items", ("publication_id", "report_id")),
        ("report_import_batches", ("idempotency_key",)),
        ("report_submissions", ("idempotency_key",)),
        ("report_template_sections", ("template_id", "key")),
        ("report_templates", ("experiment_id", "version")),
        ("report_versions", ("report_id", "version")),
        ("reports", ("experiment_id", "student_id")),
        ("rubric_dimensions", ("rubric_version_id", "key")),
        ("rubric_versions", ("rubric_id", "version")),
        ("teacher_dimension_scores", ("review_id", "dimension_id")),
    }
    actual = _unique_keys()
    assert expected <= actual, f"缺少唯一键: {sorted(expected - actual)}"


def test_indexes_back_the_query_shapes_named_in_the_contract() -> None:
    """列表页与轮询按 (归属, 状态) 与 (状态, 时间) 过滤，索引必须已经建好。

    四处 ``file_id`` 是反查方向——"这个文件被哪些导出/证据/材料/导入版本引用"（#11 的保留期与
    #8 的删除保护都要走它），InnoDB 也会为外键自动补一个这种索引，但那个名字不在我们的
    元数据里，所以列在这里的是"由迁移显式建、名字由 NAMING_CONVENTION 定"。
    """
    expected = {
        ("ai_evidences", ("file_id",)),
        ("ai_evidences", ("result_id",)),
        ("ai_review_job_items", ("report_id", "status")),
        ("ai_review_jobs", ("status", "created_at")),
        ("experiment_materials", ("file_id",)),
        ("files", ("class_id", "category", "status")),
        ("files", ("owner_user_id", "created_at")),
        ("grade_exports", ("file_id",)),
        ("grade_publication_items", ("student_id", "created_at")),
        ("operation_logs", ("actor_user_id", "created_at")),
        ("operation_logs", ("target_type", "target_id", "created_at")),
        ("report_anomalies", ("kind", "status")),
        ("report_anomalies", ("report_id", "status")),
        ("report_import_batches", ("experiment_id",)),
        ("report_import_items", ("batch_id", "outcome")),
        ("report_submissions", ("report_id", "submitted_at")),
        ("report_versions", ("file_id",)),
        ("reports", ("experiment_id", "status")),
        ("reports", ("import_batch_id",)),
        ("reports", ("student_id", "status")),
        ("teacher_reviews", ("reviewer_id", "status")),
    }
    actual = _index_keys()
    assert expected <= actual, f"缺少索引: {sorted(expected - actual)}"


def test_column_count_matches_migration_baseline() -> None:
    """表数或列总数变化说明基线迁移需要重新生成或补一次手写迁移。"""
    assert len(Base.metadata.tables) == 42
    assert sum(len(table.columns) for table in Base.metadata.tables.values()) == 435


def test_audit_table_carries_no_foreign_keys() -> None:
    """审计必须活过账号清理，也让 ``app.db`` 不反向依赖业务模块。"""
    table = Base.metadata.tables["operation_logs"]
    assert not list(table.foreign_keys)
