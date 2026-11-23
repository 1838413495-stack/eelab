# EELab 后端

FastAPI 模块化单体基座。业务模块通过注册表挂载，接口契约由 `docs/` 下的规范文档约束。
当前十个模块全量挂载（auth、users、teaching、experiments、reports、ai_review、review、grades、files、audit），
43 张表随 #5 基线、#6 认证、#8 文件服务与后续业务迁移逐批生长，现值以 `GET /api/v1/meta` 与
`alembic heads` 为准。AI 评阅管线已接通多模态适配层（无供应商密钥时任务显式失败为
`AI_PROVIDER_UNAVAILABLE`，不会"成功但什么都没做"）；真实供应商端到端联调归 issue #72。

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
│   ├── core/              # 配置、日志、错误码、响应信封、中间件、权限原语、S3 签名客户端
│   ├── db/                # 声明基类、引擎与会话
│   ├── api/               # 探针、元信息、模块路由聚合、鉴权依赖装配
│   ├── modules/           # 业务模块与 MODULES 注册表
│   └── worker.py          # Celery 引导：两条队列（default 编排 / review 行级评阅）与任务路由
├── alembic/               # 迁移环境与基线迁移（规则见 alembic/versions/README.md）
├── scripts/               # 契约快照导出
└── tests/                 # 契约、骨架、数据模型、认证鉴权、文件存储、队列与进度测试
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

`modules/ai_review/steps.py::PIPELINE` 是评阅阶段的注册表，#11/#12 的实现已挂在多模态适配层上
（`app/core/ai_providers.py::build_provider`）；一个阶段都没注册时任务会以 `AI_JOB_STEP_UNWIRED`
失败，而不是"成功但什么都没做"。接口形状与出帧规则见
[docs/api-conventions.md](../docs/api-conventions.md) 第 9 节。

## 文件上传与对象存储（#8）

`modules/files` 是横切模块（注册在业务模块之后），只做"元数据 + 权限 + 签名地址"，字节直接进 SeaweedFS 的
S3 网关，库里不留 BLOB。前端只需要三个动作：

1. `POST /api/v1/files/uploads`（声明 `name`/`content_type`/`size_bytes`/`category`/`visibility`）→ 返回一个计划，
   `mode` 由服务端按体积判定：`0 < size_bytes <= S3_PROXY_MAX_BYTES` 给 `PROXY`，否则给 `DIRECT`。
2. `PROXY` 就 `PUT /api/v1/files/uploads/{file_id}` 带上字节，一次调用完成；`DIRECT` 就照计划里的 `url` 与
   `headers` 发 `PUT`（**Content-Type 必须逐字一致，否则签名不通过**），再 `POST .../complete` 让服务端用 HEAD
   核对真实大小。`upload_id` 与 `file_id` 是同一个 ID。
3. 取用走 `GET /files/{file_id}/download-url` 或 `/preview-url`：前者强制 `attachment`，后者只对浏览器能自己渲染的
   类型开放（PDF/PNG/JPEG/WebP/GIF，**SVG 不在内**——内联渲染时它是可带脚本的文档），签名地址带
   `Content-Disposition`，展示名因此与对象键无关。

可见范围三档（`PRIVATE`/`CLASS`/`PUBLIC`）由 `FileService.readable` 判定，越界一律 403 `AUTH_FORBIDDEN` 而不是 404；
写侧只有上传者与管理员。对象键是 `uploads/<类别>/<年-月>/<随机 UUID>.<扩展名>`，不含任何业务 ID——签名地址会把键
暴露在浏览器地址栏里。类别上限（课件 200 / 报告 80 / 图片 20 / 导出 50 MiB）写在 `service.py::CATEGORY_POLICY`，
是产品规则不是环境差异；`S3_MAX_UPLOAD_BYTES` 只是运维可以随时收紧的总闸，与类别上限取小者生效。

本地跑通直传：`docker compose up -d storage`（网关在 8333，`S3_PUBLIC_ENDPOINT` 的默认值已是浏览器可达的
`http://127.0.0.1:8333`），`python3 ../deploy/scripts/s3_check.py` 自检签名往返与匿名拒绝。
`uv run pytest` 不需要起网关：`test_files_api.py` 用 `FakeStorage` 覆盖 `get_storage`，
`test_file_storage.py` 把手算的 canonical request 当作期望签名来锁住签名代码本身（详见
[docs/backend-architecture.md](../docs/backend-architecture.md) 第 12 节）。契约见
[docs/api-conventions.md](../docs/api-conventions.md) 第 10 节，错误码见 [docs/error-codes.md](../docs/error-codes.md)。

## 接口约定

响应信封、错误码、分页、命名与时间格式见 [docs/api-conventions.md](../docs/api-conventions.md)；
模块端点草案见 [docs/api-contract-draft.md](../docs/api-contract-draft.md)。
契约快照 `docs/api/openapi.json` 由 CI 校验，前端可据此生成类型。
