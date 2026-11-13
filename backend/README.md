# EELab 后端

FastAPI 模块化单体基座。业务模块通过注册表挂载，接口契约由 `docs/` 下的规范文档约束。
本目录当前包含工程骨架、公共设施与 #5 的数据模型基线（32 张表 + 可重放迁移）；认证归 #6、文件归 #8、队列归 #10、AI 归 #12。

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
| 数据库迁移 | `uv run alembic upgrade head` |
| 生成迁移 | `uv run alembic revision --autogenerate -m "..."`（规则见 `alembic/versions/README.md`） |
| 校验模型与库无漂移 | `uv run alembic check` |
| 迁移重放校验 | `MIGRATION_TEST_URL=<可丢弃空库> uv run pytest tests/test_migrations.py`（未设置时跳过） |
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
├── alembic/               # 迁移环境与基线迁移（规则见 alembic/versions/README.md）
├── scripts/               # 契约快照导出
└── tests/                 # 契约、骨架与数据模型测试
```

## 新增一个业务模块

1. 建立 `app/modules/<name>/`，包含 `router.py`、`deps.py`、`service.py` 与导出 `MODULE` 的 `__init__.py`。
2. 在 `app/modules/__init__.py` 的 `MODULES` 里登记。
3. 如需模块级错误码，建立 `modules/<name>/errors.py` 并登记到 `docs/error-codes.md`。
4. 如需新表，建立 `modules/<name>/models.py`，并在 `alembic/env.py` 补一行导入后重新生成迁移——漏导入的表现是"迁移跑成功但库里没有这张表"。

`create_app` 不需要改动；`GET /api/v1/meta` 会立即反映注册结果，测试 `test_module_registry.py` 会校验一致性。

## 接口约定

响应信封、错误码、分页、命名与时间格式见 [docs/api-conventions.md](../docs/api-conventions.md)；
模块端点草案见 [docs/api-contract-draft.md](../docs/api-contract-draft.md)。
契约快照 `docs/api/openapi.json` 由 CI 校验，前端可据此生成类型。
