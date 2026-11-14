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

## 认证与权限（`AUTH_`，枚举已实现，判定逻辑归 #6）

| code | HTTP | 含义 |
|---|---|---|
| `AUTH_UNAUTHORIZED` | 401 | 缺少或无效凭证 |
| `AUTH_INVALID_CREDENTIALS` | 401 | 账号或密码错误 |
| `AUTH_SESSION_EXPIRED` | 401 | 会话过期，需重新登录 |
| `AUTH_FORBIDDEN` | 403 | 无权限，或目标数据不在可见范围 |

## 模块命名空间（待对应任务定稿）

| 前缀 | 归属模块 / 任务 | 预留示例 |
|---|---|---|
| `USER_` | `users` #6、#31 | `USER_DISABLED`、`USER_ROLE_INVALID`、`USER_IMPORT_PARTIAL_FAILED` |
| `TEACHING_` | `teaching` #7、#31 | `TEACHING_CLASS_HAS_ACTIVE_TASKS` |
| `EXPERIMENT_` | `experiments` #7、#13 | `EXPERIMENT_NOT_PUBLISHED`、`EXPERIMENT_TEMPLATE_UNCONFIRMED` |
| `REPORT_` | `reports` #9 | `REPORT_ALREADY_SUBMITTED`、`REPORT_STATE_INVALID`、`REPORT_DEADLINE_PASSED`、`REPORT_IMPORT_FAILED` |
| `FILE_` | `files` #8 | `FILE_TOO_LARGE`、`FILE_TYPE_UNSUPPORTED`、`FILE_UPLOAD_EXPIRED` |
| `AI_` | `ai_review` #11–#15 | `AI_PROVIDER_UNAVAILABLE`、`AI_PROVIDER_TIMEOUT`、`AI_EVIDENCE_INSUFFICIENT`、`AI_COST_LIMIT_EXCEEDED` |

#12 已实现的适配层错误码：

| code | HTTP | 含义 | `details` |
|---|---:|---|---|
| `AI_PROVIDER_UNAVAILABLE` | 503 | 默认与降级供应商均不可用 | `null` |
| `AI_PROVIDER_TIMEOUT` | 503 | 供应商调用超时 | `null` |
| `AI_COST_LIMIT_EXCEEDED` | 429 | 调用成本预算达到限制 | `null` |
| `REVIEW_` | `review` #16 | `REVIEW_ALREADY_CONFIRMED`、`REVIEW_RUBRIC_VERSION_STALE` |
| `GRADE_` | `grades` #17 | `GRADE_NOT_PUBLISHED`、`GRADE_EXPORT_NOT_READY` |

## 特殊约定

- AI 无法可靠判断时不使用错误码，而是返回 `200` + 结果内的 `NEEDS_HUMAN_REVIEW` 不确定项；错误码只用于“请求失败”，不用于“评价结论”。
- 批量接口部分失败返回 `200` + `data.failed_items`；整体失败才用错误码。
- 校验类错误禁止逐字段自定义 code，统一 `COMMON_VALIDATION_ERROR`，字段问题放 `details.fields`。
