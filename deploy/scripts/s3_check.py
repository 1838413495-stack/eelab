#!/usr/bin/env python3
"""SeaweedFS S3 网关自检：只依赖标准库，签出与 #8 一致的 SigV4 请求。

为什么不用 boto3：这条链路要在 CI、备份演练和裸机上都跑得通，标准库版本没有环境前置。

用法：
    python3 deploy/scripts/s3_check.py                 # 网关往返自检（写入并删除探针）
    python3 deploy/scripts/s3_check.py --action write  # 留下确定性探针，供备份演练
    python3 deploy/scripts/s3_check.py --action verify --endpoint http://storage:8333
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PROBE_KEY = "deploy/drill.bin"
PROBE_BODY = b"eelab storage drill payload -- reproducible across backup and restore"
PROBE_SHA256 = hashlib.sha256(PROBE_BODY).hexdigest()
REGION = "us-east-1"
CONTENT_TYPE = "application/octet-stream"


def read_env(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        values[key.strip()] = value.strip()
    return values


def _signing_key(secret: str, datestamp: str) -> bytes:
    key = ("AWS4" + secret).encode()
    for part in (datestamp, REGION, "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return key


class S3:
    """path-style 的最小 SigV4 客户端；参与签名的头与实际发出的头必须逐字一致。"""

    def __init__(self, endpoint: str, access_key: str, secret_key: str, bucket: str) -> None:
        self.endpoint = endpoint.rstrip("/")
        self.netloc = urllib.parse.urlsplit(endpoint).netloc
        self.access_key = access_key
        self.secret_key = secret_key
        self.bucket = bucket

    def request(
        self, method: str, key: str = "", *, body: bytes = b"", sign: bool = True
    ) -> tuple[int, bytes]:
        path = "/" + self.bucket + (("/" + key) if key else "")
        url = self.endpoint + urllib.parse.quote(path, safe="/")
        payload_hash = hashlib.sha256(body).hexdigest()
        headers = {"Content-Type": CONTENT_TYPE, "Content-Length": str(len(body))}
        if sign:
            amz_date = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            datestamp = amz_date[:8]
            canonical_headers = (
                f"content-type:{CONTENT_TYPE}\n"
                f"host:{self.netloc}\n"
                f"x-amz-content-sha256:{payload_hash}\n"
                f"x-amz-date:{amz_date}\n"
            )
            signed_headers = "content-type;host;x-amz-content-sha256;x-amz-date"
            canonical_request = "\n".join(
                [method, urllib.parse.quote(path, safe="/"), "", canonical_headers, signed_headers, payload_hash]
            )
            scope = f"{datestamp}/{REGION}/s3/aws4_request"
            string_to_sign = "\n".join(
                [
                    "AWS4-HMAC-SHA256",
                    amz_date,
                    scope,
                    hashlib.sha256(canonical_request.encode()).hexdigest(),
                ]
            )
            signature = hmac.new(
                _signing_key(self.secret_key, datestamp), string_to_sign.encode(), hashlib.sha256
            ).hexdigest()
            headers["x-amz-content-sha256"] = payload_hash
            headers["x-amz-date"] = amz_date
            headers["Authorization"] = (
                f"AWS4-HMAC-SHA256 Credential={self.access_key}/{scope}, "
                f"SignedHeaders={signed_headers}, Signature={signature}"
            )
        req = urllib.request.Request(url, data=body if method != "GET" else None, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", default=Path(__file__).resolve().parents[1] / ".env", type=Path)
    parser.add_argument("--endpoint", default=None, help="默认用 .env 的 S3_PORT 拼 127.0.0.1；容器内传 http://storage:8333")
    parser.add_argument("--action", choices=("all", "write", "verify", "wipe"), default="all")
    parser.add_argument("--key", default=PROBE_KEY)
    args = parser.parse_args()

    env = read_env(args.env)
    missing = [k for k in ("S3_ACCESS_KEY_ID", "S3_SECRET_ACCESS_KEY", "S3_BUCKET") if not env.get(k)]
    if missing:
        print(f"{args.env} 缺少 {missing}", file=sys.stderr)
        return 2
    endpoint = args.endpoint or f"http://127.0.0.1:{env.get('S3_PORT', '8333')}"
    s3 = S3(endpoint, env["S3_ACCESS_KEY_ID"], env["S3_SECRET_ACCESS_KEY"], env["S3_BUCKET"])
    failures: list[str] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        print(f"{'PASS' if ok else 'FAIL'} {name}{(': ' + detail) if detail else ''}")
        if not ok:
            failures.append(name)

    status, _ = s3.request("GET", args.key, sign=False)
    check("匿名读取被拒", status == 403, f"status={status}")

    status, body = s3.request("GET", "")
    if status == 404 and b"NoSuchBucket" in body:
        # 全新卷上桶还不存在；显式建桶让自检与部署都能幂等收敛（autoCreateBucket 只在写入时兜底）。
        create_status, _ = s3.request("PUT", "")
        check(f"创建 {env['S3_BUCKET']}", create_status in (200, 204), f"status={create_status}")
        status, body = s3.request("GET", "")
    check(f"列举 {env['S3_BUCKET']}", status == 200, f"status={status}")

    if args.action in ("all", "write"):
        status, body = s3.request("PUT", args.key, body=PROBE_BODY)
        check("写入探针", status == 200, f"status={status} body={body[:120]!r}")

    if args.action in ("all", "verify"):
        status, body = s3.request("GET", args.key)
        digest = hashlib.sha256(body).hexdigest() if status == 200 else ""
        check("读回探针且 sha256 一致", status == 200 and digest == PROBE_SHA256, f"status={status} sha256={digest[:16]}")

    if args.action in ("all", "wipe"):
        status, _ = s3.request("DELETE", args.key)
        check("删除探针", status in (200, 204), f"status={status}")
        status, _ = s3.request("GET", args.key)
        check("删除后不可读", status == 404, f"status={status}")

    if failures:
        print(f"自检失败：{failures}", file=sys.stderr)
        return 1
    print(f"探针 {args.key}：sha256={PROBE_SHA256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
