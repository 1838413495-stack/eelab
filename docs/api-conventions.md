# 接口规范（REST API v1）

**状态**：v1.0 基线，由 issue #4 交付，供 #19 前端与 #12 AI 线评审后冻结。
**适用范围**：`backend/` 全部 HTTP 接口，以及前端 API 客户端、AI 服务与后端的调用约定。
**变更规则**：任何会破坏已发布契约的修改（字段改名、信封结构调整、状态码语义变化）必须先更新本文档并经过评审，再改代码。

---

## 1. 版本与前缀

| 项 | 约定 |
|---|---|
| 版本位置 | URL 前缀，当前为 `/api/v1` |
| 探针位置 | 根路径 `/healthz`、`/readyz`，不带版本前缀 |
| OpenAPI | `/api/v1/openapi.json` |
| 交互式文档 | `/docs`、`/redoc`，`APP_ENV=prod` 时关闭 |
| 破坏性变更 | 引入 `/api/v2` 并保留 v1 过渡期，不在 v1 内改名 |

## 2. 通用请求头

| 头 | 要求 |
|---|---|
| `Content-Type: application/json` | 除文件上传与流式接口外必填 |
| `Authorization: Bearer <token>` | 需要身份的接口必填（实现归 #6，本规范冻结传输方式） |
| `X-Request-ID` | 可选。客户端可传入链路 ID；缺省时服务端生成 UUID4 hex 并在响应头回写 |
| `Idempotency-Key` | 提交、批量导入、导出等重复执行有副作用的接口使用；#10 的批量评阅已按第 9 节落地，#9、#17 沿用同一口径 |

## 3. 响应信封

所有 JSON 业务响应使用同一信封：

```json
{
  "code": "OK",
  "message": "success",
  "data": { "id": 12, "title": "模拟电子技术实验一" },
  "request_id": "6f1c0f9e8a2b4c7d0a1b2c3d4e5f6071"
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `code` | string | 业务结果码。成功固定为 `OK`；失败见第 4 节。**前端逻辑只允许分支于 `code`，不得解析 `message`** |
| `message` | string | 面向人类的中文提示，非稳定契约，可随文案调整 |
| `data` | object \| array \| scalar \| null | 业务数据；无数据时为 `null` |
| `request_id` | string | 与响应头 `X-Request-ID` 一致，用于排障关联 |

错误响应额外带 `details`：

```json
{
  "code": "COMMON_VALIDATION_ERROR",
  "message": "请求参数校验失败",
  "data": null,
  "details": {
    "fields": [
      { "field": "query.page_size", "message": "Input should be less than or equal to 100", "type": "less_than_equal" }
    ]
  },
  "request_id": "6f1c0f9e8a2b4c7d0a1b2c3d4e5f6071"
}
```

`details` 结构由具体 `code` 定义并写入 `docs/error-codes.md`；无补充信息时为 `null`。
校验类错误的 `details.fields[].field` 使用 `body.xxx` / `query.xxx` / `path.xxx` 定位。

### 信封例外

以下三类接口不套信封，必须在契约文档中显式声明：

1. `204 No Content`（删除成功、无响应体）
2. 文件与二进制流下载（`Content-Type` 为实际媒体类型，附 `Content-Disposition`）
3. SSE 事件流（`text/event-stream`，见第 9 节）

## 4. HTTP 状态码语义

| 状态码 | 含义 | 典型 `code` |
|---|---|---|
| 200 | 成功读取或同步处理成功 | `OK` |
| 201 | 资源创建成功，`data` 返回新资源 | `OK` |
| 202 | 已受理为异步任务，`data` 返回任务标识 | `OK` |
| 204 | 操作成功且无返回体 | 无响应体 |
| 400 | 业务规则不满足（状态机、参数逻辑） | 模块业务码 |
| 401 | 未认证或会话失效 | `AUTH_UNAUTHORIZED`、`AUTH_SESSION_EXPIRED` |
| 403 | 已认证但无权限，或数据不在可见范围 | `AUTH_FORBIDDEN` |
| 404 | 资源不存在 | `COMMON_NOT_FOUND` |
| 409 | 与当前状态冲突（重复提交、并发修改） | 模块业务码 |
| 422 | 请求结构/字段校验失败 | `COMMON_VALIDATION_ERROR` |
| 429 | 触发限流 | `COMMON_RATE_LIMITED` |
| 500 | 未处理异常，响应不含堆栈 | `COMMON_INTERNAL_ERROR` |
| 503 | 就绪检查失败或依赖不可用 | `COMMON_SERVICE_UNAVAILABLE` |

`401` 响应必须带 `WWW-Authenticate: Bearer`。

## 5. 命名规范

| 对象 | 规则 | 示例 |
|---|---|---|
| 路径 | 小写 + 连字符，资源用复数，嵌套不超过两层 | `/api/v1/ai-reviews/jobs/{job_id}/events` |
| JSON 字段 | `snake_case`，与 Pydantic 模型和数据库列同名，**不做 camelCase 转换** | `page_size`、`updated_at` |
| 查询参数 | `snake_case` | `?page=1&page_size=20` |
| 枚举值 | 大写蛇形字符串 | `SUBMITTED`、`NEEDS_REVIEW` |
| 错误码 | `域_原因`，大写蛇形 | `REPORT_STATE_INVALID` |
| ID | `int64`，JSON number；客户端不得假设其连续或有序 | `"id": 1024` |
| 时间 | ISO 8601 UTC，带 `Z`，毫秒精度 | `2026-11-13T13:44:17.000Z` |
| 日期 | `YYYY-MM-DD` | `2026-11-13` |
| 金额/分数 | JSON number；分数保留两位小数 | `87.50` |

时间为 `null` 表示“尚未发生”，不用于表示权限不可见。字段缺省即 `null`，不省略键。

## 6. 方法语义

| 场景 | 约定 |
|---|---|
| 列表 | `GET` + 分页参数；不允许用 `POST` 查询 |
| 详情 | `GET /{id}` |
| 创建 | `POST`，返回 `201` |
| 全量更新 | `PUT /{id}`，请求体为完整可写字段集 |
| 部分更新 | `PATCH /{id}`，只传变更字段；`null` 表示清空可空字段 |
| 删除 | `DELETE /{id}`，成功返回 `204` |
| 状态动作 | 子资源表达，不用动词路径：`POST /reports/{id}/submit`、`POST /experiments/{id}/publish` |
| 异步受理 | `POST` 返回 `202` + 任务资源，进度走第 9 节 |

## 7. 分页、排序与过滤

请求：

| 参数 | 默认 | 约束 |
|---|---|---|
| `page` | 1 | `>= 1` |
| `page_size` | 20 | `1..100` |
| `sort` | 各接口默认 | 逗号分隔，前缀 `-` 表示降序，字段必须在该接口白名单内 |

```http
GET /api/v1/reports?task_id=3&page=2&page_size=20&sort=-submitted_at
```

响应 `data`：

```json
{
  "items": [{ "id": 18, "status": "SUBMITTED" }],
  "total": 137,
  "page": 2,
  "page_size": 20
}
```

`total` 为过滤后的总条数。越界页码返回空 `items` 而非报错。超过 `page_size` 上限返回 `COMMON_VALIDATION_ERROR`。

## 8. 认证与权限（#6 已实现）

- 传输固定为 `Authorization: Bearer <token>`。令牌是不透明随机串，库里只存 `sha256` 摘要
  （`auth_sessions.token_hash`），整表被读走也不能重放会话；改 Cookie 会话需同时补 CSRF 约定。
- 有效期由 `AUTH_SESSION_TTL_S` 控制（默认 12 小时），**没有刷新令牌**：角色与可见范围每次请求现算，
  因此登出、改角色、停账号都在下一个请求即刻生效，不存在"带着旧权限的会话"。
- 401 一律带 `WWW-Authenticate: Bearer`，三类原因用 `code` 区分：`AUTH_UNAUTHORIZED`（缺失或无效令牌）、
  `AUTH_INVALID_CREDENTIALS`（口令不对）、`AUTH_SESSION_EXPIRED`（已吊销或过期，需重新登录）。
- 权限判定在接口层完成：数据不可见返回 `403 AUTH_FORBIDDEN`，不返回"空成功"；
  凭证正确但账号停用返回 `403 USER_DISABLED`。口令至少 8 位，散列为 PBKDF2-HMAC-SHA256（60 万轮）。
- 角色矩阵。会话依赖由模块注册表装配处统一注入（`public=True` 的 `auth` 模块自己声明），
  业务模块漏写依赖也会被兜住；`tests/test_authz_matrix.py` 按 OpenAPI 路径清单回归这条不变量。

| 接口 | STUDENT | TEACHER | ADMIN |
|---|---|---|---|
| `POST /auth/login` / `POST /auth/logout` / `GET /auth/me` | ✓ | ✓ | ✓ |
| `GET /users` 班内名单 | ✗ `AUTH_FORBIDDEN` | ✓ 仅本人任教班级的成员 + 自己 | ✓ 全部 |
| `GET /users/{user_id}` 档案 | 仅本人 | ✓ 本班成员 | ✓ 全部 |
| `POST /users` / `PATCH /users/{id}` / `PATCH /users/{id}/role` | ✗ | ✗ | ✓ |

- 课程与教学班维度隔离：`GET /auth/me` 的 `class_ids`、`course_ids` 是前端路由守卫与按钮级控制的数据源；
  `ADMIN` 返回空数组表示"不限范围"，避免把几千个班 ID 塞进每次响应。
- 改角色与启停账号必须留痕：业务事实进 `user_role_changes`，审计流水进 `operation_logs`
  （`user.create` / `user.update` / `user.role_change`，含 `request_id`）。
- 权限矩阵变更需同步更新本节、`docs/error-codes.md` 与 #20 的路由守卫清单。

## 9. 异步任务与进度（#10 已实现）

四个端点都在默认会话保护之上再加角色守卫 `TEACHER`/`ADMIN`；学生调用得到
`403 AUTH_FORBIDDEN`，`details` 为 `{"role": "STUDENT", "required": ["TEACHER", "ADMIN"]}`。

| 方法与路径 | 语义 | 成功码 |
|---|---|---|
| `POST /api/v1/ai-reviews/jobs` | 受理一批报告的评阅：落库 + 投递编排任务，不等任何一份算完 | 202 |
| `GET /api/v1/ai-reviews/jobs/{job_id}` | 状态快照，轮询兜底与断线重连都走这里 | 200 |
| `GET /api/v1/ai-reviews/jobs/{job_id}/events` | SSE 进度流，不套信封（第 3 节例外 3） | 200 |
| `POST /api/v1/ai-reviews/jobs/{job_id}/resume` | 中断恢复：只重放确实没人管了的行 | 202 |

- **任务标识是 `data.id`**，不是草案里的 `job_id`：任务本身就是标准资源，ID 沿用第 5 节的 `ID` 约定，
  前端不需要为它记一条特例。`resume` 的 `data.job_id` 是"对哪个 ID 做了操作"的回显，与 `id` 不同义。
- 受理入参只有 `report_ids`（1..500）与可选 `rubric_version_id`；**没有 `experiment_id`**——
  实验任务由报告反推并要求全体一致，否则会出现没有归属、量规与成本都无法解释的批次。
- `Idempotency-Key` 的口径是"**这个键代表这次动作**，不代表这批报告"：同一发起者 + 同一键直接返回
  已有任务，即使请求体不同；不同发起者用同一个键得到 `409 AI_JOB_IDEMPOTENCY_CONFLICT`。
- 进度取整为 `progress = done * 100 // total`（`done` 是已结束的份数，`done == total` 时为 100）：
  整数百分比向下取整，进度条宁可少报也不要在还没算完时先报 100，因此它不会倒退。
- `status` 取 `QUEUED`/`RUNNING`/`COMPLETED`/`PARTIAL_FAILED`/`FAILED`/`CANCELLED`；
  全成 → `COMPLETED`，全败 → `FAILED`，有成有败 → `PARTIAL_FAILED`（此时 `stage` 仍是 `COMPLETED`，
  表示"走完了流程"，业务结论看 `status`）。

### 事件流

响应头固定 `Content-Type: text/event-stream`、`Cache-Control: no-cache`、`X-Accel-Buffering: no`。
逐帧下发在编排里由 `deploy/nginx.conf` 的 SSE 专用 location（`proxy_buffering off`）保证，
`X-Accel-Buffering` 是不经过网关时的兜底。事件名固定三个，`data` 只能追加字段、不能改名：

```text
event: progress
data: {"id": 8891, "status": "RUNNING", "stage": "MODEL_CALL", "progress": 62, "total": 3, "succeeded": 1, "failed": 0, "error_code": null, "started_at": "2026-11-13T14:02:05.000Z", "finished_at": null, "updated_at": "2026-11-13T14:02:11.000Z", "message": "已完成 2/3 份，模型评阅"}

event: done
data: {"id": 8891, "status": "COMPLETED", "stage": "COMPLETED", "progress": 100, "total": 3, "succeeded": 3, "failed": 0, "error_code": null, "started_at": "...", "finished_at": "...", "updated_at": "...", "message": "全部完成，共 3 份"}

: heartbeat

event: failed
data: {"id": 8892, "status": "FAILED", "stage": "FAILED", "progress": 33, "total": 3, "succeeded": 0, "failed": 2, "error_code": "AI_PROVIDER_TIMEOUT", "...": "...", "message": "任务失败，2/3 份未通过"}
```

`data` 除 `message` 外与 `GET /jobs/{job_id}` 的 `data` 同字段同取值（`message` 只存在于事件帧里，
是给进度条旁边直接显示的中文，前端不要自己拼阶段名）。

出帧规则三条，客户端的停止条件据此而定：

1. 连上的**第一帧总是当前状态**。所以晚连、重连都不会错过已经结束的批次——不需要先查一次状态再开流。
2. 中间状态只在指纹变化时出 `progress`；指纹是 `status`/`stage`/`progress`/`total`/`succeeded`/`failed`/`error_code`，
   **刻意不含 `updated_at`**：只刷时间戳的空转不该产生一帧。
3. 终局出且只出一帧 `done` 或 `failed` 然后收线。`COMPLETED`/`PARTIAL_FAILED` → `done`，
   `FAILED`/`CANCELLED` → `failed`。**客户端以事件名判定结束，不要比对 `data` 字段**，也不要因为
   收到终局帧就自己再补一帧 `progress`。

空闲时每 `SSE_HEARTBEAT_S`（默认 15 秒）发一行 `: heartbeat` 注释保活；单条流最长存活
`SSE_MAX_RUNTIME_S`（默认 1800 秒）后服务端主动收线，客户端按规范重连即可。任务行在流存活期间消失
（被清理）时发一帧 `failed` + `error_code: AI_JOB_NOT_FOUND`。

`resume` 的 `data` 说明"恢复到底做了什么"：`{"job_id", "replayed", "skipped_succeeded",
"skipped_in_flight", "skipped_exhausted", "status"}`。没有任何行可重放时报
`409 AI_JOB_NOT_RESUMABLE`，免得点了"恢复"却静悄悄。

> **现状**：#10 交付的是编排与进度这条基础设施，评阅步骤本体注册表已就位但无人注册。
> 在 #11/#12 把阶段挂进 `PIPELINE` 之前，任务会正常入队、推进度，然后以
> `AI_JOB_STEP_UNWIRED` 失败。前端联调进度界面用得上，但不要把它当成评分结果。

## 10. 文件与上传（#8 已定稿）

- 元数据统一字段：`file_id`、`name`、`size_bytes`、`content_type`、`category`、`visibility`、
  `status`、`owner_user_id`、`class_id`、`sha256`、`created_at`、`uploaded_at`。
  **签名地址不与元数据同框**：`url` 与 `expires_at` 只出现在上传计划与取用地址两种响应里。带签名的
  地址是会过期的能力凭证，混进可缓存的元数据响应迟早有人把它存进浏览器本地存储。
- 直传还是代理由服务端判定，调用方不选：`0 < size_bytes <= S3_PROXY_MAX_BYTES` 走代理，其余走直传；
  `S3_PROXY_MAX_BYTES=0` 即"全部直传"，是运维可以打开的开关。理由是让前端选等于让每个客户端各自
  决定几百兆字节要不要穿过 API 进程。
- 代理上传是一次调用：`PUT /api/v1/files/uploads/{upload_id}`，请求体是裸二进制，不需要再 `complete`。
- 直传是两步：拿 `mode=DIRECT` 的 `url` 与 `headers` 直接 PUT 到对象存储，再
  `POST /api/v1/files/uploads/{upload_id}/complete` 收尾。`headers` **必须逐字发出**——预签名 PUT 把
  `Content-Type` 签进了规范请求，实测少发或多发一个字符都是 `SignatureDoesNotMatch`。
- `upload_id` 与 `file_id` 是同一个 ID：初始化即建元数据行，不再引入第二个只描述同一对象的 ID。
- 大小以网关为准：`size_bytes` 的声明值只用来在写库前挡住明显超限的请求，`complete` 落库的是 `HEAD`
  读回的客观大小，不符即 `409 FILE_SIZE_MISMATCH`。`sha256` 只有代理上传算得出，直传为 `null`——
  留空比写一个来源不明的校验和诚实。
- 下载与预览各一个接口，返回带有效期的签名 URL。`Content-Disposition` 由服务端签进地址（下载
  `attachment`、预览 `inline`），原始文件名靠 RFC 5987 的 `filename*` 携带并同时给 ASCII 回退名；
  对象键里没有文件名，也没有用户 ID、班级 ID 或报告 ID。
- 预览只对浏览器能内联渲染的类型开放（PDF 与 PNG/JPEG/WebP/GIF）；`image/svg+xml` 不在内——内联渲染
  时它是可以带脚本的文档，需要 SVG 请走下载。
- 读取范围由 `(visibility, class_id)` 决定：`PRIVATE` 仅上传者与管理员，`CLASS` 仅班内在册学生与任课
  教师外加管理员，`PUBLIC` 任何已登录账号（不匿名可读，因此不需要公开桶策略）。写只认上传者本人，
  管理员也不例外。越界统一 `AUTH_FORBIDDEN`，不复用 `FILE_*` 码。
- `PENDING` 行不给取用地址（`409 FILE_NOT_READY`）：此刻桶里可能还没有对象，签出去就是 404。
- 二进制响应不使用信封。

## 11. AI 评价结果结构（实现归 #12/#14/#15）

- AI 输出必须携带证据引用与不确定项，结构由 AI 线定义、后端在 #15 落库、前端在 #29 消费。
- 无法可靠判断的内容显式返回 `NEEDS_HUMAN_REVIEW`，不得由后端或前端隐式补默认分。
- 供应商差异只允许出现在 #12 适配层，业务接口不出现供应商名。

## 12. OpenAPI 与契约快照

- 代码是唯一事实来源：`uv run python scripts/export_openapi.py` 生成 `docs/api/openapi.json`。
- CI 用 `--check` 校验快照与代码一致，防止后端改了接口而前端未同步。
- 前端 #19 从快照生成 TypeScript 类型，禁止手写重复的接口定义。

## 13. 待补清单

| 项 | 归属 | 冻结时点 |
|---|---|---|
| 批量导入 `POST /users/import` 的请求体与失败行回执 | #31 | #20 名单页开工前 |
| 报告状态机枚举全集 | #9 | #21/#28 开工前 |
| 评阅阶段的扩展（`JobStage` 加值需同时扩枚举行与本文档第 9 节词表） | #11、#12 | 接入真实评阅前 |
| 证据与不确定项 schema | #14/#15 | #29 开工前 |
