"""Alembic 运行环境：URL 与元数据都来自应用本身，避免两套配置漂移。"""

from __future__ import annotations

import sys
from logging.config import fileConfig
from pathlib import Path
from typing import Any

from alembic import context
from sqlalchemy import engine_from_config, pool

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import get_settings  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.types import UTCDateTime  # noqa: E402

# 表模型只在迁移运行面内聚：只有被导入的模型才参与 autogenerate。
# 新增业务模块的 models.py 时必须在这里补一行导入，否则迁移会静默漏表，
# tests/test_data_models.py::test_metadata_covers_every_module_model 会拦住这种遗漏。
from app.db import ai_audit  # noqa: E402, F401
from app.db import audit  # noqa: E402, F401
from app.modules.ai_review import models as _ai_review_models  # noqa: E402, F401
from app.modules.auth import models as _auth_models  # noqa: E402, F401
from app.modules.experiments import models as _experiments_models  # noqa: E402, F401
from app.modules.files import models as _files_models  # noqa: E402, F401
from app.modules.grades import models as _grades_models  # noqa: E402, F401
from app.modules.reports import models as _reports_models  # noqa: E402, F401
from app.modules.review import models as _review_models  # noqa: E402, F401
from app.modules.teaching import models as _teaching_models  # noqa: E402, F401
from app.modules.users import models as _users_models  # noqa: E402, F401

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

settings = get_settings()
config.set_main_option("sqlalchemy.url", settings.database_url)

target_metadata = Base.metadata


def render_item(type_: str, obj: object, autogen_context: Any) -> str | bool:
    """自定义列类型在迁移里的可重放写法。

    Alembic 默认按 ``repr`` 渲染未知类型，会写出 ``app.db.types.UTCDateTime(fsp=3)`` 这种
    迁移文件里没有导入、也无法执行的表达式。注意返回 ``False`` 才是"用默认渲染"，
    返回 ``None`` 会把这一项渲染成空。
    """
    if type_ == "type" and isinstance(obj, UTCDateTime):
        autogen_context.imports.add("from app.db.types import UTCDateTime")
        return "UTCDateTime()"
    return False


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        compare_type=True,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_item=render_item,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            render_item=render_item,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
