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
    """

    name: str
    prefix: str
    router: APIRouter
    description: str = ""
    dependencies: tuple[Depends, ...] = ()
