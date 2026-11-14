"""files 模块依赖装配点。

路由从 ``app.api.deps`` 取会话与角色守卫，从本模块取 service 与存储客户端。
存储客户端单独做成依赖，是为了让上传用例能在没有桶、没有网络的环境里跑：
夹具注入假客户端，断言"签出去的地址、发出去的字节、落库的状态"，而不是断言 S3 是否活着。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from app.api.deps import DbSession
from app.core.config import get_settings
from app.core.storage import S3Storage, StorageClient
from app.modules.files.service import FileService


def get_storage() -> StorageClient:
    return S3Storage.from_settings(get_settings())


StorageDep = Annotated[StorageClient, Depends(get_storage)]


def get_file_service(db: DbSession, storage: StorageDep) -> FileService:
    return FileService(db, storage)
