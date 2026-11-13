"""用户与角色模块。业务端点由 #6、#31 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.registry import ModuleSpec
from app.modules.users.router import router

MODULE = ModuleSpec(
    name="users",
    prefix="/users",
    router=router,
    description="用户账号、角色与教学组织成员关系（#6、#31）",
)
