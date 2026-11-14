# 后端架构与工程约定

对应 issue #4，技术选型来源见 [project-spec.md](project-spec.md) §四.1、§四.4、§四.7。
本文档描述“骨架长什么样、规则是什么、下游任务该改哪里”；接口层的字段级约定见 [api-conventions.md](api-conventions.md)。

## 1. 形态：模块化单体

一个 FastAPI 进程承载全部业务模块，模块之间通过进程内 service 接口协作，跨进程只有 Celery Worker 与 MySQL/Redis/对象存储。
拆分为独立服务的成本在本阶段没有收益，因此架构原则是**单体 + 明确模块边界**，边界规则写在代码与测试里，而不是只写在文档里。

## 2. 关键技术决策

| 项 | 决策 | 理由与被否方案 |
|---|---|---|
| Python | 3.12（`.python-version` 固定） | 3.14/3.13 尚未在团队环境验证；3.12 生态最稳 |
| 包管理 | `uv` + `pyproject.toml` + `uv.lock` | 锁文件保证开发与容器一致；否：裸 `requirements.txt` |
| 工程形态 | `[tool.uv] package = false` | 后端是应用不是库，不做打包发布 |
| ORM | SQLAlchemy 2 **同步** + PyMySQL | Web 侧以 CRUD 为主，耗时工作全部走 Celery；同步模式让 Celery、Alembic、脚本共用同一套会话，避免双套引擎。否：异步 ORM（需为 Worker 维护第二套会话，复杂度前置） |
| 迁移 | Alembic，URL 由应用配置注入 | 否：`alembic.ini` 里写死连接串（多人环境会漂移） |
| 并发处理 | Celery + Redis，**两条队列**：`default`（批次编排）与 `review`（行级评阅，按队列限速） | 规格既定。分开是因为瓶颈不同——评阅受模型供应商配额、编排只受数据库往返；混在一条队列里限速会一起拖慢。否：一条队列 + 任务优先级（Celery 的优先级在 Redis broker 上不可靠） |
| 进度反馈 | SSE **读库轮询**，不用 Redis pub/sub | 进度的真相本来就在 `ai_review_jobs` 行里，主流与"状态查询兜底"共用同一来源，不存在两套账；pub/sub 在客户端未连上时那一条永久丢失，规范本来就要求重连回查。代价是每连接每 tick 一次主键点查，几百个进度页对 MySQL 无感。否：Redis pub/sub（多一套账 + 需要额外补偿逻辑） |
| 任务投递语义 | at-least-once（`task_acks_late` + `task_reject_on_worker_lost` + `prefetch=1`） | 重复执行由"行状态机 + 条件 UPDATE 抢占"挡住，换来的是 Worker 被 OOM 杀掉后任务不丢。否：exactly-once（要引入分布式事务，收益不抵成本） |
| 文件上传路径 | 直传签名 PUT 为默认，小文件走代理，**模式由服务端按体积判定并随计划返回** | 大文件的字节一旦进 API 进程，内存、带宽和 100m 请求体上限一起变成瓶颈；直传把这些还给网关。前端不需要自己判断该走哪条：`POST /files/uploads` 的响应里带 `mode`，代理模式一次调用完事，直传模式才需要 PUT + complete。否：让前端选模式（选错的代价要用户承担，且校验口径会分叉） |
| S3 客户端 | 标准库自写 SigV4（path-style，`core/storage.py`） | 只需要签名 PUT/GET/HEAD 四件事，为它引入 boto3 会把整棵 AWS 依赖树装进镜像；签名规则已由 `deploy/scripts/s3_check.py` 在实机网关上验证过，实现同源并由手算向量锁在单元测试里。否：boto3（体积与维护成本换不到任何功能）；否：MinIO SDK（同样是一个只用到一角的客户端） |
| 配置 | `pydantic-settings` + `.env` | 12-factor；密钥用 `SecretStr` |
| 代码风格 | Ruff（lint + format，行宽 100）+ mypy | 否：Black + isort + flake8 三件套 |
| 测试 | pytest + FastAPI TestClient + `httpx2` | Starlette 已弃用旧 `httpx` 测试客户端 |
| 时间 | 全链路 UTC，ISO 8601 带 `Z` | 避免北京时间字符串入库 |
| 响应 | 统一信封 + 字符串错误码 | 见 api-conventions.md 第 3 节 |

## 3. 分层

```text
app/
├── main.py      应用工厂：装配配置、中间件、异常处理、探针、模块
├── core/        公共设施：config / logging / middleware / request_context / response / errors / security / queue / storage
├── db/          base（声明基类与命名规范）/ session（引擎、会话、就绪检查）
├── api/         deps（通用依赖）/ health（探针）/ v1（模块聚合与 meta）
├── modules/     registry + MODULES 注册表 + 各业务模块
└── worker.py    Celery 应用引导
```

依赖方向只允许自下而上：`modules → api/core/db`，`core` 与 `db` 不引用 `modules`。

#6 的鉴权装配正好压在这条线上，因此拆成两半：`core/security.py` 只放无 IO 的算法与判定
（口令散列、令牌摘要、`CurrentUser`、角色与范围检查），"令牌 → 身份"的查库装配放 `api/deps.py::get_current_user`。
它在函数内导入 `modules.auth.service`——模块顶层导入会连带执行 `app/modules/__init__.py`，
而注册表会导入各模块路由、路由又从这里取依赖，形成部分初始化循环。

#10 撞的是同一条线的另一半：`app.worker` 要从 `modules/ai_review/service.py` 取任务名（否则路由表与
service 里的名字会各自漂移），所以 `worker.py` 导入 `modules`；反过来 `AiReviewService` 要投递任务，
只能在**函数内**导入 `app.worker`。`core/queue.py` 则刻意只认 broker URL、不导入 `app.worker`，
让 `core` 保持对 `modules` 的零依赖。

## 4. 请求生命周期

1. `CORSMiddleware`（最外层）处理预检。
2. `RequestContextMiddleware` 取或生成 `X-Request-ID`，写入 `ContextVar`，包裹 `send` 回写响应头，结束时输出结构化访问日志。
3. 路由解析，按 `ModuleSpec.dependencies` 与路由参数解析依赖。#6 的会话依赖由装配处注入：
   `public=False` 的模块一律先过 `get_current_user`，越出角色矩阵时在 service 里变成 403。
4. `DbSession` 依赖提供 SQLAlchemy 会话。
5. service 执行业务，显式 `commit`。
6. 返回值经 `response_model` 校验并序列化为信封，`request_id` 由 `ContextVar` 自动填入。
7. 异常统一被 `core/errors.py` 的处理器转成错误信封；未处理异常记录堆栈但响应只回 `COMMON_INTERNAL_ERROR`。
8. 应用关闭时 `lifespan` 释放数据库连接池。

## 5. 模块注册与边界

模块以 `ModuleSpec(name, prefix, router, description, dependencies, public)` 描述，登记在 `app/modules/__init__.py::MODULES`，由 `app/api/v1/router.py` 遍历挂载。新增模块不改 `create_app`；`GET /api/v1/meta` 与 `tests/test_module_registry.py` 会立即反映注册结果。

`public=False`（默认）的模块由装配处统一注入 `get_current_user`，因此"忘记鉴权"在新模块里不可能发生；
只有 `auth` 标了 `public=True`，好让 `POST /auth/login` 免会话可调，它的 `logout`/`me` 自己声明身份依赖。
`tests/test_authz_matrix.py` 拿 OpenAPI 的路径清单逐个匿名回访，白名单之外的接口必须 401。

每个模块的固定文件：

| 文件 | 职责 |
|---|---|
| `__init__.py` | 导出 `MODULE` |
| `router.py` | 路由与请求/响应模型绑定，不写业务逻辑 |
| `deps.py` | `get_<name>_service` 等装配点 |
| `service.py` | 业务逻辑与事务边界 |
| `models.py` | SQLAlchemy 表模型（#5 建了七个业务模块的表，#6 追加 `auth_sessions`，#8 追加 `files`，#9 追加 `report_anomalies` 与导入批次/条目；新增模块的 models.py 必须同步导入 `alembic/env.py`） |
| `errors.py` | 模块私有错误码常量 |
| `tasks.py` | 模块私有 Celery 任务（#10 起） |

除这些固定文件外，模块可以按需要追加私有协作件，它们不构成新模块的模板要求：`schemas.py`（请求/响应模型，#6 起）、
#10 在 `ai_review` 里加的 `progress.py`（SSE 出帧）与 `steps.py`（评阅阶段注册表）、
#9 在 `reports` 里加的 `parsing.py`（按**来源**登记的解析器注册表，与 `steps.py` 同形状但键是 `ReportSource`——
在线报告的"解析"是校验编辑器写好的结构化正文，导入文件的"解析"是把二进制还原成结构，同一阶段名下两个实现会互相覆盖）。

边界规则（评审与实现都必须遵守）：

- 只允许导入其他模块的 `service` 公共接口，禁止导入对方的 `models`、`deps`、`router`。
- 模块不共享可变全局状态；共享的东西一律进 `core` 或 `db`。
- 耗时与跨进程协作走 Celery 任务名，不直接调用对方 `tasks` 内部函数。
- 目前靠目录约定 + 代码评审执行；若出现越界，再考虑引入 import-linter 契约（不提前上工具）。

## 6. 会话与事务

- `get_db()` 提供会话，异常回滚、请求结束关闭；**不做自动提交**。
- service 层决定事务边界：一次业务操作一个事务，成功即 `commit`，失败抛 `AppError` 由依赖回滚。
- Worker 与脚本使用 `session_scope()`，上下文退出时提交。
- 路由层不直接 `commit`，也不跨模块传递会话。

## 7. 配置与密钥

- 全部配置来自环境变量或 `.env`（`backend/.env.example` 是唯一模板，`.env` 不入库）。
- `Settings` 按前缀划分命名空间：`APP_`、`API_`、`CORS_`、`LOG_`、`DB_`、`REDIS_`/`CELERY_`/`SSE_`（#10 追加）、`AUTH_`（#6 追加）、`S3_`（#8 追加）、`REPORT_`（#9 追加）；#12 追加 `AI_`。
- 密钥字段用 `SecretStr`，禁止整体打印 `Settings`。
- `get_settings()` 带缓存；启动阶段校验环境相关约束，当前规则是**生产环境禁止通配 CORS**，违反即启动失败。
- `APP_ENV=prod` 关闭 `/docs` 与 `/redoc`，保留 `/api/v1/openapi.json`。

## 8. 日志

- 开发环境：`HH:MM:SS LEVEL [request_id] logger: message`。
- 其余环境与容器：JSON 单行，字段含 `timestamp`、`level`、`logger`、`message`、`request_id` 及附加字段。
- 访问日志由中间件输出（`method`、`path`、`status`、`duration_ms`、`client`），uvicorn 自带的 access logger 已关闭以免重复。
- 默认不记录请求体，报告内容、凭证、上传内容不得进日志。

## 9. 探针

| 接口 | 语义 |
|---|---|
| `GET /healthz` | 进程存活，不检查依赖，返回版本 |
| `GET /readyz` | 依赖就绪，检查 MySQL 与队列 broker 连通；任一项失败返回 503 与分项状态 |

检查项存放在 `app.state.readiness_checks`，由应用工厂登记 `{"db": check_database, "queue": check_broker}`，加检查项不改探针实现。探针不使用信封，便于负载均衡直接判状态码。

`core/queue.py::check_broker` 只做一次 `PING`（连接与读超时各 2 秒），broker 连不上时 `POST /ai-reviews/jobs` 必然失败，把实例摘出轮转是编排层该看到的信号。代价是**读路径本来不碰 Redis 也会被一起摘掉**——这个代价哪天不能接受时，做法是给探针分级（`/readyz` 与 `/readyz/deep`），而不是在这里悄悄跳过检查。

## 10. 异步任务与进度（#10 已实现）

一条评阅批次拆成两层任务，中间状态全部落库，因此任何一环挂掉都能从表里接着算：

```text
POST /ai-reviews/jobs  →  写 ai_review_jobs + 每份报告一行 ai_review_job_items  →  投递 ai_review.run_job
                                                                    │
                                                    run_job 扇出：每行一个 ai_review.review_item
                                                                    │
                                    行状态机 QUEUED → RUNNING → SUCCEEDED / FAILED（条件 UPDATE 抢占）
                                                                    │
                                    批次计数/进度/终局由行聚合得出；SSE 与状态查询读的都是这一行
```

| 位置 | 职责 |
|---|---|
| `worker.py` | Celery 引导、队列常量与 `task_routes`；**任务名从定义它的 `modules/<name>/service.py` 导入**（`ai_review` 两个、#9 的 `reports.process_submission` 一个、#17 的 `grades.export_grades` 一个），路由表与投递处不可能各写各的。导出复用 `default` 队列：它是数据库往返 + 一次渲染，不是模型配额瓶颈，不值得为它开第三条队列与改 `-Q` |
| `modules/ai_review/service.py` | 事务边界：受理（含幂等回放）、行抢占与收尾、批次聚合、快照、可见范围、恢复 |
| `modules/ai_review/tasks.py` | 任务体：只做"取这一行 → 跑流水线 → 写回"，异常按瞬时/永久/未知三类分流 |
| `modules/ai_review/steps.py` | 阶段注册表 `PIPELINE`（`MATERIAL_PARSE`→`EVIDENCE_EXTRACT`→`MODEL_CALL`→`SCORING`），#11/#12 在此挂实现 |
| `modules/ai_review/progress.py` | 纯函数出帧：读快照 → 判指纹 → 发 `progress`/`done`/`failed`/心跳；时钟与 sleep 是注入的测试接缝 |

五条约定评审时请重点看：

- **抢占靠条件 UPDATE**（`WHERE status IN ('QUEUED','FAILED') AND attempts < max`）而不是分布式锁。
  影响行数 0 就说明别人已在跑，直接放弃——at-least-once 的重复投递因此无害。
  Core 批量更新不会自动刷 `updated_at`，语句里必须显式带上，并用 `synchronize_session=False` 关掉 ORM 同步。
- **限速按队列**。行级任务 `ai_review.review_item` 带 `rate_limit=<CELERY_REVIEW_RATE_LIMIT>`（默认 `30/m`），
  而它只路由到 `review` 队列，效果就是"评阅限速、编排不限速"；Celery 只在 `-O fair` 下才让每任务限速生效，
  所以 compose 的 worker 命令写死 `-Q default,review -O fair`；`tests/test_task_queue.py` 拿 `yaml` 读回 compose，
  比对 `-Q` 与 `CONSUMED_QUEUES`、`TASK_QUEUES` 的取值，配置漂移在 CI 就断。
- **阶段注册表允许部分注册**：没挂上的阶段跳过，一份都没挂上则整批失败（`AI_JOB_STEP_UNWIRED`）。
  这样 #11/#12 可以逐个阶段接入，同时"忘了挂"不会表现成"评阅成功但什么都没做"。
  阶段重复注册当场抛 `RuntimeError`——静默覆盖会让线上跑的是谁实现无从追查。
- **恢复只碰确实没人管的行**：`RUNNING` 且超过 `CELERY_ITEM_STALE_AFTER_S` 判为卡死，退回 `QUEUED` 但**保留 `attempts`**
  （否则一批死循环的报告会永远重试下去），再与 `QUEUED`、预算内的 `FAILED` 一起重新投递；已在跑、已成功、预算耗尽的行不动。
- **#9 的报告解析复用同一套抢占形状，但一个状态推进一个短事务**（`modules/reports/tasks.py`）：领取与写回同样是条件
  `UPDATE`，解析器却跑在会话之外——#11 的文件解析要访问对象存储、耗时以秒计，把这段留在事务里，连接池会在高峰期被 Worker 占满。
  退避重投前必须**先把行退回 `SUBMITTED` 再 `self.retry`**：顺序反过来，重投落在别的 Worker 上时那行还是 `PARSING`，
  领取条件把它挡在外面，这份报告就永远解析不完。未预期异常不重投（只会撞在领取条件上空转），改为停在 `AWAITING_REVIEW`
  并留一条 `OPEN` 异常行——失败因此看得见，教师点"重新解析"即可重跑。任务参数只有 `report_id`：
  要解析哪一版写在行上的 `submitted_version` 里，把版本号塞进消息等于造出第二个真相，队列积压时它会先过期。

## 11. 部署

`deploy/` 提供一键拉起的开发编排（issue #18 · P0 收口）：MySQL 8.4、Redis 7、SeaweedFS 对象存储、一次性 `migrate` 任务、`api`、`worker`、Nginx 网关。

- `backend/Dockerfile`：uv 分层构建、非 root 用户、`uvicorn app.main:app`，被 `migrate`/`api`/`worker` 三个服务复用。
- 环境分离：`deploy/.env`（不入库）承载凭据与应用配置键，`docker-compose.yml` 为开发层（源码挂载 + `--reload`，依赖端口只绑 `127.0.0.1`），`docker-compose.prod.yml` 只描述差异（不挂载、多 worker、端口不发布、`APP_ENV=prod` + `LOG_JSON=true`）。
- 容器内的 `DATABASE_URL`/`REDIS_URL`/`CELERY_*`/`S3_ENDPOINT` 由 compose 按服务名注入，`.env` 不写主机地址；编排注入的键与 `Settings` 字段的对应关系由 `tests/test_deploy_compose.py` 校验。
- `migrate` 以一次性任务先行，`api`/`worker` 通过 `service_completed_successfully` 等待，保证库结构与镜像一致。
- `worker` 的启动命令是 `celery -A app.worker:celery_app worker -Q default,review -O fair`：`-Q` 必须覆盖 `app.worker.CONSUMED_QUEUES`，漏掉 `review` 的话行级任务会永远排队；`-O fair` 是每任务限速生效的前提。
- 应用不感知 Nginx 路径改写，接口一律从 `/api/v1` 起；Nginx 只做反代与静态占位页。
  SSE 有专用 location（`deploy/nginx.conf`）显式 `proxy_buffering off`，读超时按心跳留 8 倍余量：
  实测同一后端在不走该 location 时两帧会被攒到响应结束才下发，进度页因此会卡住不动。
- 对象存储走 `storage`（SeaweedFS 4.53 的 S3 网关，单容器 all-in-one，只暴露 8333）。凭据在容器启动时由 `.env` 渲染进卷内 `s3.json`，仓库不留字面量。
  #8 把网关地址拆成两个键：`S3_ENDPOINT` 是容器内够得着的地址（API 读写对象走它），`S3_PUBLIC_ENDPOINT` 是浏览器够得着的地址
  （只用来生成直传/下载签名地址）。分成两个是因为 **SigV4 把 host 算进签名**，浏览器实际访问的 host 必须与签名时的 host 一致，
  填错的症状是签出来的地址一律 403。compose 给的默认值是网关发布到宿主机的 `http://127.0.0.1:8333`，浏览器够得着，
  网关又回显 `Origin`（实测 preflight 与签名 PUT/GET 响应都带 `Access-Control-Allow-Origin`），所以开发环境直传是真能用的；
  留空 `S3_PUBLIC_ENDPOINT` 会让 `Settings.s3_browser_endpoint` 回落到 `S3_ENDPOINT`，在容器里就变成浏览器解析不到的服务名。
  桶名、上传与预签名策略已在 `docs/api-conventions.md` 第 10 节定稿，网关侧的实测契约见 `deploy/README.md` 对象存储一节。
- 备份恢复：`scripts/backup.sh` 出 MySQL 逻辑备份 + 存储卷快照 + 校验和，`scripts/restore.sh` 按校验和→MySQL→存储卷的顺序回灌；`scripts/s3_check.py` 用标准库 SigV4 做签名往返与匿名拒绝自检——`app/core/storage.py` 的签名实现与它同源，#8 直接复用了这份实测结论而没有引入 boto3。Redis 与表结构不入备份（前者重放、后者 `alembic upgrade head`）。
- 规模基线：`scripts/loadtest.py`（标准库）固定并发/时长口径并输出 RPS 与 p50/p95/p99，当前基线与限制条件记录在 `deploy/README.md`；业务端点落地后需重跑才能支撑「几百~两千用户」的验收。
- 尚未落地：镜像仓库与版本签名、部署环境的密钥注入方式（随首个可发布环境定稿）。
  上传体积口径由 #8 定稿为两根旋钮：`S3_PROXY_MAX_BYTES`（代理上传的内存上限，超过即改判直传）与 `S3_MAX_UPLOAD_BYTES`（单文件硬上限，`413`）。
  桶侧不配公开读策略，也不需要生命周期规则——所有读取都要签名，匿名请求按验收要求必须被拒。
  注意直传的字节不进 API 容器，`nginx.conf` 的 `client_max_body_size 100m` 管不到它；哪天把 `S3_PUBLIC_ENDPOINT` 指向网关或 CDN，那边的请求体上限要一起核对。

## 12. 测试与 CI

`backend/tests/` 覆盖：探针、元信息与模块注册、成功与分页信封、四类错误契约、`request_id` 链路、OpenAPI 快照、配置校验，#5 的 `test_data_models.py`（元数据不变量）与 `test_migrations.py`（迁移重放），#6 的 `test_auth_api.py`（会话生命周期与口令原语）、`test_authz_matrix.py`（三类角色的越权拦截）、`test_users_api.py`（建档改档与留痕），#10 的 `test_review_pipeline.py`（受理、行状态机、聚合与恢复）、`test_task_queue.py`（任务体与 compose 队列漂移）、`test_progress_stream.py`（出帧规则、心跳与超时）、`test_ai_review_jobs_api.py`（四个端点的信封、权限与 SSE 响应头），以及 #8 的 `test_file_storage.py`（SigV4 签名逐字节对照手算向量、TTL 收敛、查询串排序、对象键拒绝、网关故障分类）与 `test_files_api.py`（两种上传策略、PENDING→READY、跨角色可见性矩阵），还有 #9 的 `test_report_state_machine.py`（八值业务边逐状态点名、版本事实、异常标记叠加）、`test_report_parse.py`（按来源登记的接缝、内置结构校验、任务侧的领取与重投顺序）、`test_report_import.py`（整批拒与逐条拒的分界、历史时间戳、批次回放）与 `test_reports_api.py`（十八个端点的信封、角色与归属矩阵、`429` 的 `Retry-After`、静态路径不被 `/{report_id}` 吞）。除迁移重放外均不依赖 MySQL/Redis/S3，可在任意开发机与 CI 秒级执行。

`conftest.py` 的 `db_client` 用 SQLite 内存库顶掉 `get_db`（`StaticPool` 保连接、`@compiles(BigInteger, "sqlite")`
让自增主键成立），#6 之后三个夹具负责组装身份：`make_user(role)`、`make_class(students=, teachers=)`、
`bearer(user, ttl_seconds=)`。#7/#8/#9/#10/#16 直接复用它们写鉴权用例，不必各自重跑登录；
`bearer` 绕过口令校验直接签发会话，是因为真实 PBKDF2 每次 60 万轮，只有口令用例才付这个耗时。
真正的 DDL、外键与索引仍只由 `test_migrations.py` 在 MySQL 上校验，SQLite 不承担这部分事实。

#10 的用例同样不起 broker，靠三个接缝：`sent_tasks` 夹具把 `AiReviewService._send` 换成记录器（断言"投了什么任务"，
不真发）；`get_progress_reader` 是可覆盖的依赖，进度流因此能在测试里喂假快照；`tasks.session_scope` 被 monkeypatch
成夹具会话，任务体用 `task.run.__func__(fake_self, ...)` 直接调用，绕开 Celery 的取任务与序列化。
时钟与 sleep 从 `stream_progress` 参数注入，心跳和 30 分钟超时是断言出来的，不是等出来的。

#8 的用例同样不碰真网关：`FakeStorage` 实现 `core/storage.py::StorageClient` 协议的四个方法，靠 `get_storage`
依赖覆盖注入，于是可见性、状态机、大小核对都在进程内断言，`head_overrides` 与 `gateway_down` 用来摆出"网关说的大小
与声明不符""网关 503"这两种线上一定会出现的形状。签名正确性不能靠假件证明，所以 `test_file_storage.py` 把冻结时钟
下的 canonical request 手工算成期望签名再逐字符比对——这条线在 CI 里跑，等价于把 `deploy/scripts/s3_check.py`
的实机结论钉成了单元测试；实机验证（真实 PUT/GET/HEAD + 匿名拒绝）改完签名代码后仍要重跑一次。

`test_data_models.py` 只读 `Base.metadata`，拦住标识符超 MySQL 64 字符上限、JSON 列越出白名单、枚举值不是大写蛇形、外键缺 `ondelete`/`onupdate`；它还会读 `alembic/env.py` 源码，确认每个 `modules/*/models.py` 都被导入（漏导入的表现是"迁移成功但库里没有这张表"），并逐位比对 #9 迁移里手写的 `reports.status` 词表与模型声明顺序——SQLite 把 ENUM 存成 VARCHAR，库检不出错位。

`test_migrations.py` 需要 `MIGRATION_TEST_URL` 指向一个可丢弃的空 schema，未设置时整体跳过——本地开发库 `eelab` 因此不会被降级。它跑 `upgrade head → check 无漂移 → downgrade base → upgrade head`，并从 DDL 反查外键与索引数量，同时校验双向 `--sql` 渲染。

CI（`.github/workflows/backend.yml`）：`ruff format --check` → `ruff check` → `mypy app` → `pytest` → `export_openapi.py --check`；作业挂了 MySQL 8.4 service 容器并设置 `MIGRATION_TEST_URL`，所以迁移重放与漂移校验在 CI 是默认执行的。`alembic/` 不进 ruff 与 mypy 目标范围（autogenerate 的行普遍超 100 字符，格式化只会把每次生成的 diff 变成排版噪声），详见 [data-model.md](data-model.md) 第 6 节。

CI（`.github/workflows/deploy.yml`）：`docker compose config` 校验开发层与生产覆盖层、`nginx -t` 校验网关配置、构建后端镜像并 `import app.main`、`sh -n`/`py_compile` 校验运维脚本、确认 `deploy/.env` 未被提交。

## 13. 下游任务的改动位置

| 任务 | 需要动的地方 |
|---|---|
| #5 数据模型 | 已交付基线：`modules/*/models.py`、`app/db/{base,types,audit}.py`、`alembic/env.py` 导入模型、`alembic/versions/429fe21c8dba_core_tables.py`；读表入口见 [data-model.md](data-model.md) |
| #6 认证权限 | 已交付：`core/security.py`（原语与判定）、`modules/auth`（会话与身份）、`api/deps.py`（`get_current_user`/`require_roles` 装配点）、`modules/users`（建档、名单范围、角色变更留痕）、`alembic/versions/ff262f8ea87f_auth_sessions.py`；矩阵与 `details` 结构见 [api-conventions.md](api-conventions.md) 第 8 节、[error-codes.md](error-codes.md) |
| #7/#9/#16/#20 等业务接口 | 鉴权不需要重新发明：注册表默认注入会话依赖，路由级用 `require_roles(...)`，数据级把 `actor.class_ids`/`actor.course_ids` 放进 WHERE，越界返回 403 而不是空列表 |
| #8 文件服务 | 已交付：`core/storage.py`（标准库 SigV4：`put`/`head`/`presign_put`/`presign_get`，`StorageClient` 协议是测试接缝）、`modules/files/{service,router,schemas,models,errors,deps}.py`、`core/config.py` 的 `S3_` 字段、`alembic/versions/235951d8cbb9_files.py`、`deploy/docker-compose.yml` 的双端点注入；策略与错误码见 [api-conventions.md](api-conventions.md) 第 10 节、[error-codes.md](error-codes.md)。**下游不要自己拼签名地址**：业务模块要落文件就存 `file_id`，读取判定调 `FileService.readable(actor, file_id)`，取用地址只经 `signed_link` |
| #9 报告提交与版本 | 已交付：`modules/reports/{service,router,schemas,models,errors,tasks}.py` 与 `parsing.py`（按**来源**登记的解析接缝）、`core/config.py` 的 `REPORT_` 字段、`worker.py` 的 `TASK_PROCESS_SUBMISSION → default`、`alembic/versions/b7e91f4d2a6c_report_submission.py`；状态机/幂等/限流/导入两层闸门见 [api-conventions.md](api-conventions.md) 第 13 节，十三个错误码见 [error-codes.md](error-codes.md)。**#11 只需登记解析器**：`@register(ReportSource.IMPORTED)` 里读 `report_versions.file_id` 并把结构回填进 `content`，不改状态机也不往 `status` 加值（异常是 `report_anomalies` 上的标记）；重试预算复用 `CELERY_MAX_RETRIES`/`CELERY_RETRY_BACKOFF_S`/`CELERY_RETRY_MAX_BACKOFF_S` |
| #10 异步与进度 | 已交付：`worker.py`（两条队列与 `task_routes`）、`core/queue.py`（broker 就绪检查）、`modules/ai_review/{service,tasks,steps,progress,router,schemas,errors}.py`、`deploy/nginx.conf` 的 SSE location、`deploy/docker-compose.yml` 的 worker 命令；契约见 [api-conventions.md](api-conventions.md) 第 9 节。**没有新表，因此没有迁移**——批次与行由 #5 建好 |
| #11 文档解析与 OCR 管道 | 已交付：`core/storage.py::get`、`core/doc_parser.py`（Docling/PyMuPDF/PaddleOCR 懒加载适配器与标准库保底提取 + 归一化 `NormalizedBBox`）、`core/config.py` 的 `PARSING_` 字段、`modules/reports/imported_parser.py`（`@register(ReportSource.IMPORTED)` + 回填 `report_versions.content`）、`modules/reports/parsing.py::section_plain_text`、`modules/ai_review/parsing_steps.py`（已注册 `MATERIAL_PARSE` 与 `EVIDENCE_EXTRACT`，产出供 #13/#14 消费的进程内解析产物缓存）。#12/#13/#14 只需续接 `MODEL_CALL` 与 `SCORING` 阶段 |
| #12 AI 适配层 | `core/config.py` 的 `AI_` 字段、新增适配层包、调用日志与成本记录 |
| #18 部署 | 已就位：`deploy/` 编排与环境分层、SeaweedFS 存储、`scripts/` 备份恢复与规模基线；镜像仓库与密钥注入随首个可发布环境定稿 |
| #19 前端骨架 | 只消费 `docs/api/openapi.json` 与规范文档，不改后端 |
| #32 进度展示 | 前端接入契约就是 [api-conventions.md](api-conventions.md) 第 9 节：以 `done`/`failed` 事件名收流、`data.message` 直接显示、断线重连不需要先查状态（首帧即当前状态） |
