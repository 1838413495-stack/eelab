# 错误码登记表

规则见 [api-conventions.md](api-conventions.md) 第 3、4 节。要点：

- 命名 `域_原因`，大写蛇形，字符串类型。
- `code` 是稳定契约，前端与 AI 线只按 `code` 分支；`message` 是可调整的人类文案。
- HTTP 状态码表达类别，`code` 表达业务原因；不要用 `200 + code` 表达失败。
- 核心码集中在 `app/core/errors.py::ErrorCode`；模块私有码写在自己的 `modules/<name>/errors.py`，避免核心枚举成为合并冲突点。
- 新增或修改错误码必须同时更新本表，并说明 `details` 结构。

## 通用（`COMMON_`，已实现）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `COMMON_INTERNAL_ERROR` | 500 | 未处理异常，响应不含堆栈 | `null` |
| `COMMON_VALIDATION_ERROR` | 422 | 请求体/参数结构校验失败 | `{"fields": [{"field","message","type"}]}` |
| `COMMON_NOT_FOUND` | 404 | 资源不存在 | `null` 或 `{"id": ...}` |
| `COMMON_METHOD_NOT_ALLOWED` | 405 | 方法不允许 | `null` |
| `COMMON_RATE_LIMITED` | 429 | 触发限流（预留） | `{"retry_after": <秒>}` |
| `COMMON_SERVICE_UNAVAILABLE` | 503 | 依赖不可用 | `{"checks": {...}}` |

## 认证与权限（`AUTH_`，#6 已实现）

三个 401 码响应都带 `WWW-Authenticate: Bearer`（[api-conventions.md](api-conventions.md) 第 4 节）。

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `AUTH_UNAUTHORIZED` | 401 | 缺少或无效凭证：无 `Authorization` 头、非 Bearer 方案、令牌摘要查不到会话 | `null` |
| `AUTH_INVALID_CREDENTIALS` | 401 | 账号或密码错误；账号不存在与口令不对返回同一响应，不给枚举留旁路 | `null` |
| `AUTH_SESSION_EXPIRED` | 401 | 会话已吊销或过期，需重新登录 | `null` |
| `AUTH_FORBIDDEN` | 403 | 无权限，或目标数据不在可见范围 | 见下 |

`AUTH_FORBIDDEN` 的 `details` 按拦截点不同分三类，前端只按 `code` 分支、需要提示时才读这里：

| 拦截点 | `details` 示例 |
|---|---|
| 路由级角色守卫 `require_roles` | `{"role": "STUDENT", "required": ["ADMIN"]}` |
| 名单范围（学生调 `GET /users`） | `{"required": ["TEACHER", "ADMIN"]}` |
| 单人可见性 / 指定班级越界 | `{"user_id": 12}` / `{"class_ids": [7]}` |

## 账号（`USER_`，#6 已实现，定义在 `app/modules/users/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `USER_DISABLED` | 403 | 凭证有效但账号已停用；登录、复用旧会话、给停用账号改角色都会被拦 | `null` |
| `USER_IDENTIFIER_TAKEN` | 409 | 学号或邮箱已被占用（邮箱按小写口径比对） | `{"field": "student_no" \| "email"}` |
| `USER_CANNOT_DISABLE_SELF` | 400 | 管理员停用自己的账号，会把自己关在门外 | `null` |

停用是账号状态而不是凭证问题，所以 `USER_DISABLED` 用 403 而不是 401：前端据此区分"去登录"和"找管理员"。

## AI 评阅任务（`AI_JOB_`，#10 已实现，定义在 `app/modules/ai_review/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `AI_JOB_NOT_FOUND` | 404 | 任务行不存在，或已被清理 | `{"job_id": 8891}` |
| `AI_JOB_REPORTS_NOT_FOUND` | 404 | 报告不存在**或尚未提交**（含已撤回）；"你没资格看这份"是 403，混在一起会误导排障 | `{"report_ids": [18, 19]}` |
| `AI_JOB_IDEMPOTENCY_CONFLICT` | 409 | 别人已经用过这个 `Idempotency-Key`（唯一索引是全局的，不能顶用） | `{"idempotency_key": "..."}` |
| `AI_JOB_NOT_RESUMABLE` | 409 | 恢复入口找不到任何可重放的行，免得点了"恢复"却静悄悄 | `{"job_id": 8891, "status": "FAILED"}` |

越出可见范围**不另立 403 码**，复用 `AUTH_FORBIDDEN`（#6 的口径：已认证但无权限），`details` 是
`{"report_ids": [...]}`（发起时把不相干的报告摘出来，而不是悄悄少评几份）或 `{"job_id": ...}`（读别人的任务）。

同一份文件里的 `FailureReason` 是另一类值：它们写进 `ai_review_jobs.error_code` /
`ai_review_job_items.error_code` 列并随进度事件回给前端，描述"这一步为什么没成"，**不对应任何 HTTP 状态码**，
也不参与前端的错误分支。

| 值 | 含义 |
|---|---|
| `AI_JOB_STEP_UNWIRED` | 流水线一个阶段都没注册（#11/#12 接入前的现状） |
| `AI_JOB_STEP_FAILED` | 阶段抛出了流水线没预料到的异常，堆栈进日志不进响应 |
| `AI_JOB_RETRY_EXHAUSTED` | 行级瞬时重试次数用完，这一行判失败 |
| 供应商侧码（`AI_PROVIDER_TIMEOUT` 等） | 由 #12 适配层抛出并原样入库，#10 不发明 |

## 文件（`FILE_`，#8 已实现，定义在 `app/modules/files/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `FILE_NOT_FOUND` | 404 | `files` 里没有这一行 | `{"file_id": 4311}` |
| `FILE_TOO_LARGE` | 413 | 超过类别上限与运维总闸的取小者；代理上传时按实际读到的字节数计 | `{"size_bytes": 20971521, "limit_bytes": 20971520}` |
| `FILE_TYPE_NOT_ALLOWED` | 415 | `content_type` 不在该类别白名单内，发起时就被拒 | `{"content_type", "category", "allowed_content_types"}` |
| `FILE_NOT_READY` | 409 | 元数据行还停在 `PENDING`，桶里可能根本没有对象 | `{"file_id": 4311, "status": "PENDING"}` |
| `FILE_ALREADY_UPLOADED` | 409 | 同一行重复确认（代理传完又调 `complete`，或直传重试） | `{"file_id": 4311}` |
| `FILE_OBJECT_MISSING` | 409 | 直传收尾时 `HEAD` 说没有这个键：签名地址过期，或 PUT 根本没发出去 | `{"file_id": 4311}` |
| `FILE_SIZE_MISMATCH` | 409 | 桶里的实际字节数与初始化时声明的不符 | `{"file_id", "declared_bytes", "actual_bytes"}` |
| `FILE_PREVIEW_UNSUPPORTED` | 415 | 浏览器不能内联渲染这种类型，请改用下载地址（`image/svg+xml` 就属于这里） | `{"content_type": "image/svg+xml"}` |

定稿时改掉了下表原先预留的两个名字：

- `FILE_TYPE_UNSUPPORTED` → `FILE_TYPE_NOT_ALLOWED`。"发起时不收"与"传上来了但没法内联预览"是两件事，
  共用一个词根会让人以为前端可以重试。
- 没有 `FILE_UPLOAD_EXPIRED`。签名地址过期不是服务端能观察到的事实——后端只知道 `HEAD` 里没有这个键，
  至于是过期还是没发出去无从分辨，所以给 `FILE_OBJECT_MISSING`，`details` 也只有 `file_id`。

跨角色越界（读别人的 `PRIVATE`、把课件贴到不相干的班）**不立 `FILE_` 码**，复用 `AUTH_FORBIDDEN`：
与"没资格看这份报告"是同一类判定，前端只分支一次。`details` 读时是 `{"file_id", "visibility"}`、
发起时是 `{"class_ids": [...]}`。对象存储不可达用 `COMMON_SERVICE_UNAVAILABLE` + 503，不伪装成 500。

## 模块命名空间（待对应任务定稿）

| 前缀 | 归属模块 / 任务 | 预留示例 |
|---|---|---|
| `USER_` | `users` #31 | `USER_IMPORT_PARTIAL_FAILED`（#6 已定稿的三个码见上节） |
| `TEACHING_` | `teaching` #7、#31 | `TEACHING_CLASS_HAS_ACTIVE_TASKS` |
| `EXPERIMENT_` | `experiments` #7、#13 | `EXPERIMENT_NOT_PUBLISHED`、`EXPERIMENT_TEMPLATE_UNCONFIRMED` |
| `REPORT_` | `reports` #9 | `REPORT_ALREADY_SUBMITTED`、`REPORT_STATE_INVALID`、`REPORT_DEADLINE_PASSED`、`REPORT_IMPORT_FAILED` |
| `FILE_` | `files` #8 | 已定稿，见上节 |
| `AI_` | `ai_review` #11–#15 | `AI_PROVIDER_UNAVAILABLE`、`AI_PROVIDER_TIMEOUT`、`AI_EVIDENCE_INSUFFICIENT`、`AI_COST_LIMIT_EXCEEDED`（#10 已定稿的 `AI_JOB_*` 见上节） |
| `REVIEW_` | `review` #16 | `REVIEW_ALREADY_CONFIRMED`、`REVIEW_RUBRIC_VERSION_STALE` |
| `GRADE_` | `grades` #17 | `GRADE_NOT_PUBLISHED`、`GRADE_EXPORT_NOT_READY` |

## 特殊约定

- AI 无法可靠判断时不使用错误码，而是返回 `200` + 结果内的 `NEEDS_HUMAN_REVIEW` 不确定项；错误码只用于“请求失败”，不用于“评价结论”。
- 批量接口部分失败返回 `200` + `data.failed_items`；整体失败才用错误码。
- 校验类错误禁止逐字段自定义 code，统一 `COMMON_VALIDATION_ERROR`，字段问题放 `details.fields`。
