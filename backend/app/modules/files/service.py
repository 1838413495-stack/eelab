"""files 模块业务入口（issue #8）：上传策略、完成核对、签名地址与读取范围。

事务提交与回滚在本层控制，路由层不直接操作会话；存储客户端由 ``deps`` 注入，
测试因此不需要桶和网络——三条接缝（``put`` / ``head`` / ``presign_*``）全部换成假实现。

权限口径（docs/api-conventions.md 第 8、10 节）：

- **写只认本人**：初始化那一行只有上传者能代理上传或 ``complete``。管理员也不例外，
  否则"谁的作业"这个问题在审计里就答不出来。
- **读按 ``(visibility, class_id)``**：PRIVATE 仅本人与管理员，CLASS 仅班内在册成员与
  任课教师（两者的 ``class_ids`` 都由 #6 每次请求现算），PUBLIC 任何已登录账号。
- 越界是 ``AUTH_FORBIDDEN`` 而不是 ``FILE_*``：与 #6/#10 同一口径，前端只分支一次。
  与"记录不存在"（404）区分开是刻意的——内部系统里"这个 ID 存在但你看不到"本来就是有用信息，
  教师据此知道学生传过东西，而学生之间因此只能靠猜 ID。
"""

from __future__ import annotations

import hashlib
import re
import urllib.parse
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from http import HTTPStatus
from typing import Final, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ErrorCode
from app.core.security import ROLE_ADMIN, ROLE_TEACHER, CurrentUser, ensure_role, forbidden
from app.core.storage import ObjectNotFound, StorageClient, StorageUnavailable
from app.db.audit import record_operation
from app.db.types import utc_now
from app.modules.files.errors import (
    already_uploaded,
    not_found,
    not_ready,
    object_missing,
    preview_unsupported,
    size_mismatch,
    too_large,
    type_not_allowed,
)
from app.modules.files.models import File, FileCategory, FileStatus, FileVisibility

MiB: Final = 1024 * 1024

UploadMode = Literal["DIRECT", "PROXY"]
UrlPurpose = Literal["DOWNLOAD", "PREVIEW"]


@dataclass(frozen=True, slots=True)
class CategoryPolicy:
    """类别白名单：上限与可接受类型都在代码里。

    这是产品规则而不是环境差异，所以不进配置——运维改配置能放开大小可以理解，
    能放开"课件可以是 .html"则一定是事故。
    """

    max_bytes: int
    content_types: tuple[str, ...]


CATEGORY_POLICY: Final[dict[FileCategory, CategoryPolicy]] = {
    FileCategory.MATERIAL: CategoryPolicy(
        200 * MiB,
        (
            "application/pdf",
            "application/zip",
            "application/msword",
            "application/vnd.ms-excel",
            "application/vnd.ms-powerpoint",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.openxmlformats-officedocument.presentationml.presentation",
            "text/plain",
        ),
    ),
    FileCategory.REPORT: CategoryPolicy(
        80 * MiB,
        (
            "application/pdf",
            "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "text/plain",
        ),
    ),
    FileCategory.IMAGE: CategoryPolicy(
        20 * MiB,
        ("image/png", "image/jpeg", "image/webp", "image/gif"),
    ),
    FileCategory.EXPORT: CategoryPolicy(
        50 * MiB,
        (
            "text/csv",
            # #17 导出产物显式带 charset：浏览器与 Excel 都不用猜编码。
            "text/csv; charset=utf-8",
            "application/pdf",
            "application/zip",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ),
    ),
}

# 内联预览只对浏览器自己能渲染的类型开放。image/svg+xml 看着像图片，
# 但内联渲染时它是可以带脚本的文档，因此白名单里没有它——需要 SVG 就下载。
PREVIEWABLE_CONTENT_TYPES: Final = frozenset(
    {"application/pdf", "image/png", "image/jpeg", "image/webp", "image/gif"}
)

_EXTENSION_PATTERN: Final = re.compile(r"^[a-z0-9]{1,8}$")


@dataclass(frozen=True, slots=True)
class UploadPlan:
    """服务端替调用方选好的上传方式。

    ``expires_at`` 只在 DIRECT 下有值：那是预签名地址真正的失效时刻。代理上传打的是本服务的
    接口，不存在"地址过期"，只有"这一行还停在 PENDING"——不去伪造一个没人检查的窗口。
    """

    file: File
    mode: UploadMode
    method: str
    url: str
    headers: dict[str, str]
    expires_at: datetime | None


@dataclass(frozen=True, slots=True)
class SignedLink:
    file: File
    url: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class FileObjectRef:
    """跨模块给 Worker / 解析器用的最小只读引用，避免直接导入 files.models。"""

    file_id: int
    storage_key: str
    content_type: str
    name: str
    size_bytes: int
    status: str


class FileService:
    def __init__(
        self, db: Session, storage: StorageClient, settings: Settings | None = None
    ) -> None:
        self.db = db
        self.storage = storage
        self.settings = settings or get_settings()

    # ------------------------------------------------------------------ 上传

    def init_upload(
        self,
        *,
        actor: CurrentUser,
        name: str,
        content_type: str,
        size_bytes: int,
        category: FileCategory,
        visibility: FileVisibility = FileVisibility.PRIVATE,
        class_id: int | None = None,
    ) -> UploadPlan:
        """开好对象键并落一行 PENDING 元数据，字节一个都没收。

        先校验后写库：策略不合格的请求不该在 ``files`` 里留下永远传不完整的行。
        """
        self._assert_content_type(category, content_type)
        self._assert_declared_size(category, size_bytes)
        self._assert_publishable(actor, visibility, class_id)

        row = File(
            owner_user_id=actor.user_id,
            class_id=class_id,
            category=category,
            visibility=visibility,
            status=FileStatus.PENDING,
            name=name.strip(),
            storage_key=self._new_key(category, name),
            content_type=content_type,
            size_bytes=size_bytes,
        )
        self.db.add(row)
        self.db.commit()

        # 小文件走代理：一次请求拿到 sha256，前端不用处理跨源与签名头；
        # 大文件必须直传，字节不能两次穿过进程。S3_PROXY_MAX_BYTES=0 即全部直传。
        if 0 < size_bytes <= self.settings.s3_proxy_max_bytes:
            return UploadPlan(
                file=row,
                mode="PROXY",
                method="PUT",
                url=f"{self.settings.api_v1_prefix}/files/uploads/{row.id}",
                headers={},
                expires_at=None,
            )

        with _mapped_storage(row.id):
            signed = self.storage.presign_put(
                row.storage_key, row.content_type, self.settings.s3_presign_upload_ttl_s
            )
        return UploadPlan(
            file=row,
            mode="DIRECT",
            method=signed.method,
            url=signed.url,
            headers=signed.headers,
            expires_at=utc_now() + timedelta(seconds=self.settings.s3_presign_upload_ttl_s),
        )

    def upload_proxied(self, *, actor: CurrentUser, file_id: int, body: bytes) -> File:
        """小文件代理上传：字节进内存、算摘要、写桶，一次调用即完成。"""
        row = self._writable(actor, file_id)
        if row.status is FileStatus.READY:
            raise already_uploaded(file_id)

        limit = min(self.settings.s3_proxy_max_bytes, self._limit_bytes(row.category))
        if len(body) > limit:
            raise too_large(len(body), limit)
        if len(body) != row.size_bytes:
            raise size_mismatch(file_id, row.size_bytes, len(body))

        digest = hashlib.sha256(body).hexdigest()
        with _mapped_storage(row.id):
            self.storage.put(row.storage_key, body, row.content_type)
        self._finalize(row, size_bytes=len(body), sha256=digest, actor=actor, mode="PROXY")
        return row

    def complete(self, *, actor: CurrentUser, file_id: int) -> File:
        """直传收尾：以 ``HEAD`` 读回的客观大小为准。

        声明值只用来提前挡住明显超限的请求，落库的是网关看到的字节数。
        """
        row = self._writable(actor, file_id)
        if row.status is FileStatus.READY:
            raise already_uploaded(file_id)

        try:
            head = self.storage.head(row.storage_key)
        except ObjectNotFound as exc:
            raise object_missing(file_id) from exc
        except StorageUnavailable as exc:
            raise storage_unavailable(file_id) from exc
        limit = self._limit_bytes(row.category)
        if head.size_bytes > limit:
            raise too_large(head.size_bytes, limit)
        if head.size_bytes != row.size_bytes:
            raise size_mismatch(file_id, row.size_bytes, head.size_bytes)

        # content_type 保持声明值：它已过白名单，且预签名 PUT 把它签进了请求，
        # 这里若改采网关回显，等于给白名单开一扇"浏览器发什么就记什么"的后门。
        self._finalize(row, size_bytes=head.size_bytes, sha256=None, actor=actor, mode="DIRECT")
        return row

    def store_generated(
        self,
        *,
        actor: CurrentUser,
        name: str,
        content_type: str,
        body: bytes,
        category: FileCategory,
    ) -> File:
        """系统生成文件（#17 导出产物等）的服务端一次写定入口。

        客户端上传那套"先声明再传"在这里不成立：字节是我们自己产出的，大小与摘要当场可算，
        不该存在 PENDING 的观察窗口。策略校验原样复用（白名单与双重上限对系统文件同样有效），
        桶写失败则整行不落库——元数据行与桶对象同生共死，库里不会留下指向空气的行。
        """
        self._assert_content_type(category, content_type)
        self._assert_declared_size(category, len(body))
        row = File(
            owner_user_id=actor.user_id,
            class_id=None,
            category=category,
            visibility=FileVisibility.PRIVATE,
            status=FileStatus.PENDING,
            name=name.strip(),
            storage_key=self._new_key(category, name),
            content_type=content_type,
            size_bytes=len(body),
            sha256=hashlib.sha256(body).hexdigest(),
        )
        self.db.add(row)
        # flush 而不是 commit：拿到主键好让存储故障带上 file_id，但整行仍在本事务里，
        # 桶写失败时调用方回滚即可，不留 PENDING 垃圾行。
        self.db.flush()

        with _mapped_storage(row.id):
            self.storage.put(row.storage_key, body, row.content_type)
        row.status = FileStatus.READY
        row.uploaded_at = utc_now()
        record_operation(
            self.db,
            action="file.store_generated",
            target_type="file",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=row.id,
            detail={
                "mode": "GENERATED",
                "category": row.category.value,
                "size_bytes": row.size_bytes,
                "sha256": row.sha256,
            },
        )
        self.db.commit()
        return row

    # ------------------------------------------------------------------ 取用

    def signed_link(self, *, actor: CurrentUser, file_id: int, purpose: UrlPurpose) -> SignedLink:
        row = self.readable(actor, file_id)
        if purpose == "PREVIEW" and row.content_type not in PREVIEWABLE_CONTENT_TYPES:
            raise preview_unsupported(row.content_type)

        ttl = self.settings.s3_presign_download_ttl_s
        with _mapped_storage(row.id):
            signed = self.storage.presign_get(
                row.storage_key,
                ttl,
                response_headers={"response-content-disposition": _disposition(purpose, row.name)},
            )
        # 有效期按同一个 TTL 现算：签名里的 X-Amz-Expires 与这个时刻只差这几行代码的耗时。
        return SignedLink(file=row, url=signed.url, expires_at=utc_now() + timedelta(seconds=ttl))

    def readable(self, actor: CurrentUser, file_id: int) -> File:
        """读取范围判定的唯一入口，也供 #7/#16/#29 在自己接口里内联文件元数据时复用。"""
        row = self._row(file_id)
        # PENDING 行对谁都取用不了，包括上传者本人：此刻桶里可能还没有对象，签出去就是 404。
        if row.status is not FileStatus.READY:
            raise not_ready(row.id, row.status.value)
        if actor.is_admin or row.owner_user_id == actor.user_id:
            return row
        if row.visibility is FileVisibility.PUBLIC:
            return row
        if (
            row.visibility is FileVisibility.CLASS
            and row.class_id is not None
            and actor.can_see_class(row.class_id)
        ):
            return row
        raise forbidden({"file_id": row.id, "visibility": row.visibility.value})

    def class_has_files(self, class_id: int) -> bool:
        """供 teaching 检查班级是否仍有绑定文件，避免直接删班撞上外键。"""
        count = self.db.scalar(select(func.count(File.id)).where(File.class_id == class_id))
        return bool(count and count > 0)

    def metadata_map(self, file_ids: Sequence[int]) -> dict[int, File]:
        """批量取文件元数据，供实验材料等业务接口内联展示字段。"""
        if not file_ids:
            return {}
        rows = self.db.scalars(select(File).where(File.id.in_(list(file_ids)))).all()
        return {row.id: row for row in rows}

    def object_ref(self, file_id: int) -> FileObjectRef | None:
        """系统内部按 ID 取存储对象键与类型（给 #11 解析任务使用，不绕过上传完成状态）。"""
        row = self.db.get(File, file_id)
        if row is None or row.status is not FileStatus.READY:
            return None
        return FileObjectRef(
            file_id=row.id,
            storage_key=row.storage_key,
            content_type=row.content_type,
            name=row.name,
            size_bytes=row.size_bytes,
            status=row.status.value,
        )

    # ------------------------------------------------------------------ 判定

    def _row(self, file_id: int) -> File:
        row = self.db.get(File, file_id)
        if row is None:
            raise not_found(file_id)
        return row

    def _writable(self, actor: CurrentUser, file_id: int) -> File:
        """写只认本人。别人的 PENDING 行对我们而言不存在，也不说"存在但不可写"。"""
        row = self._row(file_id)
        if row.owner_user_id != actor.user_id:
            raise forbidden({"file_id": row.id})
        return row

    def _assert_content_type(self, category: FileCategory, content_type: str) -> None:
        allowed = CATEGORY_POLICY[category].content_types
        if content_type not in allowed:
            raise type_not_allowed(content_type, category.value, list(allowed))

    def _assert_declared_size(self, category: FileCategory, size_bytes: int) -> None:
        limit = self._limit_bytes(category)
        if size_bytes > limit:
            raise too_large(size_bytes, limit)

    def _assert_publishable(
        self, actor: CurrentUser, visibility: FileVisibility, class_id: int | None
    ) -> None:
        if visibility is FileVisibility.PRIVATE:
            return
        # 学生不能把自己的文件贴到班内或全站：能"发布"的是教师与管理员。
        ensure_role(actor, (ROLE_TEACHER, ROLE_ADMIN))
        # ``class_id`` 非空由请求模型保证（CLASS 必填），这里只判范围；``or 0`` 只是给类型收窄。
        if visibility is FileVisibility.CLASS and not actor.can_see_class(class_id or 0):
            raise forbidden({"class_ids": [class_id]})

    def _limit_bytes(self, category: FileCategory) -> int:
        # 双重上限：类别白名单是产品规则，S3_MAX_UPLOAD_BYTES 是运维可以随时收紧的总闸。
        return min(CATEGORY_POLICY[category].max_bytes, self.settings.s3_max_upload_bytes)

    def _new_key(self, category: FileCategory, name: str) -> str:
        """对象键与原始文件名解耦：键里不含用户 ID、报告 ID 或班级 ID。

        签名地址必然暴露键，所以键本身不能是有意义的信息——用随机 UUID，展示名交给
        Content-Disposition。``uploads/`` 前缀只为了让运维在桶列表里一眼认出业务对象。
        """
        stamp = utc_now()
        return (
            f"uploads/{category.value.lower()}/{stamp:%Y-%m}/{uuid.uuid4().hex}{_extension(name)}"
        )

    def _finalize(
        self,
        row: File,
        *,
        size_bytes: int,
        sha256: str | None,
        actor: CurrentUser,
        mode: UploadMode,
    ) -> None:
        row.size_bytes = size_bytes
        row.sha256 = sha256
        row.status = FileStatus.READY
        row.uploaded_at = utc_now()
        record_operation(
            self.db,
            action="file.upload",
            target_type="file",
            actor_id=actor.user_id,
            actor_role=actor.role,
            target_id=row.id,
            detail={
                "mode": mode,
                "category": row.category.value,
                "visibility": row.visibility.value,
                "size_bytes": size_bytes,
                "content_type": row.content_type,
                "sha256": sha256,
            },
        )
        self.db.commit()


def storage_unavailable(file_id: int) -> AppError:
    """网关不可达：503 而不是 500，让前端把它和"我们自己的 bug"分开处理。"""
    return AppError(
        ErrorCode.SERVICE_UNAVAILABLE,
        "对象存储暂不可用，请稍后重试",
        status_code=int(HTTPStatus.SERVICE_UNAVAILABLE),
        details={"file_id": file_id},
    )


def _extension(name: str) -> str:
    """只取扩展名且必须像扩展名，其余一律丢弃：键里出现的字符要能安全拼进 URL。"""
    suffix = name.rpartition(".")[2].lower()
    return f".{suffix}" if _EXTENSION_PATTERN.match(suffix) else ""


def _disposition(purpose: UrlPurpose, filename: str) -> str:
    """RFC 5987 式的 Content-Disposition。

    同时给 ASCII 回退名与 UTF-8 形式，否则中文文件名在 Safari 上会退化成 ``blob`` 之类的名字。
    引号与控制字符先清掉：这个值会被签进查询串，一个引号就能改变它的语义。
    """
    cleaned = "".join(char for char in filename if char not in '"\\' and char.isprintable()).strip()
    fallback = cleaned.encode("ascii", "ignore").decode().strip() or "download"
    mode = "inline" if purpose == "PREVIEW" else "attachment"
    return f"{mode}; filename=\"{fallback}\"; filename*=UTF-8''{_rfc5987_encode(cleaned)}"


def _rfc5987_encode(value: str) -> str:
    """RFC 5987 的 attr-char：其余字节全部百分号编码，中文文件名才不会在某个浏览器里变成分号。"""
    return urllib.parse.quote(value.encode("utf-8"), safe="!#$%&+^_`|~-")


@contextmanager
def _mapped_storage(file_id: int) -> Iterator[None]:
    """存储层的故障在模块边界翻译成接口错误码。

    ``ObjectNotFound`` 不在这里处理：它是"直传没落地"这一业务事实，只有 ``complete`` 关心，
    在别处发生就说明调用方给了错键，让它继续往上抛成 500 更符合我们的排查习惯。
    """
    try:
        yield
    except StorageUnavailable as exc:
        raise storage_unavailable(file_id) from exc
