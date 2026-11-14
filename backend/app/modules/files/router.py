"""files 模块路由表（issue #8 的上传策略与签名地址）。

路由与模块级鉴权依赖在此定义；只允许引用本模块 service 与 app.core/app.db 公共设施。

五个接口都在 ``public=False`` 的默认保护之下（注册表统一注入会话依赖），不加角色守卫：
学生要传报告附件、教师要塞课件、导出任务要落文件，写入口对三类角色都必要，
"谁能读哪一份"由 service 的可见性判定负责——路由级的角色矩阵在这里只会把学生挡在门外。

代理上传是唯一收字节的路径，因此它是唯一需要边读边限长的接口：客户端谎报
``Content-Length`` 时，先把上限用在读取过程上，而不是读完之后再拒绝。
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import CurrentUserDep
from app.core.response import ApiResponse, ok
from app.modules.files.deps import get_file_service
from app.modules.files.errors import too_large
from app.modules.files.schemas import (
    CreateUploadRequest,
    FileOut,
    SignedUrlOut,
    UploadPlanOut,
)
from app.modules.files.service import FileService, SignedLink, UploadPlan, UrlPurpose

router = APIRouter()

FileServiceDep = Annotated[FileService, Depends(get_file_service)]


@router.post("/uploads", response_model=ApiResponse[UploadPlanOut], status_code=201)
def create_upload(
    payload: CreateUploadRequest,
    service: FileServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[UploadPlanOut]:
    """开好对象键并落一行 PENDING 元数据，返回怎么把字节送上来的说明。

    201 建的是元数据行，不是文件内容：``status`` 此刻是 PENDING，取用地址要等
    ``complete`` 或代理 PUT 之后才给。
    """
    plan = service.init_upload(
        actor=actor,
        name=payload.name,
        content_type=payload.content_type,
        size_bytes=payload.size_bytes,
        category=payload.category,
        visibility=payload.visibility,
        class_id=payload.class_id,
    )
    return ok(_plan_out(plan))


@router.put("/uploads/{upload_id}", response_model=ApiResponse[FileOut])
async def upload_bytes(
    upload_id: int,
    request: Request,
    service: FileServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[FileOut]:
    """代理上传：请求体是裸二进制，一次调用即完成（不需要再 ``complete``）。

    只接受初始化时被判定为 PROXY 的那批大小；超过代理上限的直传请求在这里会被拒，
    因为把 200 MiB 读进 API 进程会让同一时刻的其他请求排队。
    """
    cap = service.settings.s3_proxy_max_bytes
    body = await _read_capped(request, cap)
    row = service.upload_proxied(actor=actor, file_id=upload_id, body=body)
    return ok(FileOut.from_row(row))


@router.post("/uploads/{upload_id}/complete", response_model=ApiResponse[FileOut])
def complete_upload(
    upload_id: int,
    service: FileServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[FileOut]:
    """直传收尾：核对桶里真的有了这个键，且大小与声明一致。

    代理上传完成后重复调用会得到 ``FILE_ALREADY_UPLOADED``——那不是失败，
    只是同一个对象不该被确认两次。
    """
    row = service.complete(actor=actor, file_id=upload_id)
    return ok(FileOut.from_row(row))


@router.get("/{file_id}/download-url", response_model=ApiResponse[SignedUrlOut])
def download_url(
    file_id: int,
    service: FileServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[SignedUrlOut]:
    """签名下载地址：``Content-Disposition`` 为 attachment，文件名按上传时的原名。"""
    link = service.signed_link(actor=actor, file_id=file_id, purpose="DOWNLOAD")
    return ok(_signed_out(link, "DOWNLOAD"))


@router.get("/{file_id}/preview-url", response_model=ApiResponse[SignedUrlOut])
def preview_url(
    file_id: int,
    service: FileServiceDep,
    actor: CurrentUserDep,
) -> ApiResponse[SignedUrlOut]:
    """签名预览地址：只对浏览器能内联渲染的类型开放，其余请用下载地址。"""
    link = service.signed_link(actor=actor, file_id=file_id, purpose="PREVIEW")
    return ok(_signed_out(link, "PREVIEW"))


async def _read_capped(request: Request, cap: int) -> bytes:
    buffer = bytearray()
    async for chunk in request.stream():
        buffer.extend(chunk)
        if len(buffer) > cap:
            raise too_large(len(buffer), cap)
    return bytes(buffer)


def _plan_out(plan: UploadPlan) -> UploadPlanOut:
    return UploadPlanOut(
        mode=plan.mode,
        method=plan.method,
        url=plan.url,
        headers=plan.headers,
        expires_at=plan.expires_at,
        file=FileOut.from_row(plan.file),
    )


def _signed_out(link: SignedLink, purpose: UrlPurpose) -> SignedUrlOut:
    row = link.file
    return SignedUrlOut(
        file_id=row.id,
        url=link.url,
        expires_at=link.expires_at,
        content_type=row.content_type,
        name=row.name,
        purpose=purpose,
    )
