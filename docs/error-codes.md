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

## 模块命名空间（待对应任务定稿）

| 前缀 | 归属模块 / 任务 | 预留示例 |
|---|---|---|
| `USER_` | `users` #31 | `USER_IMPORT_PARTIAL_FAILED`（#6 已定稿的三个码见上节） |
| `TEACHING_` | `teaching` #7、#31 | `TEACHING_CLASS_HAS_ACTIVE_TASKS` |
| `EXPERIMENT_` | `experiments` #7、#13 | `EXPERIMENT_NOT_PUBLISHED`、`EXPERIMENT_TEMPLATE_UNCONFIRMED` |
| `REPORT_` | `reports` #9 | `REPORT_ALREADY_SUBMITTED`、`REPORT_STATE_INVALID`、`REPORT_DEADLINE_PASSED`、`REPORT_IMPORT_FAILED` |
| `FILE_` | `files` #8 | `FILE_TOO_LARGE`、`FILE_TYPE_UNSUPPORTED`、`FILE_UPLOAD_EXPIRED` |
| `AI_` | `ai_review` #11–#15 | `AI_PROVIDER_UNAVAILABLE`、`AI_PROVIDER_TIMEOUT`、`AI_EVIDENCE_INSUFFICIENT`、`AI_COST_LIMIT_EXCEEDED` |
| `REVIEW_` | `review` #16 | `REVIEW_ALREADY_CONFIRMED`、`REVIEW_RUBRIC_VERSION_STALE` |
| `GRADE_` | `grades` #17 | `GRADE_NOT_PUBLISHED`、`GRADE_EXPORT_NOT_READY` |

## 特殊约定

- AI 无法可靠判断时不使用错误码，而是返回 `200` + 结果内的 `NEEDS_HUMAN_REVIEW` 不确定项；错误码只用于“请求失败”，不用于“评价结论”。
- 批量接口部分失败返回 `200` + `data.failed_items`；整体失败才用错误码。
- 校验类错误禁止逐字段自定义 code，统一 `COMMON_VALIDATION_ERROR`，字段问题放 `details.fields`。
