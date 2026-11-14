"""业务模块注册表。

新增模块：建立 ``app/modules/<name>/`` 包、导出 ``MODULE``，并在此登记。
禁止在此处导入模块内部实现（models/repository），只登记挂载信息。
"""

from __future__ import annotations

from app.modules import (
    ai_review,
    auth,
    experiments,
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
)
