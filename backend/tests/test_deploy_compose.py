"""编排与配置漂移校验（issue #18）。

`deploy/` 的 compose 文件与 `backend/app/core/config.py` 的 Settings 字段是同一份约定的两处表达，
这里静态校验两者不脱节——不需要 Docker 守护进程，CI 与本机都能秒级执行。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml

from app.core.config import Settings
from app.worker import CONSUMED_QUEUES

REPO_ROOT = Path(__file__).resolve().parents[2]
DEPLOY = REPO_ROOT / "deploy"

# 只服务编排、不进应用配置的变量；#12 的 AI_ 与 Redis/S3 的对外端口属于这一类，
# 而 S3_ENDPOINT / S3_BUCKET / S3_ACCESS_KEY_ID / S3_SECRET_ACCESS_KEY 自 #8 起由 Settings 读取。
INFRA_KEYS = {
    "MYSQL_ROOT_PASSWORD",
    "MYSQL_DATABASE",
    "MYSQL_USER",
    "MYSQL_PASSWORD",
    "MYSQL_PORT",
    "REDIS_PORT",
    "S3_PORT",
    "NGINX_PORT",
    "API_PORT",
}


class _ComposeLoader(yaml.SafeLoader):
    """容忍 compose 的合并标签：!reset / !override 只在多文件合并阶段有意义。"""


def _passthrough(loader: yaml.SafeLoader, node: yaml.nodes.CollectionNode) -> Any:
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_mapping(node)


for _tag in ("!reset", "!override"):
    _ComposeLoader.add_constructor(_tag, _passthrough)


def _load(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        return yaml.load(handle, Loader=_ComposeLoader)


def _env_items(path: Path) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        pairs.append((key.strip(), value.strip()))
    return pairs


def _env_file_keys(path: Path) -> set[str]:
    return {key for key, _ in _env_items(path)}


def test_compose_defines_the_expected_services() -> None:
    services = _load(DEPLOY / "docker-compose.yml")["services"]
    assert set(services) == {
        "mysql",
        "redis",
        "storage",
        "migrate",
        "api",
        "worker",
        "nginx",
    }
    for name in ("migrate", "api", "worker"):
        assert services[name]["build"]["context"] == "../backend"


def test_storage_credentials_are_rendered_at_boot_not_committed() -> None:
    """SeaweedFS 只吃配置文件，因此凭据在容器启动时从 .env 渲染进数据卷，仓库里不留字面量。"""
    storage = _load(DEPLOY / "docker-compose.yml")["services"]["storage"]
    script = storage["entrypoint"][2]
    assert '"accessKey": "$$S3_ACCESS_KEY_ID"' in script
    assert '"secretKey": "$$S3_SECRET_ACCESS_KEY"' in script
    assert "umask 077" in script
    assert "-s3.config=/data/s3.json" in storage["command"]


def test_storage_identity_config_matches_the_seaweedfs_schema() -> None:
    """weed 4.x 用 protojson 解析 s3.json：`credentials` 是 repeated，未知字段会让进程启动即 fatal。

    这份配置是 shell 里的 heredoc，没有任何校验会替我们兜住，只能在这里钉死结构。
    """
    script = _load(DEPLOY / "docker-compose.yml")["services"]["storage"]["entrypoint"][2]
    payload = script.split("<<JSON\n", 1)[1].split("\nJSON\n", 1)[0]
    config = json.loads(payload)

    assert set(config) == {"identities"}
    (identity,) = config["identities"]
    assert set(identity) == {"name", "credentials", "actions"}
    (credential,) = identity["credentials"]
    assert set(credential) == {"accessKey", "secretKey"}
    assert "Admin" in identity["actions"]


def test_storage_is_on_the_default_startup_path() -> None:
    compose = _load(DEPLOY / "docker-compose.yml")
    storage = compose["services"]["storage"]
    assert not storage.get("profiles"), "存储已进默认路径，不再用 profile 开关"
    assert storage["volumes"] == ["seaweed-data:/data"]
    assert compose["volumes"] == {"mysql-data": None, "redis-data": None, "seaweed-data": None}
    # 未签名的 S3 请求返回 403，健康检查只在端口不通时失败。
    assert "http://127.0.0.1:8333/" in storage["healthcheck"]["test"][-1]


def test_compose_env_keys_do_not_drift_from_settings() -> None:
    compose = _load(DEPLOY / "docker-compose.yml")
    declared = _env_file_keys(DEPLOY / ".env.example")

    injected: set[str] = set(declared)
    for service in compose["services"].values():
        injected.update((service.get("environment") or {}).keys())

    settings_fields = {name.upper() for name in Settings.model_fields}
    unknown = injected - settings_fields - INFRA_KEYS
    assert not unknown, f"编排注入了 Settings 不读取的键：{sorted(unknown)}"


def test_env_example_covers_every_ai_settings_field() -> None:
    """#72：AI_ 键必须整组出现在 .env.example，别等联调时才发现少配了键。

    与上面的漂移守卫互补：那条防"注入了 Settings 不认识的键"，这条防"Settings 认识的键没人配"。
    正查只做 AI_ 前缀——DATABASE_URL / S3_ENDPOINT 等由 compose 按服务名注入，
    本就不该写进 .env.example。
    """
    declared = _env_file_keys(DEPLOY / ".env.example")
    expected = {name.upper() for name in Settings.model_fields if name.startswith("ai_")}
    missing = expected - declared
    assert not missing, f"deploy/.env.example 缺少 AI_ 键：{sorted(missing)}"


def test_service_urls_use_compose_hosts_not_localhost() -> None:
    environment = _load(DEPLOY / "docker-compose.yml")["x-app-environment"]
    assert "@mysql:3306/" in environment["DATABASE_URL"]
    assert environment["REDIS_URL"].startswith("redis://redis:")
    assert environment["CELERY_BROKER_URL"].startswith("redis://redis:")
    assert environment["S3_ENDPOINT"] == "http://storage:8333"
    # 存储有两个端点：API 用 compose 服务名读写对象，签名地址必须用浏览器够得着的地址，
    # 写反了的症状是"地址签出来了但浏览器一律 403"——签名把 host 算进去了。
    assert "storage" not in environment["S3_PUBLIC_ENDPOINT"]


def test_credentials_are_never_literals() -> None:
    # ACCESS_KEY 收尾的是 S3_SECRET_ACCESS_KEY：SigV4 的私钥，和口令同级。
    secret_suffixes = ("PASSWORD", "SECRET", "ACCESS_KEY")
    compose = _load(DEPLOY / "docker-compose.yml")
    for name, service in compose["services"].items():
        for key, value in (service.get("environment") or {}).items():
            if key.endswith(secret_suffixes):
                assert str(value).startswith("${"), f"{name}.{key} 必须是变量引用"

    for key, value in _env_items(DEPLOY / ".env.example"):
        if key.endswith(secret_suffixes):
            assert value.startswith("change-me"), f"{key} 需要保持占位值，真实密钥不入库"


def test_prod_override_hardens_the_runtime() -> None:
    prod = _load(DEPLOY / "docker-compose.prod.yml")["services"]
    assert prod["api"]["environment"] == {"APP_ENV": "prod", "LOG_JSON": "true"}
    assert not prod["api"]["volumes"]
    assert not prod["worker"]["volumes"]
    assert not prod["mysql"]["ports"]
    assert prod["nginx"]["ports"] == ["${NGINX_PORT}:80"]


def _flag_value(command: list[str], flag: str) -> str | None:
    """compose 的 command 是 argv 列表，`--workers 4` 与 `--workers=4` 两种写法都要认。"""
    for index, token in enumerate(command):
        if token == flag and index + 1 < len(command):
            return command[index + 1]
        if token.startswith(f"{flag}="):
            return token.split("=", 1)[1]
    return None


def test_process_pools_fit_the_mysql_connection_budget() -> None:
    """每个进程一份连接池：进程数 ×（pool_size + max_overflow）必须装进 max_connections。

    这笔账今天能算清，将来改任一处就会算错，而症状是高峰期所有请求一起卡在建连上——
    最难查的那类故障。所以把三个来源（compose 进程数、.env 池子、MySQL 上限）放在一起对。
    """
    base = _load(DEPLOY / "docker-compose.yml")["services"]
    prod = _load(DEPLOY / "docker-compose.prod.yml")["services"]
    env = dict(_env_items(DEPLOY / ".env.example"))

    per_process = int(env["DB_POOL_SIZE"]) + int(env["DB_MAX_OVERFLOW"])
    api_processes = int(_flag_value(prod["api"]["command"], "--workers") or "0")
    # celery 的 prefork 默认按宿主机 CPU 数起进程，不点名就等于把连接预算交给机器的运气。
    worker_processes = int(_flag_value(prod["worker"]["command"], "--concurrency") or "0")
    assert api_processes and worker_processes, "生产层必须点名两个服务的进程数"

    needed = (api_processes + worker_processes) * per_process
    limit = int(_flag_value(base["mysql"]["command"], "--max-connections") or "0")
    assert limit >= needed, (
        f"连接预算 {api_processes}+{worker_processes} 进程 × {per_process} 连接 = {needed}，"
        f"超过 mysql --max-connections={limit}"
    )

    # 生产层换了整条 command，队列消费面也不能被顺手改窄：-Q 与代码声明同源。
    for service in (base["worker"], prod["worker"]):
        assert set((_flag_value(service["command"], "-Q") or "").split(",")) == set(CONSUMED_QUEUES)
        assert "-O" in service["command"] and "fair" in service["command"], (
            "每任务限速只在 -O fair 下生效"
        )
