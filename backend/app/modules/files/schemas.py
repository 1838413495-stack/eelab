"""文件服务的请求与响应模型（issue #8）。

契约见 docs/api-conventions.md 第 10 节与 docs/api-contract-draft.md 第 7 节。
统一字段（``file_id``/``name``/``size_bytes``/``content_type``/``url``/``expires_at``）里
``url`` 与 ``expires_at`` 只出现在签名地址响应中：元数据可以被缓存与序列化，
带签名的地址是会过期的能力凭证，两者混在一个模型里迟早有人把它存进前端本地存储。

``upload_id`` 与 ``file_id`` 是同一个 ID：初始化即建元数据行，不再引入第二个只描述同一对象的 ID。
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.core.response import UtcDatetime
from app.modules.files.models import File, FileCategory, FileVisibility

NAME_MAX_LENGTH = 255


class CreateUploadRequest(BaseModel):
    """初始化一次上传。

    ``size_bytes`` 是客户端声明值，作用是先把明显超限的请求挡在写库之前；
    真实大小以 ``complete`` 时 ``HEAD`` 读回的结果为准，不符就 409。
    """

    name: str = Field(min_length=1, max_length=NAME_MAX_LENGTH, description="原始文件名")
    content_type: str = Field(
        min_length=3, max_length=128, description="MIME 类型；按类别白名单校验，不接受通配"
    )
    size_bytes: int = Field(gt=0, description="声明字节数")
    category: FileCategory
    visibility: FileVisibility = FileVisibility.PRIVATE
    class_id: int | None = Field(
        default=None, description="可见范围归属的班级；CLASS 必填，PRIVATE 应留空"
    )

    @model_validator(mode="after")
    def _check_visibility_shape(self) -> CreateUploadRequest:
        if self.visibility is FileVisibility.CLASS and self.class_id is None:
            raise ValueError("visibility 为 CLASS 时必须给出 class_id")
        if self.visibility is FileVisibility.PUBLIC and self.class_id is not None:
            raise ValueError("visibility 为 PUBLIC 时 class_id 无意义，请留空")
        return self


class FileOut(BaseModel):
    """文件元数据。二进制响应与签名地址都不使用这个模型。"""

    file_id: int
    name: str
    size_bytes: int
    content_type: str
    category: str
    visibility: str
    status: str
    owner_user_id: int
    class_id: int | None
    # 直传算不出摘要，前端不应假设它总是存在。
    sha256: str | None
    created_at: UtcDatetime
    uploaded_at: UtcDatetime | None

    @classmethod
    def from_row(cls, row: File) -> FileOut:
        return cls(
            file_id=row.id,
            name=row.name,
            size_bytes=row.size_bytes,
            content_type=row.content_type,
            category=row.category.value,
            visibility=row.visibility.value,
            status=row.status.value,
            owner_user_id=row.owner_user_id,
            class_id=row.class_id,
            sha256=row.sha256,
            created_at=row.created_at,
            uploaded_at=row.uploaded_at,
        )


class UploadPlanOut(BaseModel):
    """直传或代理上传的完整操作说明。

    ``headers`` 不是可选装饰：预签名 PUT 参与签名的 ``Content-Type`` 必须与请求头逐字一致，
    少发或多发一个字符都是 ``SignatureDoesNotMatch``，因此前端照原样发出即可。
    ``mode`` 为 PROXY 时 ``url`` 是本服务的相对路径，不经过对象存储。
    """

    mode: Literal["DIRECT", "PROXY"]
    method: str
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    # PROXY 打的是本服务的接口，不存在"地址过期"，只有"这一行还停在 PENDING"——不伪造窗口。
    expires_at: UtcDatetime | None
    file: FileOut


class SignedUrlOut(BaseModel):
    """带有效期的签名地址。响应只在这里出现 ``url``。"""

    file_id: int
    url: str
    expires_at: UtcDatetime
    content_type: str
    name: str
    purpose: Literal["DOWNLOAD", "PREVIEW"]
