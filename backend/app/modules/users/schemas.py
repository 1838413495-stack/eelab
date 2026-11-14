"""users 模块的请求与响应模型（issue #6）。

契约见 docs/api-contract-draft.md 第 3 节；``PATCH`` 遵循规范第 6 节——只改传入的字段，
可空字段传 ``null`` 表示清空（``name`` 与 ``status`` 在表上非空，不接受清空）。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.core.response import UtcDatetime
from app.core.security import RoleName

NAME_MAX_LENGTH = 64
REASON_MAX_LENGTH = 255


class UserOut(BaseModel):
    """账号档案；邮箱只对本人和管理员返回完整值由 #31 决定，这里先按可见即完整。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    student_no: str | None
    email: str | None
    phone: str | None
    role: str
    status: str
    last_login_at: UtcDatetime | None
    created_at: UtcDatetime


class CreateUserRequest(BaseModel):
    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH)
    role: RoleName
    password: str = Field(min_length=8, max_length=256, description="至少 8 位")
    student_no: str | None = Field(default=None, min_length=1, max_length=32)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)


class UpdateUserRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=NAME_MAX_LENGTH)
    email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=32)
    status: str | None = Field(default=None, pattern="^(ACTIVE|DISABLED)$")


class ChangeRoleRequest(BaseModel):
    role: RoleName
    reason: str | None = Field(default=None, max_length=REASON_MAX_LENGTH)


class RoleChangeOut(BaseModel):
    """角色变更留痕的回显：改前改后与操作人，前端据此提示"权限已即时生效"。"""

    id: int
    user_id: int
    from_role: str | None
    to_role: str
    operator_id: int
    reason: str | None
    created_at: UtcDatetime
