#!/usr/bin/env python3
"""规模基线压测：只用标准库，量出当前编排在开发机能顶住多少请求。

覆盖三条真实存在的路径（其余要等 #9/#16 的业务端点）：
    nginx 静态入口        --mode static
    api 健康/元信息        --mode api            （经 nginx，含中间件与响应信封）
    S3 对象写入+读回       --mode storage        （经 storage 网关，1 MiB 载荷）

它不是容量结论：几百~两千用户的验收要等业务端点落地后按同样方法重跑，这里只固定方法与基线数字。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import statistics
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

BODY_1MIB = b"\0" * (1024 * 1024)


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1))))
    return ordered[rank]


class Workload:
    def __init__(self, mode: str, env: dict[str, str], endpoint: str | None, url: str | None = None) -> None:
        self.mode = mode
        self.env = env
        self.errors: dict[str, int] = {}
        self.lock = threading.Lock()
        self.key = "deploy/loadtest.bin"
        base = (endpoint or "").rstrip("/")
        if mode == "storage":
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from s3_check import S3  # 复用同一套 SigV4 实现，避免压测路径与应用路径行为不一致

            self.s3 = S3(
                base or f"http://127.0.0.1:{env.get('S3_PORT', '8333')}",
                env["S3_ACCESS_KEY_ID"],
                env["S3_SECRET_ACCESS_KEY"],
                env["S3_BUCKET"],
            )
        else:
            paths = {"static": "/", "api": "/api/v1/meta"}
            base = base or f"http://127.0.0.1:{env.get('NGINX_PORT', '8080')}"
            self.url = url or base + paths[mode]

    def _note_error(self, label: str) -> None:
        with self.lock:
            self.errors[label] = self.errors.get(label, 0) + 1

    def run_once(self) -> bool:
        try:
            if self.mode == "storage":
                status, _ = self.s3.request("PUT", self.key, body=BODY_1MIB)
                if status != 200:
                    self._note_error(f"PUT {status}")
                    return False
                status, body = self.s3.request("GET", self.key)
                if status != 200 or len(body) != len(BODY_1MIB):
                    self._note_error(f"GET {status}")
                    return False
                return True
            with urllib.request.urlopen(self.url, timeout=10) as resp:
                resp.read()
                if resp.status != 200:
                    self._note_error(f"HTTP {resp.status}")
                    return False
            return True
        except urllib.error.HTTPError as err:
            self._note_error(f"HTTP {err.code}")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as err:
            self._note_error(f"{type(err).__name__}: {getattr(err, 'reason', err)}")
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("static", "api", "storage"), required=True)
    parser.add_argument("--env", default=Path(__file__).resolve().parents[1] / ".env", type=Path)
    parser.add_argument("--endpoint", default=None, help="覆盖被测地址；容器内跑网关时传 http://storage:8333")
    parser.add_argument("--url", default=None, help="static/api 模式直接指定完整 URL，例如 http://127.0.0.1:8080/readyz")
    parser.add_argument("--concurrency", type=int, default=32)
    parser.add_argument("--duration", type=float, default=10.0, help="秒")
    args = parser.parse_args()

    env = {}
    for line in args.env.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            env[key.strip()] = value.strip()

    workload = Workload(args.mode, env, args.endpoint, args.url)
    latencies: list[float] = []
    stop_at = time.monotonic() + args.duration
    deadline_lock = threading.Lock()

    def worker() -> None:
        local: list[float] = []
        while time.monotonic() < stop_at:
            started = time.perf_counter()
            ok = workload.run_once()
            if ok:
                local.append(time.perf_counter() - started)
        with deadline_lock:
            latencies.extend(local)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(worker) for _ in range(args.concurrency)]
        concurrent.futures.wait(futures)
    elapsed = max(args.duration, 1e-9)
    ok_count = len(latencies)
    host = urlsplit(workload.url if args.mode != "storage" else f"http://{workload.s3.netloc}")

    print(f"模式={args.mode} 目标={host.netloc} 并发={args.concurrency} 时长={args.duration:.1f}s")
    print(
        "成功请求=%d  RPS=%.1f  错误=%d"
        % (ok_count, ok_count / elapsed, sum(workload.errors.values()))
    )
    print(
        "延迟 p50=%.1fms  p95=%.1fms  p99=%.1fms  max=%.1fms"
        % (
            percentile(latencies, 50) * 1000,
            percentile(latencies, 95) * 1000,
            percentile(latencies, 99) * 1000,
            (max(latencies) * 1000) if latencies else 0.0,
        )
    )
    if latencies:
        print("平均=%.1fms  标准差=%.1fms" % (statistics.fmean(latencies) * 1000, statistics.pstdev(latencies) * 1000))
    if workload.errors:
        print("错误分布：" + ", ".join(f"{k}×{v}" for k, v in sorted(workload.errors.items())))
    if args.mode == "storage":
        workload.s3.request("DELETE", workload.key)
    return 1 if workload.errors else 0


if __name__ == "__main__":
    sys.exit(main())
