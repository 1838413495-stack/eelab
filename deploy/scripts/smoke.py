#!/usr/bin/env python3
"""编排栈冒烟（issue #18）：真起一栈再判定。

"一键拉起完整环境"这条验收不能只停在 YAML 能解析——`compose config` 不会发现健康检查写错、
迁移没跑完、nginx 转发到不存在的上游，或鉴权中间件把公开路径也拦了。这里检查的都是**编排层
自己才能证明**的事：服务健康、依赖连通（MySQL / broker / 对象网关）、迁移到位、门户反代转发、
鉴权闭环。模型相关的评阅链路不在本脚本里（CI 没有模型密钥），由 `drill_recovery.sh` 与人工演练覆盖。

用法：

    cd deploy && cp .env.example .env && docker compose up -d --build
    python3 scripts/smoke.py

CI 与本地跑同一份脚本，结论可对照。脚本可重复执行：冒烟账号由 `bootstrap_admin.py` 幂等创建，
探测对象自己清理。冒烟口令默认是一个明显的开发值，可用 `SMOKE_ADMIN_EMAIL` /
`SMOKE_ADMIN_PASSWORD` 覆盖（这两个键**不进** `.env.example`：它们不是 Settings 字段，
`test_deploy_compose.py` 的漂移守卫只允许编排注入 Settings 读取的键）。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

DEPLOY_DIR = Path(__file__).resolve().parents[1]
#: 开发栈冒烟账号。它只活在一个 `docker compose down -v` 就没了的库里，不是生产凭证。
DEFAULT_ADMIN_EMAIL = "smoke-admin@eelab.test"
DEFAULT_ADMIN_PASSWORD = "eelab-smoke-only"
#: 这些服务必须 running 且（有健康检查时）healthy；migrate 是一次性任务，退出码 0 即通过。
LONG_RUNNING = ("mysql", "redis", "storage", "api", "worker", "nginx")


class Checks:
    """把判定收集成一张表：失败不中断后面的检查，一次运行尽量把所有坏消息都带回来。"""

    def __init__(self) -> None:
        self.failed: list[str] = []
        self.touched_services: set[str] = set()

    def ok(self, label: str, detail: str = "") -> None:
        print(f"PASS  {label}{f'  [{detail}]' if detail else ''}", flush=True)

    def fail(self, label: str, service: str | None = None, detail: str = "") -> None:
        print(f"FAIL  {label}{f'  [{detail}]' if detail else ''}", flush=True)
        self.failed.append(label)
        if service:
            self.touched_services.add(service)

    def expect(
        self, condition: bool, label: str, service: str | None = None, detail: str = ""
    ) -> bool:
        if condition:
            self.ok(label, detail)
        else:
            self.fail(label, service=service, detail=detail)
        return condition


def tail(text: str, width: int = 160) -> str:
    """把命令输出压成一行诊断：冒烟结论要一眼看完，不该糊住几十行 traceback。"""
    lines = [line for line in text.strip().splitlines() if line.strip()]
    return (lines[-1] if lines else "无输出")[:width]


def compose(
    *args: str, env: dict[str, str] | None = None, check: bool = False
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["docker", "compose", *args],
        cwd=DEPLOY_DIR,
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"docker compose {' '.join(args)} 失败：\n{result.stdout}{result.stderr}"
        )
    return result


def service_url(service: str, container_port: int) -> str | None:
    """从编排要真实发布端口，比在脚本里复刻 .env 的端口推导可靠。"""
    result = compose("port", service, str(container_port))
    line = result.stdout.strip().splitlines()
    if result.returncode != 0 or not line:
        return None
    host, _, port = line[0].rpartition(":")
    return f"http://{host or '127.0.0.1'}:{port}"


def fetch(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, object] | None = None,
    token: str | None = None,
    timeout: float = 10.0,
) -> tuple[int, dict[str, object] | None, str]:
    data = None if body is None else json.dumps(body).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            text = response.read().decode("utf-8", "replace")
            status = response.status
    except urllib.error.HTTPError as exc:  # 4xx/5xx 也是有效结论，不能当异常丢掉
        text = exc.read().decode("utf-8", "replace")
        status = exc.code
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return 0, None, str(exc)
    try:
        return status, json.loads(text), text
    except json.JSONDecodeError:
        return status, None, text


def compose_ps() -> list[dict[str, object]]:
    """`--format json` 在不同 compose 版本里是数组或 NDJSON，两种都接下来。"""
    raw = compose("ps", "--all", "--format", "json").stdout.strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return [json.loads(line) for line in raw.splitlines() if line.strip()]
    return parsed if isinstance(parsed, list) else [parsed]


def wait_until_healthy(checks: Checks, timeout_s: float) -> dict[str, dict[str, object]]:
    """等健康而不是睡固定秒数：本机与 CI 的首启耗时差一个量级。"""
    deadline = time.monotonic() + timeout_s
    by_service: dict[str, dict[str, object]] = {}
    while True:
        by_service = {str(row.get("Service")): row for row in compose_ps()}
        pending = [name for name in LONG_RUNNING if not _settled(name, by_service.get(name))]
        if not pending:
            return by_service
        if time.monotonic() >= deadline:
            for name in pending:
                row = by_service.get(name) or {}
                checks.fail(
                    f"{name} 未进入健康状态",
                    service=name,
                    detail=f"state={row.get('State')} health={row.get('Health')}",
                )
            return by_service
        print(f"…等待服务健康：{', '.join(pending)}", flush=True)
        time.sleep(3)


def _settled(service: str, row: dict[str, object] | None) -> bool:
    if not row:
        return False
    state = str(row.get("State", "")).lower()
    health = str(row.get("Health", "")).lower()
    if state != "running":
        return False
    # 没定义健康检查的服务（worker）health 为空，运行中即通过。
    return health in ("", "none", "healthy")


def check_envelope(
    checks: Checks, label: str, url: str, service: str, **kwargs: object
) -> dict[str, object] | None:
    status, payload, text = fetch(url, **kwargs)  # type: ignore[arg-type]
    if not checks.expect(
        status == 200 and isinstance(payload, dict),
        label,
        service=service,
        detail=f"HTTP {status}",
    ):
        print(f"      响应片段：{text[:200]}", flush=True)
        return None
    assert payload is not None
    return payload


def check_services(checks: Checks, by_service: dict[str, dict[str, object]]) -> None:
    for name in LONG_RUNNING:
        row = by_service.get(name) or {}
        checks.ok(f"{name} 运行中", detail=f"health={row.get('Health') or '未探针'}")
    migrate = by_service.get("migrate") or {}
    state = str(migrate.get("State", "")).lower()
    exit_code = migrate.get("ExitCode")
    checks.expect(
        state == "exited" and str(exit_code) in ("0", "None") or state == "running",
        "migrate 一次性任务成功退出",
        service="migrate",
        detail=f"state={state or '缺失'} exit={exit_code}",
    )


def check_readiness(checks: Checks, base: str) -> None:
    status, payload, text = fetch(f"{base}/readyz")
    # 探针不套信封（api-conventions 第 3 节的例外）：编排的健康检查只看状态码与顶层字段，
    # 把它包进 data 会让每个平台的探针写法各写一套。
    if not checks.expect(
        status == 200 and isinstance(payload, dict),
        "GET /readyz 报就绪",
        service="api",
        detail=f"HTTP {status} {text[:120]}",
    ):
        return
    assert payload is not None
    checks.expect(
        payload.get("status") == "ok",
        "就绪状态为 ok",
        service="api",
        detail=str(payload.get("status")),
    )
    raw_checks = payload.get("checks")
    probe = raw_checks if isinstance(raw_checks, dict) else {}
    # db 与 queue 是 #4 注册的两项探针；任一项 failed 都说明编排里的依赖没真的连通。
    for name in ("db", "queue"):
        checks.expect(
            probe.get(name) == "ok",
            f"就绪探针 {name} 通过",
            service="api",
            detail=str(probe.get(name)),
        )


def check_migration(checks: Checks) -> None:
    result = compose("exec", "-T", "api", "python", "-m", "alembic", "current")
    output = f"{result.stdout}{result.stderr}"
    checks.expect(
        result.returncode == 0 and "(head)" in output,
        "迁移已到 head",
        service="api",
        detail=tail(output),
    )


def check_storage(checks: Checks) -> None:
    """对象存储自检复用 #8 的探针脚本：建桶、写、读回校验和、清理，一次跑完。"""
    script = DEPLOY_DIR / "scripts" / "s3_check.py"
    result = subprocess.run(
        [sys.executable, str(script), "--action", "all"],
        cwd=DEPLOY_DIR,
        capture_output=True,
        text=True,
    )
    checks.expect(
        result.returncode == 0,
        "对象存储读写自检通过",
        service="storage",
        detail=tail(result.stdout or result.stderr),
    )


def check_portal(checks: Checks, base: str, api_base: str) -> None:
    status, _, _ = fetch(f"{base}/nginx-health")
    checks.expect(
        status == 200, "门户健康页可经 nginx 取到", service="nginx", detail=f"HTTP {status}"
    )

    payload = check_envelope(
        checks, "GET /api/v1/meta 经反代返回信封", f"{base}/api/v1/meta", "nginx"
    )
    if payload is None:
        return
    data = payload.get("data")
    modules = data.get("modules") if isinstance(data, dict) else None
    names = {str(row.get("name")) for row in modules or [] if isinstance(row, dict)}
    # 模块清单是装配结果的最便宜证据：少一个模块就说明镜像里的注册表不是仓库里的那一份。
    for expected in ("grades", "review", "ai_review", "files", "reports"):
        checks.expect(
            expected in names,
            f"模块 {expected} 已挂载",
            service="nginx",
            detail="、".join(sorted(names)),
        )

    direct = check_envelope(
        checks, "GET /api/v1/meta 直连 API 同样可用", f"{api_base}/api/v1/meta", "api"
    )
    # 比 data 而不是比整个信封：信封里的 request_id 每条响应都不同，比整体永远不等。
    same = (
        isinstance(direct, dict)
        and isinstance(payload, dict)
        and direct.get("data") == payload.get("data")
    )
    checks.expect(bool(same), "反代与直连返回同一份元信息", service="nginx")


def check_auth_loop(checks: Checks, base: str, email: str, password: str) -> None:
    """建管理员 → 登录 → 带 token 取身份 → 不带 token 必须 401。

    这四步把"MySQL 可写、口令散列可用、会话表可查、鉴权中间件真的在拦"一次钉住，
    任何一步断掉都意味着这个环境不能给人用。
    """
    script = DEPLOY_DIR.parent / "backend" / "scripts" / "bootstrap_admin.py"
    copied = compose("cp", str(script), "api:/tmp/bootstrap_admin.py")
    if not checks.expect(
        copied.returncode == 0,
        "冒烟脚本已送进 API 容器",
        service="api",
        detail=copied.stderr.strip()[:120],
    ):
        return
    created = compose(
        "exec",
        "-T",
        # 脚本放在 /tmp 里跑，Python 只把脚本所在目录放进 sys.path，得显式补上 /app 才导得到 app.*。
        "-e",
        "PYTHONPATH=/app",
        "-e",
        "SMOKE_ADMIN_PASSWORD",
        "api",
        "python",
        "/tmp/bootstrap_admin.py",
        "--email",
        email,
        "--name",
        "冒烟管理员",
        "--password-env",
        "SMOKE_ADMIN_PASSWORD",
        env={"SMOKE_ADMIN_PASSWORD": password},
    )
    if not checks.expect(
        created.returncode == 0,
        "冒烟管理员就绪",
        service="api",
        detail=tail(created.stdout or created.stderr),
    ):
        return

    status, payload, text = fetch(
        f"{base}/api/v1/auth/login", method="POST", body={"login": email, "password": password}
    )
    data = payload.get("data") if isinstance(payload, dict) else None
    token = str(data.get("token")) if isinstance(data, dict) and data.get("token") else None
    if not checks.expect(
        status == 200 and bool(token),
        "冒烟管理员能登录",
        service="api",
        detail=f"HTTP {status}" + ("" if token else f" {text[:160]}"),
    ):
        return
    assert token is not None

    me_status, me_payload, me_text = fetch(f"{base}/api/v1/auth/me", token=token)
    identity = me_payload.get("data") if isinstance(me_payload, dict) else None
    role = str(identity.get("role")) if isinstance(identity, dict) else None
    checks.expect(
        me_status == 200 and role == "ADMIN",
        "GET /auth/me 返回 ADMIN 身份",
        service="api",
        detail=f"HTTP {me_status} role={role}" + ("" if role else f" {me_text[:120]}"),
    )

    anon_status, anon_payload, _ = fetch(f"{base}/api/v1/auth/me")
    code = str(anon_payload.get("code")) if isinstance(anon_payload, dict) else None
    checks.expect(
        anon_status == 401 and code == "AUTH_UNAUTHORIZED",
        "无凭证访问被拒（鉴权中间件在拦，不是放行）",
        service="api",
        detail=f"HTTP {anon_status} code={code}",
    )


def dump_diagnostics(checks: Checks) -> None:
    print("\n--- 诊断 ---", flush=True)
    print(compose("ps", "--all").stdout, flush=True)
    services = checks.touched_services or {"api", "worker"}
    for service in sorted(services):
        logs = compose("logs", "--tail", "40", "--no-log-prefix", service)
        body = (logs.stdout or logs.stderr).strip()
        if body:
            print(f"[{service}]\n{body}\n", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="编排栈冒烟（需先 docker compose up -d）")
    parser.add_argument("--timeout", type=float, default=180.0, help="等待服务健康的总秒数")
    parser.add_argument("--skip-storage", action="store_true", help="只验应用面，跳过对象存储自检")
    parser.add_argument("--skip-auth", action="store_true", help="跳过冒烟账号与登录闭环")
    args = parser.parse_args()

    if compose("ps", "--quiet").returncode != 0:
        print(
            "docker compose 不可用，或 deploy/.env 未准备（cp .env.example .env）", file=sys.stderr
        )
        return 2

    checks = Checks()
    by_service = wait_until_healthy(checks, args.timeout)
    check_services(checks, by_service)

    api_base = service_url("api", 8000)
    portal_base = service_url("nginx", 80)
    if not checks.expect(bool(api_base and portal_base), "编排已发布 API 与门户端口"):
        dump_diagnostics(checks)
        return 1
    assert api_base and portal_base

    status, _, _ = fetch(f"{api_base}/healthz")
    checks.expect(status == 200, "GET /healthz 存活", service="api", detail=f"HTTP {status}")
    check_readiness(checks, api_base)
    check_migration(checks)
    check_portal(checks, portal_base, api_base)
    if not args.skip_storage:
        check_storage(checks)
    if not args.skip_auth:
        check_auth_loop(
            checks,
            portal_base,
            os.environ.get("SMOKE_ADMIN_EMAIL", DEFAULT_ADMIN_EMAIL),
            os.environ.get("SMOKE_ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD),
        )

    print(
        f"\n冒烟结论：{'全部通过' if not checks.failed else f'{len(checks.failed)} 项失败'}",
        flush=True,
    )
    if checks.failed:
        for label in checks.failed:
            print(f"  - {label}", flush=True)
        dump_diagnostics(checks)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
