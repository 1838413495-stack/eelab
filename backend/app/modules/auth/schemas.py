"""认证接口的请求与响应模型（issue #6）。

字段名与 docs/api-contract-draft.md 第 2 节一致：``GET /auth/me`` 的 ``data`` 至少含
``user_id``、``name``、``role``、``class_ids``、``course_ids``，#20 的登录页与路由守卫直接依赖它。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.core.response import UtcDatetime
from app.core.security import CurrentUser, RoleName


class LoginRequest(BaseModel):
    # 学生用学号、教师与管理员用邮箱；两者都在 users 表上有唯一索引。
    login: str = Field(min_length=1, max_length=255, description="学号或邮箱")
    password: str = Field(min_length=1, max_length=256)


class Identity(BaseModel):
    user_id: int
    name: str
    role: RoleName
    class_ids: list[int] = Field(description="可见教学班；管理员为空数组表示不限范围")
    course_ids: list[int] = Field(description="可见课程，由可见班级所属课程推出")

    model_config = ConfigDict(from_attributes=True)

    @classmethod
    def of(cls, user: CurrentUser) -> Identity:
        """用 model_validate 而不是构造器：role 在核心层是 str，这里按契约枚举校验。"""
        return cls.model_validate(
            {
                "user_id": user.user_id,
                "name": user.name,
                "role": user.role,
                "class_ids": list(user.class_ids),
                "course_ids": list(user.course_ids),
            }
        )


class LoginData(BaseModel):
    token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_at: UtcDatetime
    user: Identity
