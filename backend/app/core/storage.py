"""对象存储客户端：SigV4 签名与预签名 URL（issue #8）。

只用标准库，和 ``deploy/scripts/s3_check.py`` 同一套签名口径：这条链路要在 CI、备份演练和裸机上
都跑得通，多一个依赖就多一处"环境不同所以传不上"。

分层规则要求 ``core`` 不引用 ``modules``，因此这里只抛自己的异常类型，``FILE_*`` 错误码由
``modules/files`` 翻译；``StorageClient`` 协议同时是测试注入的接缝。

签名口径来自实机契约（``deploy/README.md`` 对象存储一节）：

- path-style：``/{bucket}/{key}``，host 参与签名，所以内部地址与浏览器地址必须分开配置。
- 预签名 PUT：**参与签名的 Content-Type 必须与请求头逐字一致**，只签不发或只发不签都是
  ``SignatureDoesNotMatch``。因此 ``presign_put`` 把要发的头一起返回，前端照发即可。
- 预签名 URL 本身就是能力凭证，只进浏览器，绝不进日志。
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Final, Protocol, Self

from app.core.config import Settings

logger = logging.getLogger("eelab.storage")

ALGORITHM: Final = "AWS4-HMAC-SHA256"
SERVICE: Final = "s3"
AMZ_DATE_FORMAT: Final = "%Y%m%dT%H%M%SZ"
UNSIGNED_PAYLOAD: Final = "UNSIGNED-PAYLOAD"
EMPTY_PAYLOAD_HASH: Final = hashlib.sha256(b"").hexdigest()
# SigV4 预签名的有效期上限是 7 天；配置写错时收敛到它，而不是让网关回一句看不懂的 403。
MAX_PRESIGN_TTL_S: Final = 7 * 24 * 3600
DEFAULT_CONTENT_TYPE: Final = "application/octet-stream"


class StorageError(RuntimeError):
    """对象存储侧失败的基类：模块层按子类翻译成接口错误码。"""


class StorageUnavailable(StorageError):
    """网关连不通、5xx 或凭据缺失。不是调用方的错，但也不能伪装成"文件不存在"。"""


class ObjectNotFound(StorageError):
    """对象确实不在桶里（网关 404）。与 403 分开：错签名与匿名请求都只会被拒，不报 404。"""


@dataclass(frozen=True, slots=True)
class ObjectHead:
    """``HEAD`` 读回的客观事实：大小与类型以网关看到的为准，不采信客户端声明。"""

    size_bytes: int
    content_type: str


@dataclass(frozen=True, slots=True)
class PresignedRequest:
    """一条签名好的请求。``headers`` 是"必须照发否则签名失效"的部分，不是可选装饰。"""

    method: str
    url: str
    headers: dict[str, str]


class StorageClient(Protocol):
    """文件服务与解析管道用到的存储能力——不多不少。"""

    def put(self, key: str, body: bytes, content_type: str) -> None: ...

    def get(self, key: str) -> bytes: ...

    def head(self, key: str) -> ObjectHead: ...

    def presign_put(self, key: str, content_type: str, ttl_s: int) -> PresignedRequest: ...

    def presign_get(
        self, key: str, ttl_s: int, *, response_headers: Mapping[str, str] | None = None
    ) -> PresignedRequest: ...


class S3Storage:
    """:class:`StorageClient` 的 SigV4 实现。"""

    def __init__(
        self,
        *,
        endpoint: str,
        bucket: str,
        region: str,
        access_key_id: str,
        secret_access_key: str,
        public_endpoint: str = "",
        request_timeout_s: int = 15,
    ) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.public_endpoint = (public_endpoint or endpoint).rstrip("/")
        self.bucket = bucket
        self.region = region
        self.access_key_id = access_key_id
        self.secret_access_key = secret_access_key
        self.request_timeout_s = request_timeout_s

    @classmethod
    def from_settings(cls, settings: Settings) -> Self:
        # 凭据缺失不在这里拦：应用启动不该因为一个子系统而失败，请求进来时再 503。
        secret = settings.s3_secret_access_key
        return cls(
            endpoint=settings.s3_endpoint,
            bucket=settings.s3_bucket,
            region=settings.s3_region,
            access_key_id=settings.s3_access_key_id,
            secret_access_key="" if secret is None else secret.get_secret_value(),
            public_endpoint=settings.s3_browser_endpoint,
            request_timeout_s=settings.s3_request_timeout_s,
        )

    # ------------------------------------------------------------------ 服务端请求

    def put(self, key: str, body: bytes, content_type: str) -> None:
        self._require_credentials()
        path = self._object_path(key)
        url, headers = self._header_signed("PUT", path, content_type=content_type, body=body)
        status, _, _ = self._transceive(url, headers, body, method="PUT", key=key)
        if status != 200:
            raise StorageUnavailable(f"写入对象失败（HTTP {status}）")

    def get(self, key: str) -> bytes:
        self._require_credentials()
        path = self._object_path(key)
        url, headers = self._header_signed("GET", path, content_type=DEFAULT_CONTENT_TYPE, body=b"")
        status, _, content = self._transceive(
            url, headers, b"", method="GET", key=key, read_body=True
        )
        if status == 404:
            raise ObjectNotFound(key)
        if status != 200:
            raise StorageUnavailable(f"读取对象失败（HTTP {status}）")
        return content

    def head(self, key: str) -> ObjectHead:
        self._require_credentials()
        path = self._object_path(key)
        url, headers = self._header_signed(
            "HEAD", path, content_type=DEFAULT_CONTENT_TYPE, body=b""
        )
        status, response_headers, _ = self._transceive(url, headers, b"", method="HEAD", key=key)
        if status == 404:
            raise ObjectNotFound(key)
        if status != 200:
            raise StorageUnavailable(f"读取对象元信息失败（HTTP {status}）")
        return ObjectHead(
            size_bytes=int(response_headers.get("content-length") or 0),
            content_type=response_headers.get("content-type", ""),
        )

    # ------------------------------------------------------------------ 预签名

    def presign_put(self, key: str, content_type: str, ttl_s: int) -> PresignedRequest:
        self._require_credentials()
        # 实测要求 Content-Type 逐字一致，所以签名用它的就是浏览器要发的：headers 原样交回调用方。
        signed = {"content-type": content_type, "host": _netloc(self.public_endpoint)}
        return self._presign("PUT", key, ttl_s, signed)

    def presign_get(
        self, key: str, ttl_s: int, *, response_headers: Mapping[str, str] | None = None
    ) -> PresignedRequest:
        self._require_credentials()
        signed = {"host": _netloc(self.public_endpoint)}
        return self._presign("GET", key, ttl_s, signed, query=response_headers or {})

    # ------------------------------------------------------------------ 签名细节

    def _object_path(self, key: str) -> str:
        if not key or key.startswith("/") or ".." in key.split("/"):
            raise StorageUnavailable(f"非法对象键：{key!r}")
        return f"/{self.bucket}/{key}"

    def _require_credentials(self) -> None:
        if not self.access_key_id or not self.secret_access_key:
            raise StorageUnavailable(
                "对象存储凭据未配置（S3_ACCESS_KEY_ID / S3_SECRET_ACCESS_KEY）"
            )

    def _header_signed(
        self, method: str, path: str, *, content_type: str, body: bytes
    ) -> tuple[str, dict[str, str]]:
        """规范请求头签名：与 ``s3_check.py`` 一致，参与签名的头必须逐字发出。"""
        amz_date = datetime.now(UTC).strftime(AMZ_DATE_FORMAT)
        payload_hash = hashlib.sha256(body).hexdigest() if body else EMPTY_PAYLOAD_HASH
        signed_values = {
            "content-type": content_type,
            "host": _netloc(self.endpoint),
            "x-amz-content-sha256": payload_hash,
            "x-amz-date": amz_date,
        }
        names = sorted(signed_values)
        canonical_headers = "".join(f"{name}:{_trim(signed_values[name])}\n" for name in names)
        canonical = "\n".join(
            [
                method,
                urllib.parse.quote(path, safe="/"),
                "",
                canonical_headers,
                ";".join(names),
                payload_hash,
            ]
        )
        signature, scope = self._sign(amz_date, canonical)
        url = self.endpoint + urllib.parse.quote(path, safe="/")
        headers = {
            "Content-Type": content_type,
            "Content-Length": str(len(body)),
            "X-Amz-Content-SHA256": payload_hash,
            "X-Amz-Date": amz_date,
            "Authorization": (
                f"{ALGORITHM} Credential={self.access_key_id}/{scope}, "
                f"SignedHeaders={';'.join(names)}, Signature={signature}"
            ),
        }
        return url, headers

    def _presign(
        self,
        method: str,
        key: str,
        ttl_s: int,
        signed: Mapping[str, str],
        query: Mapping[str, str] | None = None,
    ) -> PresignedRequest:
        amz_date = datetime.now(UTC).strftime(AMZ_DATE_FORMAT)
        expires = max(1, min(int(ttl_s), MAX_PRESIGN_TTL_S))
        scope = f"{amz_date[:8]}/{self.region}/{SERVICE}/aws4_request"
        params: dict[str, str] = dict(query or {})
        params.update(
            {
                "X-Amz-Algorithm": ALGORITHM,
                "X-Amz-Credential": f"{self.access_key_id}/{scope}",
                "X-Amz-Date": amz_date,
                "X-Amz-Expires": str(expires),
                "X-Amz-SignedHeaders": ";".join(sorted(signed)),
            }
        )
        # 查询串按 AWS 规则编码后排序；签名与最终 URL 用同一份字符串，少编码一次都会 403。
        canonical_query = "&".join(
            f"{_encode(name)}={_encode(value)}" for name, value in sorted(params.items())
        )
        path = self._object_path(key)
        names = sorted(signed)
        canonical_headers = "".join(f"{name}:{_trim(signed[name])}\n" for name in names)
        canonical = "\n".join(
            [
                method,
                urllib.parse.quote(path, safe="/"),
                canonical_query,
                canonical_headers,
                ";".join(names),
                UNSIGNED_PAYLOAD,
            ]
        )
        signature, _ = self._sign(amz_date, canonical, scope=scope)
        url = (
            f"{self.public_endpoint}{urllib.parse.quote(path, safe='/')}"
            f"?{canonical_query}&X-Amz-Signature={signature}"
        )
        # host 由浏览器按 URL 自动带上，不进返回的 headers；其余签名头必须照发。
        headers = {_wire_name(name): signed[name] for name in names if name != "host"}
        return PresignedRequest(method=method, url=url, headers=headers)

    def _sign(self, amz_date: str, canonical: str, scope: str | None = None) -> tuple[str, str]:
        stamp = amz_date[:8]
        scope = scope or f"{stamp}/{self.region}/{SERVICE}/aws4_request"
        string_to_sign = "\n".join(
            [
                ALGORITHM,
                amz_date,
                scope,
                hashlib.sha256(canonical.encode()).hexdigest(),
            ]
        )
        key = ("AWS4" + self.secret_access_key).encode()
        for part in (stamp, self.region, SERVICE, "aws4_request"):
            key = hmac.new(key, part.encode(), hashlib.sha256).digest()
        return hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest(), scope

    def _transceive(
        self,
        url: str,
        headers: dict[str, str],
        body: bytes,
        *,
        method: str,
        key: str,
        read_body: bool = False,
    ) -> tuple[int, dict[str, str], bytes]:
        request = urllib.request.Request(
            url, data=body if method == "PUT" else None, headers=headers, method=method
        )
        content = b""
        try:
            with urllib.request.urlopen(request, timeout=self.request_timeout_s) as response:
                status, response_headers = response.status, dict(response.headers)
                raw = response.read()
                if read_body:
                    content = raw
        except urllib.error.HTTPError as error:
            with error:
                status, response_headers = error.code, dict(error.headers)
        except (urllib.error.URLError, OSError) as exc:
            # 日志只记对象键与原因：URL 与响应体都可能带出凭据或用户内容。
            raise StorageUnavailable(f"对象存储不可达：{exc}") from exc
        logger.debug("对象存储请求 %s %s -> %s", method, key, status)
        if status >= 500:
            raise StorageUnavailable(f"对象存储返回 HTTP {status}")
        return status, {name.lower(): value for name, value in response_headers.items()}, content


def _netloc(base: str) -> str:
    value = urllib.parse.urlsplit(base).netloc
    if not value:
        raise StorageUnavailable(f"对象存储地址不合法：{base!r}")
    return value


def _encode(value: str) -> str:
    """AWS URI 编码：非保留字符不转义，其余全部转义（``quote`` 的默认安全集正好多一个 ``/``）。"""
    return urllib.parse.quote(value, safe="")


def _trim(value: str) -> str:
    return " ".join(value.split()).strip()


def _wire_name(header: str) -> str:
    return "-".join(part.title() for part in header.split("-"))
