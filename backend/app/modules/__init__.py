"""业务模块注册表。

新增模块：建立 ``app/modules/<name>/`` 包、导出 ``MODULE``，并在此登记。
禁止在此处导入模块内部实现（models/repository），只登记挂载信息。
"""

from __future__ import annotations

from app.modules import (
    ai_review,
    audit,
    auth,
    experiments,
    files,
    grades,
    reports,
    review,
    teaching,
    users,
)
from app.modules.registry import ModuleSpec

MODULES: tuple[ModuleSpec, ...] = (
    auth.MODULE,
    users.MODULE,
    teaching.MODULE,
    experiments.MODULE,
    reports.MODULE,
    ai_review.MODULE,
    review.MODULE,
    grades.MODULE,
    # 横切模块：其他模块引用它的 file_id，但它不反过来依赖任何模块。
    # 注册顺序即 /api/v1/meta 的展示顺序，追加在业务模块之后。
    files.MODULE,
    # 审计只读面：读 operation_logs 并批量回填操作人姓名；写入口仍分散在各业务模块。
    audit.MODULE,
)
