"""文件服务模块。上传策略与签名地址由 #8 实现并通过 MODULE 挂载。"""

from __future__ import annotations

from app.modules.files.router import router
from app.modules.registry import ModuleSpec

MODULE = ModuleSpec(
    name="files",
    prefix="/files",
    router=router,
    description="文件元数据、上传策略与签名地址（#8）",
)
