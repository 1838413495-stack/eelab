"""文件服务接口用例（issue #8：上传策略、完成核对、签名地址与跨角色隔离）。

存储客户端整体换成假实现：断言的是"签出去的地址、发出去的字节、落库的状态"，
不是 SeaweedFS 是否活着。网关层面的口径由 ``deploy/scripts/s3_check.py`` 在实机上验。

验收要点里的两条分别落在这里：
- 大文件与并发上传稳定 → 大小由服务端判定（声明值只用来提前拒绝，落库以 HEAD 为准），
  且两次确认/两个模式互不打架（``FILE_ALREADY_UPLOADED``）。
- 跨角色访问隔离 → 写只认本人、读按 ``(visibility, class_id)`` 的矩阵，见最后一节。
"""

from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.storage import ObjectHead, ObjectNotFound, PresignedRequest, StorageUnavailable
from app.db.audit import OperationLog
from app.db.session import get_db
from app.main import create_app
from app.modules.files import service as files_service
from app.modules.files.deps import get_storage
from app.modules.files.models import File, FileStatus
from app.modules.files.service import CATEGORY_POLICY, FileCategory

UPLOADS = "/api/v1/files/uploads"
ERROR_KEYS = {"code", "message", "data", "details", "request_id"}
PDF = "application/pdf"


class FakeStorage:
    """三条接缝（put / head / presign_*）的假实现，行为记在实例上供断言。"""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.declared_content_types: dict[str, str] = {}
        self.head_overrides: dict[str, int] = {}
        self.gateway_down = False
        self.presign_calls: list[tuple[str, str, dict[str, str]]] = []

    def put(self, key: str, body: bytes, content_type: str) -> None:
        if self.gateway_down:
            raise StorageUnavailable("fake gateway down")
        self.objects[key] = body
        self.declared_content_types[key] = content_type

    def get(self, key: str) -> bytes:
        if self.gateway_down:
            raise StorageUnavailable("fake gateway down")
        if key in self.objects:
            return self.objects[key]
        raise ObjectNotFound(key)

    def head(self, key: str) -> ObjectHead:
        if self.gateway_down:
            raise StorageUnavailable("fake gateway down")
        if key in self.head_overrides:
            return ObjectHead(size_bytes=self.head_overrides[key], content_type=PDF)
        if key in self.objects:
            return ObjectHead(size_bytes=len(self.objects[key]), content_type=PDF)
        raise ObjectNotFound(key)

    def presign_put(self, key: str, content_type: str, ttl_s: int) -> PresignedRequest:
        self.presign_calls.append(("PUT", key, {"content-type": content_type, "ttl": str(ttl_s)}))
        return PresignedRequest(
            method="PUT",
            url=f"https://files.test/eelab-uploads/{urllib.parse.quote(key)}?sig=put",
            headers={"Content-Type": content_type},
        )

    def presign_get(
        self, key: str, ttl_s: int, *, response_headers: dict[str, str] | None = None
    ) -> PresignedRequest:
        headers = dict(response_headers or {})
        self.presign_calls.append(("GET", key, headers))
        query = urllib.parse.urlencode(headers)
        return PresignedRequest(
            method="GET",
            url=f"https://files.test/eelab-uploads/{urllib.parse.quote(key)}?sig=get&{query}",
            headers={},
        )


@pytest.fixture
def storage() -> FakeStorage:
    return FakeStorage()


@pytest.fixture
def files_client(db, storage) -> Iterator[TestClient]:
    """只替换存储；数据库沿用 ``db_client`` 的 SQLite 会话，鉴权走真实会话表。"""
    application = create_app()
    application.dependency_overrides[get_db] = lambda: db
    application.dependency_overrides[get_storage] = lambda: storage
    with TestClient(application) as test_client:
        yield test_client


def _init(client, headers, **overrides) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": "实验报告.pdf",
        "content_type": PDF,
        "size_bytes": 128,
        "category": FileCategory.REPORT.value,
    }
    body.update(overrides)
    response = client.post(UPLOADS, json=body, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _row(db, file_id: int) -> File:
    row = db.get(File, file_id)
    assert row is not None
    return row


def _error(response) -> dict[str, Any]:
    body = response.json()
    assert set(body) == ERROR_KEYS, body
    assert body["code"] != "OK"
    assert body["data"] is None
    return body


# ------------------------------------------------------------------ 初始化与策略


def test_upload_starts_as_pending_metadata_and_returns_a_proxy_plan(
    files_client, db, make_user, bearer, storage
) -> None:
    student = make_user("STUDENT", name="李红")
    headers = bearer(student)

    plan = _init(files_client, headers)

    assert plan["mode"] == "PROXY"
    assert plan["method"] == "PUT"
    assert plan["file"]["status"] == "PENDING"
    assert plan["file"]["sha256"] is None
    # 代理上传打的是自己的接口，不经过对象存储，因此没有"地址过期"这回事。
    assert plan["url"] == f"/api/v1/files/uploads/{plan['file']['file_id']}"
    assert plan["expires_at"] is None
    assert plan["headers"] == {}

    row = _row(db, plan["file"]["file_id"])
    assert row.owner_user_id == student.id
    assert storage.objects == {}  # 只是开了一个键，字节一个都没收


def test_object_key_never_carries_ids_or_the_original_name(
    files_client, db, make_user, bearer
) -> None:
    """签名地址必然暴露对象键，所以键本身不能是有意义的信息。"""
    student = make_user("STUDENT", name="李红")
    plan = _init(files_client, bearer(student), name="3班-实验一-李红.pdf")

    key = _row(db, plan["file"]["file_id"]).storage_key
    # 结构与身份无关：随机 UUID 之外只有前缀、类别与年月，任何 ID 都塞不进去。
    assert re.fullmatch(r"uploads/report/\d{4}-\d{2}/[0-9a-f]{32}\.pdf", key)
    assert str(student.id) not in key.split("/")
    assert "李红" not in key
    assert "实验" not in key


def test_same_file_name_from_different_owners_does_not_collide(
    files_client, db, make_user, bearer, storage
) -> None:
    """ "实验报告.pdf" 是全班都会用的文件名：键靠随机 UUID 区分，否则并发上传会互相覆盖，
    ``uq_files_storage_key`` 也会把第二个人直接挡在 500 上。"""
    first, second = make_user("STUDENT", name="甲"), make_user("STUDENT", name="乙")
    body = b"identical name"
    plan_a = _init(files_client, bearer(first), name="实验报告.pdf", size_bytes=len(body))
    plan_b = _init(files_client, bearer(second), name="实验报告.pdf", size_bytes=len(body))
    files_client.put(plan_a["url"], content=b"a" * len(body), headers=bearer(first))
    files_client.put(plan_b["url"], content=b"b" * len(body), headers=bearer(second))

    key_a, key_b = (
        _row(db, plan_a["file"]["file_id"]).storage_key,
        _row(db, plan_b["file"]["file_id"]).storage_key,
    )
    assert key_a != key_b
    assert storage.objects[key_a] == b"a" * len(body)
    assert storage.objects[key_b] == b"b" * len(body)


@pytest.mark.parametrize(
    ("category", "content_type"),
    [
        ("REPORT", "image/png"),
        ("IMAGE", "application/pdf"),
        ("MATERIAL", "text/html"),
        ("EXPORT", "application/x-msdownload"),
    ],
)
def test_content_type_must_be_on_the_category_whitelist(
    files_client, make_user, bearer, category: str, content_type: str
) -> None:
    """白名单是产品规则：能放开大小可以理解，能放开"课件可以是 .html"一定是事故。"""
    headers = bearer(make_user("TEACHER", name="王强"))

    response = files_client.post(
        UPLOADS,
        json={
            "name": "a.bin",
            "content_type": content_type,
            "size_bytes": 10,
            "category": category,
        },
        headers=headers,
    )

    body = _error(response)
    assert response.status_code == 415
    assert body["code"] == "FILE_TYPE_NOT_ALLOWED"
    assert set(body["details"]["allowed_content_types"]) == set(
        CATEGORY_POLICY[files_service.FileCategory(category)].content_types
    )


def test_declared_size_over_the_category_cap_is_refused_before_any_row_is_written(
    files_client, db, make_user, bearer
) -> None:
    headers = bearer(make_user("STUDENT"))
    image_cap = CATEGORY_POLICY[files_service.FileCategory.IMAGE].max_bytes

    response = files_client.post(
        UPLOADS,
        json={
            "name": "big.png",
            "content_type": "image/png",
            "size_bytes": image_cap + 1,
            "category": "IMAGE",
        },
        headers=headers,
    )

    body = _error(response)
    assert response.status_code == 413
    assert body["code"] == "FILE_TOO_LARGE"
    assert body["details"] == {"size_bytes": image_cap + 1, "limit_bytes": image_cap}
    assert db.scalar(select(File).where(File.name == "big.png")) is None


def test_operational_global_cap_is_the_smaller_of_two_limits(
    files_client, make_user, bearer, monkeypatch
) -> None:
    """S3_MAX_UPLOAD_BYTES 是运维总闸：类别白名单允许 200 MiB，也压不过它。"""
    monkeypatch.setattr(
        files_service,
        "get_settings",
        lambda: files_service.Settings(_env_file=None, s3_max_upload_bytes=1024),
    )
    headers = bearer(make_user("TEACHER", name="王强"))

    response = files_client.post(
        UPLOADS,
        json={"name": "deck.pdf", "content_type": PDF, "size_bytes": 4096, "category": "MATERIAL"},
        headers=headers,
    )

    assert response.status_code == 413
    assert _error(response)["details"]["limit_bytes"] == 1024


def test_large_files_are_pushed_to_direct_upload_with_the_headers_to_send(
    files_client, db, make_user, bearer, storage
) -> None:
    """超过代理上限就不许字节再穿一次 API 进程：几百兆课件会把别的请求排在后面。"""
    headers = bearer(make_user("TEACHER", name="王强"))
    size = files_service.get_settings().s3_proxy_max_bytes + 1

    plan = _init(
        files_client,
        headers,
        name="课件.zip",
        content_type="application/zip",
        category="MATERIAL",
        size_bytes=size,
    )

    assert plan["mode"] == "DIRECT"
    assert plan["method"] == "PUT"
    assert plan["url"].startswith("https://files.test/eelab-uploads/")
    # 实测口径：预签名 PUT 参与签名的 Content-Type 必须逐字发出，所以"要发什么头"由服务端给出。
    assert plan["headers"] == {"Content-Type": "application/zip"}
    assert plan["expires_at"] is not None


def test_zero_proxy_cap_sends_everything_direct(
    files_client, make_user, bearer, monkeypatch
) -> None:
    monkeypatch.setattr(
        files_service,
        "get_settings",
        lambda: files_service.Settings(_env_file=None, s3_proxy_max_bytes=0),
    )

    plan = _init(files_client, bearer(make_user("STUDENT")), size_bytes=10)

    assert plan["mode"] == "DIRECT"


# ------------------------------------------------------------------ 代理上传


def test_proxied_upload_stores_bytes_and_computes_the_digest(
    files_client, db, make_user, bearer, storage
) -> None:
    student = make_user("STUDENT", name="李红")
    headers = bearer(student)
    body = b"report bytes for the drill"
    plan = _init(files_client, headers, size_bytes=len(body))

    response = files_client.put(plan["url"], content=body, headers=headers)

    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["status"] == "READY"
    assert data["size_bytes"] == len(body)
    assert data["sha256"] == hashlib.sha256(body).hexdigest()
    assert data["uploaded_at"] is not None

    row = _row(db, data["file_id"])
    assert storage.objects[row.storage_key] == body
    assert storage.declared_content_types[row.storage_key] == PDF

    (log,) = db.query(OperationLog).filter_by(action="file.upload", target_id=row.id).all()
    assert log.detail["mode"] == "PROXY"
    assert log.detail["sha256"] == data["sha256"]
    assert log.actor_role == "STUDENT"


def test_proxied_body_must_match_the_declared_size(files_client, make_user, bearer) -> None:
    """先声明后上传是为了让超限请求不占存储；字节数对不上就是另一回事，409 说清楚。"""
    headers = bearer(make_user("STUDENT"))
    plan = _init(files_client, headers, size_bytes=64)

    response = files_client.put(plan["url"], content=b"short", headers=headers)

    body = _error(response)
    assert response.status_code == 409
    assert body["code"] == "FILE_SIZE_MISMATCH"
    assert body["details"] == {
        "file_id": plan["file"]["file_id"],
        "declared_bytes": 64,
        "actual_bytes": 5,
    }


def test_streaming_cap_applies_while_reading_not_after(
    files_client, make_user, bearer, monkeypatch, storage
) -> None:
    """客户端谎报 Content-Length 时，上限必须用在读取过程中，而不是读完再拒。"""
    monkeypatch.setattr(
        files_service,
        "get_settings",
        lambda: files_service.Settings(_env_file=None, s3_proxy_max_bytes=8),
    )
    headers = bearer(make_user("STUDENT"))

    # 声明 8 字节以内才会被判定为 PROXY，这里故意发更多字节。
    plan = _init(files_client, headers, size_bytes=8)
    response = files_client.put(plan["url"], content=b"x" * 4096, headers=headers)

    assert _error(response)["code"] == "FILE_TOO_LARGE"
    assert storage.objects == {}


def test_second_upload_on_the_same_row_is_rejected(files_client, make_user, bearer) -> None:
    headers = bearer(make_user("STUDENT"))
    body = b"once is enough"
    plan = _init(files_client, headers, size_bytes=len(body))
    files_client.put(plan["url"], content=body, headers=headers)

    again = files_client.put(plan["url"], content=body, headers=headers)

    assert _error(again)["code"] == "FILE_ALREADY_UPLOADED"


def test_gateway_failure_is_a_service_error_not_a_server_crash(
    files_client, make_user, bearer, storage
) -> None:
    """网关连不通是运维事件：503 + COMMON_SERVICE_UNAVAILABLE，前端把它和"我们的 bug"分开处理。"""
    headers = bearer(make_user("STUDENT"))
    body = b"payload"
    plan = _init(files_client, headers, size_bytes=len(body))
    storage.gateway_down = True

    response = files_client.put(plan["url"], content=body, headers=headers)

    assert response.status_code == 503
    assert _error(response)["code"] == "COMMON_SERVICE_UNAVAILABLE"


# ------------------------------------------------------------------ 直传收尾


def test_complete_takes_the_size_from_the_gateway(
    files_client, db, make_user, bearer, storage
) -> None:
    """直传的字节没进过后端，唯一的事实来源是 HEAD：桶里说多少就是多少。"""
    headers = bearer(make_user("STUDENT"))
    plan = _init(files_client, headers, size_bytes=1024)
    key = _row(db, plan["file"]["file_id"]).storage_key
    storage.head_overrides[key] = 1024

    response = files_client.post(f"{UPLOADS}/{plan['file']['file_id']}/complete", headers=headers)

    data = response.json()["data"]
    assert response.status_code == 200, response.text
    assert data["status"] == "READY"
    assert data["size_bytes"] == 1024
    # 直传的字节不经过后端，算不出摘要；留空比写一个来源不明的校验和诚实。
    assert data["sha256"] is None
    assert _row(db, data["file_id"]).content_type == PDF  # 白名单已过，不采网关回显

    (log,) = db.query(OperationLog).filter_by(action="file.upload", target_id=data["file_id"]).all()
    assert log.detail["mode"] == "DIRECT"


def test_complete_refuses_an_object_that_is_not_what_was_declared(
    files_client, db, make_user, bearer, storage
) -> None:
    """声明值与桶里的实际字节不符，说明这一行对应的不是那份内容——不能改成实际大小就收下来。"""
    headers = bearer(make_user("STUDENT"))
    plan = _init(files_client, headers, size_bytes=1024)
    storage.head_overrides[_row(db, plan["file"]["file_id"]).storage_key] = 900

    response = files_client.post(f"{UPLOADS}/{plan['file']['file_id']}/complete", headers=headers)

    body = _error(response)
    assert response.status_code == 409
    assert body["code"] == "FILE_SIZE_MISMATCH"
    assert body["details"] == {
        "file_id": plan["file"]["file_id"],
        "declared_bytes": 1024,
        "actual_bytes": 900,
    }
    assert _row(db, plan["file"]["file_id"]).status is FileStatus.PENDING


def test_complete_without_an_object_in_the_bucket_is_actionable(
    files_client, db, make_user, bearer
) -> None:
    """409 FILE_OBJECT_MISSING 告诉前端"签名地址过期或根本没 PUT 出去"，重传即可；
    404 只会让人以为接口没实现。"""
    headers = bearer(make_user("STUDENT"))
    plan = _init(files_client, headers, size_bytes=1024)

    response = files_client.post(f"{UPLOADS}/{plan['file']['file_id']}/complete", headers=headers)

    body = _error(response)
    assert response.status_code == 409
    assert body["code"] == "FILE_OBJECT_MISSING"
    assert _row(db, plan["file"]["file_id"]).status is FileStatus.PENDING


def test_complete_refuses_an_object_larger_than_the_cap(
    files_client, db, make_user, bearer, storage
) -> None:
    """直传时先声明后收字节，超限只能在 HEAD 之后拦——所以这一条必须存在。"""
    headers = bearer(make_user("STUDENT"))
    plan = _init(files_client, headers, size_bytes=1024)
    key = _row(db, plan["file"]["file_id"]).storage_key
    cap = CATEGORY_POLICY[files_service.FileCategory.REPORT].max_bytes
    storage.head_overrides[key] = cap + 1

    response = files_client.post(f"{UPLOADS}/{plan['file']['file_id']}/complete", headers=headers)

    assert _error(response)["code"] == "FILE_TOO_LARGE"
    assert _row(db, plan["file"]["file_id"]).status is FileStatus.PENDING


# ------------------------------------------------------------------ 签名地址


def test_download_url_carries_the_original_name_as_rfc5987(
    files_client, make_user, bearer, storage
) -> None:
    """对象键里没有原名，展示名靠 Content-Disposition；中文名要同时给 ASCII 回退与 UTF-8 形式。"""
    headers = bearer(make_user("STUDENT"))
    body = b"pdf bytes"
    plan = _init(files_client, headers, name="实验报告.pdf", size_bytes=len(body))
    file_id = plan["file"]["file_id"]
    upload = files_client.put(plan["url"], content=body, headers=headers)

    data = files_client.get(f"/api/v1/files/{file_id}/download-url", headers=headers).json()["data"]

    assert data["purpose"] == "DOWNLOAD"
    assert data["url"].startswith("https://files.test/eelab-uploads/")
    assert data["expires_at"] is not None
    assert data["name"] == "实验报告.pdf"
    disposition = storage.presign_calls[-1][2]["response-content-disposition"]
    assert disposition.startswith("attachment;")
    assert (
        "filename*=UTF-8''%E5%AE%9E%E9%AA%8C%E6%8A%A5%E5%91%8A.pdf" in disposition
    )  # 实验报告.pdf
    # 元数据与签名地址分开：会过期的能力凭证不该出现在可缓存的元数据响应里。
    assert "url" not in upload.json()["data"]


def test_preview_is_inline_and_only_for_renderable_types(
    files_client, make_user, bearer, storage
) -> None:
    headers = bearer(make_user("STUDENT"))
    body = b"pdf bytes"
    plan = _init(files_client, headers, size_bytes=len(body))
    files_client.put(plan["url"], content=body, headers=headers)

    link = files_client.get(f"/api/v1/files/{plan['file']['file_id']}/preview-url", headers=headers)
    assert link.json()["data"]["purpose"] == "PREVIEW"
    assert storage.presign_calls[-1][2]["response-content-disposition"].startswith("inline;")

    docx = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    report = _init(files_client, headers, name="报告.docx", content_type=docx, size_bytes=len(body))
    files_client.put(report["url"], content=body, headers=headers)
    refused = files_client.get(
        f"/api/v1/files/{report['file']['file_id']}/preview-url", headers=headers
    )

    # SVG 看着像图片，但内联渲染时它是可以带脚本的文档，因此白名单里没有它；docx 同理需要下载。
    assert refused.status_code == 415
    assert _error(refused)["code"] == "FILE_PREVIEW_UNSUPPORTED"


def test_pending_files_have_no_usable_url(files_client, make_user, bearer) -> None:
    """PENDING 行对谁都取用不了，包括上传者本人：此刻桶里可能还没有对象，签出去就是 404。"""
    headers = bearer(make_user("STUDENT"))
    plan = _init(files_client, headers)

    response = files_client.get(
        f"/api/v1/files/{plan['file']['file_id']}/download-url", headers=headers
    )

    body = _error(response)
    assert response.status_code == 409
    assert body["code"] == "FILE_NOT_READY"
    assert body["details"]["status"] == "PENDING"


def test_unknown_file_id_is_a_plain_404(files_client, make_user, bearer) -> None:
    headers = bearer(make_user("STUDENT"))

    response = files_client.get("/api/v1/files/999999/download-url", headers=headers)

    assert _error(response)["code"] == "FILE_NOT_FOUND"
    assert response.status_code == 404


# ------------------------------------------------------------------ 可见性与跨角色隔离


def test_private_file_is_readable_by_owner_and_admin_only(
    files_client, db, make_user, make_class, bearer, storage
) -> None:
    owner, classmate, admin = (
        make_user("STUDENT", name="上传者"),
        make_user("STUDENT", name="同班同学"),
        make_user("ADMIN", name="教务管理员"),
    )
    make_class(students=[owner, classmate])
    body = b"private report"
    file_id = _ready_id(files_client, bearer(owner), body)

    assert (
        files_client.get(f"/api/v1/files/{file_id}/download-url", headers=bearer(owner)).status_code
        == 200
    )
    # 同班也看不见同班：PRIVATE 的口径是"我的作业"，班级关系不改变它。
    blocked = files_client.get(f"/api/v1/files/{file_id}/download-url", headers=bearer(classmate))
    assert blocked.status_code == 403
    assert _error(blocked)["code"] == "AUTH_FORBIDDEN"
    assert (
        files_client.get(f"/api/v1/files/{file_id}/download-url", headers=bearer(admin)).status_code
        == 200
    )
    # 班级归属为空：同班关系不改变 PRIVATE 的判定，写上去反而会让人以为它是班内资料。
    assert _row(db, file_id).class_id is None


def test_class_visibility_follows_the_enrolment_lists(
    files_client, make_user, make_class, bearer
) -> None:
    inside = make_user("STUDENT", name="在册学生")
    outside = make_user("STUDENT", name="旁听生")
    teacher = make_user("TEACHER", name="任课教师")
    other_teacher = make_user("TEACHER", name="别的班的老师")
    teaching_class = make_class(students=[inside], teachers=[teacher])
    headers = bearer(teacher)

    body = b"courseware"
    plan = _init(
        files_client,
        headers,
        name="讲义.pdf",
        category="MATERIAL",
        visibility="CLASS",
        class_id=teaching_class.id,
        size_bytes=len(body),
    )
    file_id = plan["file"]["file_id"]
    files_client.put(plan["url"], content=body, headers=headers)

    assert (
        files_client.get(
            f"/api/v1/files/{file_id}/download-url", headers=bearer(inside)
        ).status_code
        == 200
    )
    assert (
        files_client.get(
            f"/api/v1/files/{file_id}/download-url", headers=bearer(teacher)
        ).status_code
        == 200
    )
    for outsider in (outside, other_teacher):
        refused = files_client.get(
            f"/api/v1/files/{file_id}/download-url", headers=bearer(outsider)
        )
        assert refused.status_code == 403
        assert _error(refused)["details"]["visibility"] == "CLASS"


def test_public_file_is_readable_by_any_logged_in_account(
    files_client, make_user, make_class, bearer
) -> None:
    teacher = make_user("TEACHER", name="任课教师")
    stranger = make_user("STUDENT", name="不相干的学生")
    headers = bearer(teacher)
    body = b"handout"

    plan = _init(
        files_client,
        headers,
        name="说明.pdf",
        category="MATERIAL",
        visibility="PUBLIC",
        size_bytes=len(body),
    )
    files_client.put(plan["url"], content=body, headers=headers)

    assert (
        files_client.get(
            f"/api/v1/files/{plan['file']['file_id']}/download-url", headers=bearer(stranger)
        ).status_code
        == 200
    )


def test_students_cannot_publish_beyond_their_own_files(
    files_client, make_user, make_class, bearer
) -> None:
    student = make_user("STUDENT", name="李红")
    teaching_class = make_class(students=[student])
    headers = bearer(student)

    class_post = files_client.post(
        UPLOADS,
        json={
            "name": "a.pdf",
            "content_type": PDF,
            "size_bytes": 10,
            "category": "REPORT",
            "visibility": "CLASS",
            "class_id": teaching_class.id,
        },
        headers=headers,
    )
    public_post = files_client.post(
        UPLOADS,
        json={
            "name": "a.pdf",
            "content_type": PDF,
            "size_bytes": 10,
            "category": "REPORT",
            "visibility": "PUBLIC",
        },
        headers=headers,
    )

    assert class_post.status_code == 403
    assert _error(class_post)["code"] == "AUTH_FORBIDDEN"
    assert public_post.status_code == 403


def test_teacher_cannot_address_a_class_they_do_not_teach(
    files_client, make_user, make_class, bearer
) -> None:
    teacher = make_user("TEACHER", name="任课教师")
    teaching_class = make_class(students=[make_user("STUDENT", name="在册学生")])
    make_class(teachers=[teacher])  # 教师有另一个班，但没有 teaching_class

    response = files_client.post(
        UPLOADS,
        json={
            "name": "a.pdf",
            "content_type": PDF,
            "size_bytes": 10,
            "category": "MATERIAL",
            "visibility": "CLASS",
            "class_id": teaching_class.id,
        },
        headers=bearer(teacher),
    )

    assert _error(response)["code"] == "AUTH_FORBIDDEN"


@pytest.mark.parametrize(
    ("visibility", "class_id", "expected"),
    [
        ("CLASS", None, "class_id"),
        ("PUBLIC", 1, "class_id"),
    ],
)
def test_visibility_and_class_id_shape_is_checked_at_the_edge(
    files_client, make_user, bearer, visibility: str, class_id: int | None, expected: str
) -> None:
    """成对字段的组合不合法是请求形状问题，交给 422 而不是让 service 猜。"""
    response = files_client.post(
        UPLOADS,
        json={
            "name": "a.pdf",
            "content_type": PDF,
            "size_bytes": 10,
            "category": "MATERIAL",
            "visibility": visibility,
            "class_id": class_id,
        },
        headers=bearer(make_user("TEACHER", name="任课教师")),
    )

    assert response.status_code == 422
    assert expected in response.text


def test_writing_is_owner_only_even_for_admins(
    files_client, db, make_user, bearer, storage
) -> None:
    """管理员能读任何文件，但不能替别人确认上传：否则"谁的作业"在审计里就答不出来。"""
    student = make_user("STUDENT", name="李红")
    admin = make_user("ADMIN", name="教务管理员")
    body = b"student work"
    plan = _init(files_client, bearer(student), size_bytes=len(body))
    file_id = plan["file"]["file_id"]

    proxied = files_client.put(plan["url"], content=body, headers=bearer(admin))
    completed = files_client.post(f"{UPLOADS}/{file_id}/complete", headers=bearer(admin))

    assert _error(proxied)["code"] == "AUTH_FORBIDDEN"
    assert _error(completed)["code"] == "AUTH_FORBIDDEN"
    assert _row(db, file_id).status is FileStatus.PENDING
    assert storage.objects == {}


def test_another_students_pending_row_is_not_reachable(
    files_client, make_user, bearer, storage
) -> None:
    """越出本人范围的其他人拿到 403 而不是 404：内部系统里"这个 ID 存在但你看不到"是有用信息，
    而学生之间因此只能靠猜 ID。"""
    first, second = make_user("STUDENT", name="甲"), make_user("STUDENT", name="乙")
    plan = _init(files_client, bearer(first))

    response = files_client.put(plan["url"], content=b"x", headers=bearer(second))

    assert _error(response)["code"] == "AUTH_FORBIDDEN"
    assert storage.objects == {}


def _ready_id(client, headers, body: bytes) -> int:
    plan = _init(client, headers, size_bytes=len(body))
    upload = client.put(plan["url"], content=body, headers=headers)
    assert upload.status_code == 200, upload.text
    return plan["file"]["file_id"]
