# EELab 后端

FastAPI 模块化单体基座。业务模块通过注册表挂载，接口契约由 `docs/` 下的规范文档约束。
本目录当前包含工程骨架、公共设施、#5 的数据模型基线（32 张表 + 可重放迁移）、#6 的认证会话与三类角色
权限矩阵（`auth_sessions`，共 33 张表），以及 #10 的评阅任务编排（两条 Celery 队列、行状态机、SSE 进度流、
中断恢复，无新表无迁移）；文件归 #8、AI 评阅实现归 #11–#15。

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
| 启动 Worker（#10） | `uv run celery -A app.worker:celery_app worker --loglevel=INFO -Q default,review -O fair`（`-Q` 要覆盖 `app.worker.CONSUMED_QUEUES`，`-O fair` 是行级限速生效的前提） |

## 目录

```text
backend/
├── app/
│   ├── main.py            # 应用工厂 create_app()
│   ├── core/              # 配置、日志、错误码、响应信封、中间件、权限原语
│   ├── db/                # 声明基类、引擎与会话
│   ├── api/               # 探针、元信息、模块路由聚合、鉴权依赖装配
│   ├── modules/           # 业务模块与 MODULES 注册表
│   └── worker.py          # Celery 引导：两条队列（default 编排 / review 行级评阅）与任务路由
├── alembic/               # 迁移环境与基线迁移（规则见 alembic/versions/README.md）
├── scripts/               # 契约快照导出
└── tests/                 # 契约、骨架、数据模型、认证鉴权、队列与进度测试
```

## 新增一个业务模块

1. 建立 `app/modules/<name>/`，包含 `router.py`、`deps.py`、`service.py` 与导出 `MODULE` 的 `__init__.py`。
2. 在 `app/modules/__init__.py` 的 `MODULES` 里登记。
3. 如需模块级错误码，建立 `modules/<name>/errors.py` 并登记到 `docs/error-codes.md`。
4. 如需新表，建立 `modules/<name>/models.py`，并在 `alembic/env.py` 补一行导入后重新生成迁移——漏导入的表现是"迁移跑成功但库里没有这张表"。

`create_app` 不需要改动；`GET /api/v1/meta` 会立即反映注册结果，测试 `test_module_registry.py` 会校验一致性。

鉴权也不用重新发明（#6 已就位）：新模块默认被注册表装配处注入的会话依赖保护，只有免登录可调的接口才把
`ModuleSpec.public` 置 `True`；角色限制写在路由的 `dependencies=[Depends(require_roles(...))]`，
"能看哪些班/哪些人"写在 service 的查询条件里，越界一律 403 而不是空列表。矩阵与 `details` 结构见
[docs/api-conventions.md](../docs/api-conventions.md) 第 8 节。

## 异步任务与进度（#10）

批量评阅走两条 Celery 队列：`default` 跑批次编排 `ai_review.run_job`，`review` 跑行级 `ai_review.review_item`
并按 `CELERY_REVIEW_RATE_LIMIT` 限速。批次与每份报告的状态都在 `ai_review_jobs` / `ai_review_job_items` 里，
SSE 进度流读的就是这张表，所以"连上就给当前值"、断线重连不会错过终局。

本地跑通完整链路最省事的是整套编排（`cd ../deploy && docker compose up -d`，Worker 已在里面）；想在宿主机上
单独调试阶段实现，只需 `docker compose up -d redis` 起 broker，再执行上面的 Worker 命令。
只跑 `uv run pytest` 不需要任何依赖——测试用三个接缝绕开 broker（见
[docs/backend-architecture.md](../docs/backend-architecture.md) 第 12 节）。

`modules/ai_review/steps.py::PIPELINE` 是评阅阶段的注册表，#11/#12 在这里挂实现；一个阶段都没注册时任务会
以 `AI_JOB_STEP_UNWIRED` 失败，而不是"成功但什么都没做"。接口形状与出帧规则见
[docs/api-conventions.md](../docs/api-conventions.md) 第 9 节。

## 接口约定

响应信封、错误码、分页、命名与时间格式见 [docs/api-conventions.md](../docs/api-conventions.md)；
模块端点草案见 [docs/api-contract-draft.md](../docs/api-contract-draft.md)。
契约快照 `docs/api/openapi.json` 由 CI 校验，前端可据此生成类型。
