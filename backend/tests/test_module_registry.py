from __future__ import annotations

import importlib
from types import SimpleNamespace

from fastapi import APIRouter

from app.modules import MODULES

SERVICE_FACTORIES = {
    "auth": "get_auth_service",
    "users": "get_user_service",
    "teaching": "get_teaching_service",
    "experiments": "get_experiment_service",
    "reports": "get_report_service",
    "ai_review": "get_ai_review_service",
    "review": "get_review_service",
    "grades": "get_grade_service",
    "files": "get_file_service",
    "audit": "get_audit_service",
}

# 除 db 之外还需要协作对象的工厂；files 的存储客户端在测试里必须是假的，
# 否则这条底座用例会真的去连 S3 网关。
FACTORY_EXTRA_ARGS = {"files": {"storage": SimpleNamespace()}}


def test_registry_covers_all_planned_modules() -> None:
    assert {spec.name for spec in MODULES} == set(SERVICE_FACTORIES)


def test_module_prefixes_are_unique_and_absolute() -> None:
    prefixes = [spec.prefix for spec in MODULES]
    assert len(prefixes) == len(set(prefixes))
    assert all(prefix.startswith("/") and len(prefix) > 1 for prefix in prefixes)


def test_each_module_owns_its_router() -> None:
    routers = [spec.router for spec in MODULES]
    assert all(isinstance(router, APIRouter) for router in routers)
    assert len(routers) == len({id(router) for router in routers})


def test_each_module_registers_its_service_dependency() -> None:
    session = SimpleNamespace()
    for spec in MODULES:
        deps = importlib.import_module(f"app.modules.{spec.name}.deps")
        factory = getattr(deps, SERVICE_FACTORIES[spec.name])
        service = factory(session, **FACTORY_EXTRA_ARGS.get(spec.name, {}))  # type: ignore[arg-type]
        assert service.db is session


def test_app_mounts_every_registered_module(client) -> None:
    modules = client.get("/api/v1/meta").json()["data"]["modules"]
    assert [item["prefix"] for item in modules] == [spec.prefix for spec in MODULES]
