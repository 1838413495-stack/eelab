"""模块注册契约。"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import APIRouter
from fastapi.params import Depends


@dataclass(frozen=True, slots=True)
class ModuleSpec:
    """一个业务模块对外暴露的挂载信息。

    模块自带 ``router`` 与模块级 ``dependencies``，应用工厂只负责遍历注册表，
    新增模块不需要修改 ``create_app``。

    ``public`` 表示装配处不注入全局会话依赖，由模块自己逐个接口声明鉴权——只有 #6 的 ``auth``
    用它：``login`` 必须免会话可调，``logout``/``me`` 各自显式依赖当前身份。
    其余模块默认受保护，新增模块不需要记得补依赖。
    """

    name: str
    prefix: str
    router: APIRouter
    description: str = ""
    dependencies: tuple[Depends, ...] = ()
    public: bool = False
