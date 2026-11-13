# EELab 后端

FastAPI 模块化单体基座。业务模块通过注册表挂载，接口契约由 `docs/` 下的规范文档约束。
本目录当前只包含工程骨架与公共设施，业务表模型归 #5、认证归 #6、文件归 #8、队列归 #10、AI 归 #12。

## 快速开始

需要 MySQL/Redis 时走编排（推荐，一条命令起全套依赖并完成迁移）：

```bash
cd ../deploy && cp .env.example .env && docker compose up -d
```

只跑接口与测试时不必起依赖（测试不连数据库）：

```bash
cd backend
cp .env.example .env      # 按本机环境调整
uv sync
uv run uvicorn app.main:app --reload
```

- 健康检查：<http://127.0.0.1:8000/healthz>、<http://127.0.0.1:8000/readyz>
- 元信息与已挂载模块：<http://127.0.0.1:8000/api/v1/meta>
- 交互式文档：<http://127.0.0.1:8000/docs>（`APP_ENV=prod` 时自动关闭）

## 常用命令

| 目的 | 命令 |
|---|---|
| 静态检查 | `uv run ruff check app tests scripts` |
| 格式化 | `uv run ruff format app tests scripts` |
| 类型检查 | `uv run mypy app` |
| 测试 | `uv run pytest` |
| 导出契约快照 | `uv run python scripts/export_openapi.py` |
| 校验契约未漂移 | `uv run python scripts/export_openapi.py --check` |
| 数据库迁移（#5 起） | `uv run alembic upgrade head` |
| 生成迁移（#5 起） | `uv run alembic revision --autogenerate -m "..."` |
| 启动 Worker（#10 起） | `uv run celery -A app.worker:celery_app worker` |

## 目录

```text
backend/
├── app/
│   ├── main.py            # 应用工厂 create_app()
│   ├── core/              # 配置、日志、错误码、响应信封、中间件
│   ├── db/                # 声明基类、引擎与会话
│   ├── api/               # 探针、元信息、模块路由聚合
│   ├── modules/           # 业务模块与 MODULES 注册表
│   └── worker.py          # Celery 最小引导
├── alembic/               # 迁移环境（首个迁移由 #5 生成）
├── scripts/               # 契约快照导出
└── tests/                 # 契约与骨架测试
```

## 新增一个业务模块

1. 建立 `app/modules/<name>/`，包含 `router.py`、`deps.py`、`service.py` 与导出 `MODULE` 的 `__init__.py`。
2. 在 `app/modules/__init__.py` 的 `MODULES` 里登记。
3. 如需模块级错误码，建立 `modules/<name>/errors.py` 并登记到 `docs/error-codes.md`。

`create_app` 不需要改动；`GET /api/v1/meta` 会立即反映注册结果，测试 `test_module_registry.py` 会校验一致性。

## 接口约定

响应信封、错误码、分页、命名与时间格式见 [docs/api-conventions.md](../docs/api-conventions.md)；
模块端点草案见 [docs/api-contract-draft.md](../docs/api-contract-draft.md)。
契约快照 `docs/api/openapi.json` 由 CI 校验，前端可据此生成类型。
