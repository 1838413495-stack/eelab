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
| `Idempotency-Key` | 提交、批量导入、导出等重复执行有副作用的接口使用；#10 的批量评阅、#9 的报告提交与导入、#16 的发布批次、#17 的成绩导出均已按第 9 节与第 13 节落地 |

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
`429` 响应必须带 `Retry-After`（秒），同时在 `details.retry_after` 给同一个数——客户端读响应体，
中间代理读头，两处不同值会让人只能信一个。首个实现者是 #9 的草稿自动保存（见第 13 节）。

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
GET /api/v1/reports?experiment_id=3&status=SUBMITTED&page=2&page_size=20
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
`sort` 目前是**待实现约定**：已交付的列表（#8、#9、#10）都按各自业务顺序返回且不接收该参数，
先别把它发出去；开放白名单的接口要在自己的契约小节里点名可排序段。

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
| `POST /reports` / `PATCH /reports/{id}/draft` / `submit` / `withdraw` / `rollback` | ✓ 仅本人报告 | ✗ `AUTH_FORBIDDEN` | ✗ `AUTH_FORBIDDEN` |
| `POST /reports/{id}/return` / `confirm` / `reparse` / `POST /reports/import` / `GET /reports/anomalies` / `roster-gaps` / `import/batches/{id}` | ✗ `AUTH_FORBIDDEN` | ✓ 仅本人任课班级下发范围内的报告 | ✓ 全部 |
| `GET /reports*` 读侧（列表、详情、版本、事件） | ✓ 仅本人 | ✓ 同上下发范围 | ✓ 全部 |

报告矩阵里两处容易被默认预期绊倒：写侧五个动作的角色是 `STUDENT` 而非"学生或管理员"，
管理员改不了别人的报告正文（要干预就走 `return`）；教师侧五个动作反过来不收学生。
角色守卫之外还有一层归属判定（`report.student_id` 与下发班级名单），越界同样 `AUTH_FORBIDDEN`。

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
- 系统生成的文件（#17 导出产物）走服务端一次写定入口 `FileService.store_generated`：没有"先声明再传"
  的窗口，元数据行与桶对象同事务，桶写失败则整行不落库；白名单与双重上限对系统文件同样有效，
  归属人是发起该动作的用户，`visibility` 固定 `PRIVATE`。
- 二进制响应不使用信封。

## 11. AI 评价结果结构（实现归 #12/#14/#15）

- AI 输出必须携带证据引用与不确定项，结构由 AI 线定义、后端在 #15 落库、前端在 #29 消费。
- 无法可靠判断的内容显式返回 `NEEDS_HUMAN_REVIEW`，不得由后端或前端隐式补默认分。
- 供应商差异只允许出现在 #12 适配层，业务接口不出现供应商名。
- 证据、不确定项与维度建议分的字段、`locator` 键表、不确定项 `code` 封闭集合与三个读接口的出参，
  已冻结在 [evidence-schema.md](evidence-schema.md)。

## 12. OpenAPI 与契约快照

- 代码是唯一事实来源：`uv run python scripts/export_openapi.py` 生成 `docs/api/openapi.json`。
- CI 用 `--check` 校验快照与代码一致，防止后端改了接口而前端未同步。
- 前端 #19 从快照生成 TypeScript 类型，禁止手写重复的接口定义。

## 13. 报告状态机与提交（#9 已实现）

### 13.1 状态与边

`reports.status` 八个取值：

| 状态 | 含义 | 进入方式 |
|---|---|---|
| `DRAFT` | 草稿，学生可继续写 | `POST /reports` |
| `SUBMITTED` | 已提交，等 Worker 领取解析 | 提交、重新解析、可重试失败回退 |
| `PARSING` | Worker 正占着这一行解析 | 领取（`SUBMITTED → PARSING`） |
| `AWAITING_REVIEW` | 解析有结论，等教师复核 | Worker 写回（成功或最终失败） |
| `CONFIRMED` | 教师已确认结论 | `POST /reports/{id}/confirm` |
| `PUBLISHED` | 已发布给学生 | 成绩发布批次 `publish`（#16）；撤回只动批次状态，报告停在本态 |
| `RETURNED` | 教师退回学生修改 | `POST /reports/{id}/return` |
| `WITHDRAWN` | 学生自己撤回 | `POST /reports/{id}/withdraw` |

人工动作的合法边（`TRANSITIONS`，其余组合一律 `409 REPORT_STATE_INVALID`）：

```text
DRAFT           → SUBMITTED, WITHDRAWN
SUBMITTED       → RETURNED
AWAITING_REVIEW → CONFIRMED, RETURNED, SUBMITTED
CONFIRMED       → PUBLISHED
RETURNED        → SUBMITTED, WITHDRAWN
WITHDRAWN       → SUBMITTED
PARSING         → ∅          PUBLISHED         → ∅
```

`PARSING` 的空集是刻意的：它的出路只有 Worker 自己那三条（`→ AWAITING_REVIEW` 有结论、
`→ SUBMITTED` 瞬时失败退避重投、原地不动被丢弃），人工动作一律不许从它身上走。
领取与写回都是**带状态条件的 `UPDATE`**（`SUBMITTED → PARSING` / `PARSING → 结论`），
配合 `acks_late` + `prefetch=1`，重复投递撞不上第二遍；教师中途退回让写回整步作废
（影响行数为 0 就丢弃结果，不补记流转），所以 `AWAITING_REVIEW → SUBMITTED` 这条边
既是"重新解析"的落点，也不会与正在算它的工作抢方向盘。

**两个维度分开**：`status` 是线性流程，`report_anomalies` 是叠在上面的标记。
"重复提交"与"解析失败"都不改状态，只加异常行——筛异常用 `has_anomaly=true` 或
`GET /reports/anomalies`，不要拿 `PARSING`/`AWAITING_REVIEW` 当异常态。
AI 评阅进度同样不进报告状态（它只在第 9 节的 `ai_review_job_items` 里），
因此枚举里没有 `AI_REVIEWED`/`TEACHER_REVIEWED`：一份报告"AI 算完了"与"教师确认了"生命周期不同步，
混进同一条线性状态就再也解释不了谁先谁后。

### 13.2 端点与角色

| 方法与路径 | 角色 | 成功码 | 说明 |
|---|---|---|---|
| `POST /reports` | STUDENT | 201 | 按实验任务开报告；一人一实验一份，重复调用返回同一行（仍是 201） |
| `PATCH /reports/{id}/draft` | STUDENT | 200 | 自动保存，见 13.3 |
| `POST /reports/{id}/submit` | STUDENT | 200 | 钉一个 `SUBMISSION` 快照并投递解析；响应带正文与未处理异常 |
| `POST /reports/{id}/withdraw` | STUDENT | 200 | 撤回；已进管线的要先由教师退回 |
| `POST /reports/{id}/rollback` | STUDENT | 200 | 回到某一版：复制成正文相同的新版，历史不删 |
| `POST /reports/{id}/return` | TEACHER/ADMIN | 200 | 退回修改，`note` 进审计与异常备注 |
| `POST /reports/{id}/confirm` | TEACHER/ADMIN | 200 | 只认 `AWAITING_REVIEW`；分数与发布归 #16，成绩读取/导出归 #17 |
| `POST /reports/{id}/reparse` | TEACHER/ADMIN | 202 | 送回队列并清零重试预算，见 13.5 |
| `POST /reports/import` | TEACHER/ADMIN | **200** | 批量导入，见 13.6 |
| `GET /reports/import/batches/{id}` | TEACHER/ADMIN | 200 | 批次历史与逐条结果 |
| `GET /reports/anomalies` | TEACHER/ADMIN | 200 | 异常队列（不落"未提交"，见 13.7） |
| `POST /reports/anomalies/{id}/resolve` | TEACHER/ADMIN | 200 | 标记已处理；异常行不删，处理记录本身是追溯的一部分 |
| `GET /reports/roster-gaps` | TEACHER/ADMIN | 200 | 未提交名单，`experiment_id` 必填 |
| `GET /reports` / `/{id}` / `/{id}/versions[/{version}]` / `/{id}/events` | 全部角色 | 200 | 读侧，范围按第 8 节矩阵 |

静态路径 `/anomalies`、`/import`、`/roster-gaps` 必须排在 `/{report_id}` 之前声明，
否则它们会先撞上 `report_id: int` 变成 422——列表页照样能开，只有深链暴露。

- **详情带正文，列表不带**。`content` 只出现在 `GET /reports/{id}`、提交响应与版本详情里；
  `GET /reports/{id}/versions` 一行只有元信息，翻页不拖几十 KB 没人看的 JSON。
- **写操作返回 `ReportOut`**（不含正文），只有 `submit` 与详情返回 `ReportDetailOut`（多 `content`
  与 `anomalies` 两个字段）。前端不要因为"刚提交完"就假设响应体里有正文之外的结构。

### 13.3 自动保存的两道闸

| 参数 | 默认 | 行为 |
|---|---|---|
| `REPORT_DRAFT_MIN_INTERVAL_S` | 2 | 窗口内的第二次保存直接 `429 COMMON_RATE_LIMITED`，带 `Retry-After` 头与 `details.retry_after`（第 4 节） |
| `REPORT_DRAFT_SNAPSHOT_INTERVAL_S` | 300 | 草稿合并窗口：窗口内的连续保存原地更新同一个 `DRAFT` 版本，超窗才切新版本 |

限流判定排在正文校验之前——抖动请求连正文都不该解析。合并窗口让"学生敲十分钟字"产生个位数版本，
而超窗切版保证长期编辑不会只留最后一版；响应里的 `data.coalesced` 告诉编辑器这一版是原地更新
还是新行，本地历史因此少一次回读。正文只要求最外层是 JSON 对象（`422` 定位 `body.content`）：
章节结构随模板变化，自动保存路径上拦得太细，学生写一半就存不下去。

正文容量闸 `REPORT_CONTENT_MAX_BYTES`（默认 1 MiB，按序列化后的字节数算）超限返回
`422 COMMON_VALIDATION_ERROR`，`details.fields` 里给 `field: "body.content"` 与
`type: "content_too_large"`——它走校验形状而不是 `413 FILE_TOO_LARGE`，因为这是"这一份正文写超了"，
不是"传错了一个文件"，编辑器要用同一套红线渲染。

### 13.4 幂等

`Idempotency-Key`（≤64 字符）在 `submit` 与 `import` 两个入口都用，口径与第 9 节一致：
**键代表这次动作，不代表这批内容**。

- 同一发起者 + 同一个键 → 直接返回第一次的结果（`data.replayed=true`，导入还回同一张 `batch_id`），
  即使两次请求体不同。
- 不同发起者用同一个键 → `409 REPORT_IDEMPOTENCY_CONFLICT`。
- 不带键时靠状态闸兜底：第二次提交得到 `409 REPORT_ALREADY_SUBMITTED`，
  文案按契约冻结为「该报告已提交，如需修改请先撤回」，`details` 给 `status` 与 `submitted_at`。

### 13.5 解析接缝与 #11 未接入现状

`app/modules/reports/parsing.py` 定的是接缝，不做文档解析：**按来源登记**解析器
（`@register(ReportSource.IMPORTED)`），因为在线报告的"解析"是校验编辑器写好的结构化正文，
导入文件的"解析"是把二进制还原成结构，同一阶段名下两个实现会互相覆盖。

| 来源 | #9 交付期 | #11 之后 |
|---|---|---|
| `ONLINE` | 内置结构校验：必填章节是否缺席、章节容器形状、章节键长度 | 不变 |
| `IMPORTED` | 未登记 → 异常 `REPORT_PARSE_UNWIRED`，报告带着异常进 `AWAITING_REVIEW` | #11 已接入（`modules/reports/imported_parser.py`）：按 `file_id` 拉取原件提取结构并回填 `report_versions.content`；历史积压的 `REPORT_PARSE_UNWIRED` 异常由教师点一次"重新解析"补算关闭 |

- 重试预算复用第 9 节那三个参数（`CELERY_MAX_RETRIES` / `CELERY_RETRY_BACKOFF_S` /
  `CELERY_RETRY_MAX_BACKOFF_S`），退避按次数指数增长并封顶。
- 只有解析器显式标记 `retryable` 的失败才重投（对象存储抖动值得重试，"这文件不是报告"重试一百次
  也是那个结果）；预算耗尽或不可重试的失败**仍然进 `AWAITING_REVIEW`** 并留 `PARSE_FAILED` 异常行，
  教师看得见才处理得了。
- 结构校验只查"能不能被下游定位与评分"，不查"写得够不够"：必填章节留空是评分问题（#12/#13），
  章节整个缺席才是结构问题——证据定位没有锚点。异常队列里出现的才都是教师真需要处理的东西。
- 判重（`DUPLICATE_SUBMISSION`）与解析无关，发生在提交那一刻：距上次提交不足
  `REPORT_DUPLICATE_WINDOW_S` 秒，或与上一版正文的字符二元组相似度不低于
  `REPORT_DUPLICATE_SIMILARITY`（0–1）。判重只与**上一次提交**比，仍然算提交成功。

### 13.6 导入

一条导入落三行：报告（或更新它）、`IMPORTED` 版本、提交事件。闸门分两层，分界是"能不能怪到具体某一条头上"：

- **整批不收**（不建批次行，因此重传不会变成"回放上次那条记错 `file_id` 的批次"）：条数超
  `REPORT_IMPORT_MAX_ITEMS`（400 `REPORT_IMPORT_LIMIT_EXCEEDED`）、实验任务没有生效模板、
  下发班级与教师范围无交集、引用的 `file_id` 不存在 / 还在 `PENDING` / 类别不是 `REPORT` /
  不是发起人上传的（400 `REPORT_IMPORT_FAILED`，`details.files` 逐个给原因）。
- **逐条失败**（HTTP 200 + `data.failed_items`，同时写进 `report_import_items` 供回放）：
  学号查不到人、不在下发班级名单、同一批里重复、目标报告已 `CONFIRMED`/`PUBLISHED`
  （`REPORT_IMPORT_STATE_LOCKED`——已定论的结论不能被一次导入顶掉）。

历史导入的口径：不看提交窗口与截止日期（补录去年那份报告正是它的用途）；原始时间戳由条目
`submitted_at` 带入并按 UTC 解释（无时区的写法视为 UTC，不猜浏览器本地时区），省略才记本次时间；
`DRAFT`/`RETURNED`/`SUBMITTED` 的报告被导入向前覆盖成一个新的 `IMPORTED` 版本。
导入的报告 `source=IMPORTED`、`content={}`（等 #11 回填，空对象让"还没解析出来"这件事可查询）、
`content_hash` 取原件 `sha256`（直传上传算不出摘要，因此可能是 `null`）。

### 13.7 异常视图与未提交名单

- `GET /reports/anomalies` 只有两类落库异常：`DUPLICATE_SUBMISSION`、`PARSE_FAILED`。
  `status` **省略即含已处理的历史**，异常待办传 `status=OPEN`——URL 里表达不出 `null`，
  把默认设成 `OPEN` 等于把历史记录封在库里。
- "未提交"不落一张表：`GET /reports/roster-gaps?experiment_id=` 现算名单差分，
  复制成异常表就是第二份迟早对不上的账。`report_id` 为空是从没开过报告，
  非空且 `report_status=WITHDRAWN` 是交了又撤回——对教师是两件事，所以把报告行本身带出来。
- `GET /reports/{id}/events` 投影自 `operation_logs`（`target_type='report'`）：
  `actor_user_id` 为空表示这一步是 Worker 推进的，与人工动作区分得开。
  落审计的动作名：`report.create` / `submit` / `withdraw` / `rollback` / `return` / `confirm` /
  `reparse` / `anomaly_resolve` / `import`，外加 Worker 的 `report.parse_ok` / `parse_defer` /
  `parse_failed`。**自动保存不落审计**——它是秒级动作，写进轨迹只会把真正需要追溯的九条边埋起来。

## 14. 待补清单

| 项 | 归属 | 冻结时点 |
|---|---|---|
| 批量导入 `POST /users/import` 的请求体与失败行回执 | #31 | #20 名单页开工前 |
| 列表 `sort` 白名单（#8/#9/#10 已交付的列表都按固定顺序返回且不接收该参数） | 各模块开放排序时 | #20 需要排序的表格开工前 |
| 评阅阶段的扩展（`JobStage` 加值需同时扩枚举行与本文档第 9 节词表） | #11、#12 | 接入真实评阅前 |
| 导入文件的解析器登记（`IMPORTED` 来源已按 #11 接入） | #11 | 已交付 |
