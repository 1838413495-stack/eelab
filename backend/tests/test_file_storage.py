"""SigV4 签名与预签名口径（issue #8）。

这些用例不连网关。桶层面的往返由 ``deploy/scripts/s3_check.py`` 在实机上验过（见 deploy/README
对象存储一节），这里要挡的是之后有人改动 canonical request 的拼法：那种改动的症状是线上所有
请求 403，而 CI 里没有 S3 service 容器会替我们发现。

关键断言是两处 hand-written vector：期望签名按 AWS 文档的规范请求逐字写死在测试里，与实现
各算一遍再比对。实现若把某个换行、某次编码或某个排序改掉，参考值不会跟着改，两边立刻对不上。
"""

from __future__ import annotations

import hashlib
import hmac
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from typing import Any

import pytest

from app.core import storage as storage_module
from app.core.config import Settings
from app.core.storage import (
    MAX_PRESIGN_TTL_S,
    ObjectHead,
    ObjectNotFound,
    S3Storage,
    StorageUnavailable,
)

SECRET = "drill-secret"
ACCESS_KEY = "eelab"
REGION = "us-east-1"
BUCKET = "eelab-uploads"
INTERNAL = "http://storage.internal:8333"
PUBLIC = "https://files.eelab.test"
KEY = "uploads/report/2026-11/abc.pdf"
FIXED_DATE = "20261114T010203Z"
FIXED_DATESTAMP = "20261114"
SCOPE = f"{FIXED_DATESTAMP}/{REGION}/s3/aws4_request"
PATH = f"/{BUCKET}/{urllib.parse.quote(KEY, safe='/')}"


class _FrozenDatetime(datetime):
    """只冻结 ``datetime.now``：签名口径里唯一的时间输入就是它。"""

    @classmethod
    def now(cls, tz: Any = None) -> datetime:
        return datetime(2026, 11, 14, 1, 2, 3, tzinfo=tz or UTC)


@pytest.fixture(autouse=True)
def frozen_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(storage_module, "datetime", _FrozenDatetime)


def _storage(**overrides: object) -> S3Storage:
    kwargs: dict[str, object] = {
        "endpoint": INTERNAL,
        "public_endpoint": PUBLIC,
        "bucket": BUCKET,
        "region": REGION,
        "access_key_id": ACCESS_KEY,
        "secret_access_key": SECRET,
    }
    kwargs.update(overrides)
    return S3Storage(**kwargs)  # type: ignore[arg-type]


def _reference_signature(canonical_request: str) -> str:
    """按 AWS 文档的四步派生 + string-to-sign 独立算一遍，不借用实现里的任何函数。"""
    string_to_sign = "\n".join(
        [
            "AWS4-HMAC-SHA256",
            FIXED_DATE,
            SCOPE,
            hashlib.sha256(canonical_request.encode()).hexdigest(),
        ]
    )
    key = ("AWS4" + SECRET).encode()
    for part in (FIXED_DATESTAMP, REGION, "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()


def _query_pairs(url: str) -> dict[str, str]:
    return dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query, keep_blank_values=True))


def _query_names(url: str) -> list[str]:
    raw = urllib.parse.urlsplit(url).query.split("&X-Amz-Signature=")[0]
    return [item.split("=", 1)[0] for item in raw.split("&")]


# ------------------------------------------------------------------ 规范请求向量


def test_header_signed_put_matches_a_hand_written_sigv4_vector() -> None:
    body = b"eelab storage drill payload"
    payload_hash = hashlib.sha256(body).hexdigest()
    canonical_request = "\n".join(
        [
            "PUT",
            PATH,
            "",
            (
                "content-type:application/pdf\n"
                "host:storage.internal:8333\n"
                f"x-amz-content-sha256:{payload_hash}\n"
                f"x-amz-date:{FIXED_DATE}\n"
            ),
            "content-type;host;x-amz-content-sha256;x-amz-date",
            payload_hash,
        ]
    )
    expected = _reference_signature(canonical_request)

    url, headers = _storage()._header_signed("PUT", PATH, content_type="application/pdf", body=body)

    assert url == INTERNAL + PATH
    assert headers["Authorization"] == (
        f"AWS4-HMAC-SHA256 Credential={ACCESS_KEY}/{SCOPE}, "
        "SignedHeaders=content-type;host;x-amz-content-sha256;x-amz-date, "
        f"Signature={expected}"
    )
    # 参与签名的头必须原样发出，所以它们同时出现在 headers 里；漏一个就是 SignatureDoesNotMatch。
    assert headers["Content-Type"] == "application/pdf"
    assert headers["Content-Length"] == str(len(body))
    assert headers["X-Amz-Date"] == FIXED_DATE


def test_presigned_get_matches_a_hand_written_sigv4_vector() -> None:
    canonical_query = "&".join(
        [
            "X-Amz-Algorithm=AWS4-HMAC-SHA256",
            f"X-Amz-Credential={ACCESS_KEY}%2F{FIXED_DATESTAMP}%2F{REGION}%2Fs3%2Faws4_request",
            f"X-Amz-Date={FIXED_DATE}",
            "X-Amz-Expires=300",
            "X-Amz-SignedHeaders=host",
        ]
    )
    canonical_request = "\n".join(
        [
            "GET",
            PATH,
            canonical_query,
            "host:files.eelab.test\n",
            "host",
            "UNSIGNED-PAYLOAD",
        ]
    )
    expected = _reference_signature(canonical_request)

    signed = _storage().presign_get(KEY, 300)

    assert signed.method == "GET"
    assert signed.url == f"{PUBLIC}{PATH}?{canonical_query}&X-Amz-Signature={expected}"
    # host 由浏览器按 URL 自己带上，此外没有任何需要照发的头；返回头非空说明有人把 host 塞回去了。
    assert signed.headers == {}


# ------------------------------------------------------------------ 预签名结构


def test_presigned_url_is_path_style_on_the_browser_facing_host() -> None:
    parts = urllib.parse.urlsplit(_storage().presign_get(KEY, 60).url)

    assert (parts.scheme, parts.netloc) == ("https", "files.eelab.test")
    assert parts.path == PATH
    params = _query_pairs(parts.geturl())
    assert params["X-Amz-Algorithm"] == "AWS4-HMAC-SHA256"
    assert params["X-Amz-Credential"] == f"{ACCESS_KEY}/{SCOPE}"
    assert params["X-Amz-SignedHeaders"] == "host"
    assert len(params["X-Amz-Signature"]) == 64


def test_public_endpoint_falls_back_to_the_internal_one() -> None:
    """没配公网地址时只能退回内网地址——签名与 URL 必须同源，否则浏览器必然 403。"""
    signed = _storage(public_endpoint="").presign_get(KEY, 60)

    assert signed.url.startswith(f"{INTERNAL}{PATH}")
    assert _query_pairs(signed.url)["X-Amz-Credential"].endswith(SCOPE)


def test_presign_put_hands_back_the_content_type_that_has_to_be_sent() -> None:
    signed = _storage().presign_put(KEY, "application/pdf", 900)

    assert signed.method == "PUT"
    assert _query_pairs(signed.url)["X-Amz-SignedHeaders"] == "content-type;host"
    assert signed.headers == {"Content-Type": "application/pdf"}

    # 实测要求逐字一致：改了 Content-Type 就等于换了签名输入，地址与头不能各说各话。
    assert _storage().presign_put(KEY, "text/plain", 900).url != signed.url


def test_presign_ttl_is_clamped_to_the_sigv4_window() -> None:
    def expires(ttl: int) -> str:
        return _query_pairs(_storage().presign_get(KEY, ttl).url)["X-Amz-Expires"]

    # 配成 0 或负数的 TTL 不该让网关回一句看不懂的 403，写超 7 天同理。
    assert expires(0) == "1"
    assert expires(-5) == "1"
    assert expires(MAX_PRESIGN_TTL_S + 1) == str(MAX_PRESIGN_TTL_S)


def test_query_parameters_are_canonicalised_in_sorted_order() -> None:
    disposition = 'attachment; filename="a b.pdf"'
    signed = _storage().presign_get(
        KEY, 300, response_headers={"response-content-disposition": disposition}
    )

    names = _query_names(signed.url)
    assert names == sorted(names)
    assert "response-content-disposition" in names
    # 分号与空格必须编码：查询串里出现裸分号时，签名的路径段与浏览器实际发出的就不是一份串。
    assert "response-content-disposition=attachment%3B%20filename%3D%22a%20b.pdf%22" in signed.url
    assert _query_pairs(signed.url)["response-content-disposition"] == disposition


@pytest.mark.parametrize(
    "mutate",
    [
        lambda storage: storage.presign_get("uploads/other/key.pdf", 300),
        lambda storage: storage.presign_get(KEY, 301),
        lambda storage: storage.presign_get(
            KEY, 300, response_headers={"response-content-disposition": "inline"}
        ),
    ],
    ids=["key", "ttl", "response-header"],
)
def test_everything_in_the_query_is_signed(mutate) -> None:
    """改键、改有效期、改响应头都必须换签名：能被静默篡改的签名地址等于白送一个凭证。"""
    baseline = _query_pairs(_storage().presign_get(KEY, 300).url)["X-Amz-Signature"]
    changed = _query_pairs(mutate(_storage()).url)["X-Amz-Signature"]

    assert changed != baseline


# ------------------------------------------------------------------ 对象键与凭据


@pytest.mark.parametrize(
    "key",
    ["", "/leading/slash.pdf", "uploads/../../etc/passwd", "a/../b"],
    ids=["empty", "absolute", "escape", "dotdot"],
)
def test_suspicious_object_keys_are_refused_before_any_request(key: str) -> None:
    with pytest.raises(StorageUnavailable):
        _storage().presign_get(key, 60)


def test_object_key_with_non_ascii_is_quoted_once_and_the_same_way_everywhere() -> None:
    key = "uploads/material/2026-11/课件 1.pdf"
    path = urllib.parse.urlsplit(_storage().presign_get(key, 60).url).path

    assert "%" in path  # 键里不能有裸空格，否则签名的路径段与实际请求段不一致
    assert urllib.parse.unquote(path) == f"/{BUCKET}/{key}"


@pytest.mark.parametrize(
    "call",
    [
        lambda storage: storage.put(KEY, b"x", "text/plain"),
        lambda storage: storage.get(KEY),
        lambda storage: storage.head(KEY),
        lambda storage: storage.presign_put(KEY, "text/plain", 60),
        lambda storage: storage.presign_get(KEY, 60),
    ],
)
def test_missing_credentials_are_reported_as_unavailable(call) -> None:
    """凭据缺失是运维问题，不是"文件不存在"；宁可 503 也不给前端一个查不出原因的 404。"""
    for broken in (_storage(access_key_id=""), _storage(secret_access_key="")):
        with pytest.raises(StorageUnavailable):
            call(broken)


# ------------------------------------------------------------------ 网关状态翻译


class _Response:
    def __init__(self, status: int, headers: dict[str, str], body: bytes = b"") -> None:
        self.status = status
        self.headers = headers
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> bool:
        return False


def _patch_gateway(
    monkeypatch: pytest.MonkeyPatch, status: int, headers: dict[str, str], body: bytes = b""
) -> None:
    def fake_urlopen(request, *args, **kwargs):
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "gateway said no", headers, None)
        return _Response(status, headers, body)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)


def test_head_reads_the_size_the_gateway_actually_has(monkeypatch: pytest.MonkeyPatch) -> None:
    """大小与类型只认网关回显：声明值只用来提前挡住明显超限，不是记账依据。"""
    _patch_gateway(monkeypatch, 200, {"Content-Length": "4321", "Content-Type": "application/pdf"})

    assert _storage().head(KEY) == ObjectHead(size_bytes=4321, content_type="application/pdf")


def test_head_absence_is_the_one_error_a_caller_can_act_on(monkeypatch: pytest.MonkeyPatch) -> None:
    """404 是"直传没落地"这一业务事实，只有 complete 能据此让用户重传；其余状态一律不可用。"""
    _patch_gateway(monkeypatch, 404, {})
    with pytest.raises(ObjectNotFound):
        _storage().head(KEY)

    _patch_gateway(monkeypatch, 403, {})
    with pytest.raises(StorageUnavailable):
        _storage().head(KEY)


def test_unreachable_gateway_and_server_errors_both_map_to_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch_gateway(monkeypatch, 503, {})
    with pytest.raises(StorageUnavailable):
        _storage().head(KEY)

    def refuse(*args, **kwargs):
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    with pytest.raises(StorageUnavailable):
        _storage().put(KEY, b"payload", "text/plain")


def test_write_is_accepted_only_on_200(monkeypatch: pytest.MonkeyPatch) -> None:
    """代理上传把非 200 一律当成没写进去：与其猜哪种 2xx 算成功，不如让运维在 503 里看到状态码。"""
    _patch_gateway(monkeypatch, 200, {})
    _storage().put(KEY, b"payload", "text/plain")

    _patch_gateway(monkeypatch, 204, {})
    with pytest.raises(StorageUnavailable):
        _storage().put(KEY, b"payload", "text/plain")


def test_get_returns_bytes_and_translates_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_gateway(monkeypatch, 200, {}, body=b"%PDF-1.4\n...")
    assert _storage().get(KEY) == b"%PDF-1.4\n..."

    _patch_gateway(monkeypatch, 404, {})
    with pytest.raises(ObjectNotFound):
        _storage().get(KEY)

    _patch_gateway(monkeypatch, 503, {})
    with pytest.raises(StorageUnavailable):
        _storage().get(KEY)


# ------------------------------------------------------------------ 配置接缝


def test_from_settings_maps_both_endpoints_and_the_secret() -> None:
    settings = Settings(
        _env_file=None,
        s3_endpoint="http://storage:8333/",
        s3_public_endpoint="https://files.eelab.test",
        s3_bucket="eelab-uploads",
        s3_region="us-east-1",
        s3_access_key_id="eelab",
        s3_secret_access_key="a-secret",
        s3_request_timeout_s=7,
    )
    storage = S3Storage.from_settings(settings)

    # 尾斜杠必须削掉：拼出来的键路径多一个斜杠，签名与请求就分岔了。
    assert storage.endpoint == "http://storage:8333"
    assert storage.public_endpoint == "https://files.eelab.test"
    assert storage.secret_access_key == "a-secret"  # SecretStr 只在这里拆开
    assert storage.request_timeout_s == 7

    blank = S3Storage.from_settings(
        Settings(_env_file=None, s3_public_endpoint="", s3_secret_access_key=None)
    )
    assert blank.public_endpoint == blank.endpoint
    assert blank.secret_access_key == ""
