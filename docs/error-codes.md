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
| `COMMON_RATE_LIMITED` | 429 | 触发限流：#9 的草稿自动保存已用，响应同时带 `Retry-After` 头 | `{"retry_after": <秒>}` 外加模块自己的键 |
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

## AI 模型适配层（`AI_PROVIDER_*`、`AI_COST_*`，#12 已实现，定义在 `app/core/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---:|---|---|
| `AI_PROVIDER_UNAVAILABLE` | 503 | 默认与降级供应商均不可用 | `null` |
| `AI_PROVIDER_TIMEOUT` | 503 | 供应商调用超时 | `null` |
| `AI_COST_LIMIT_EXCEEDED` | 429 | 调用成本预算达到限制 | `null` |
| `AI_REPORT_NOT_FOUND` | 404 | 实验报告不存在 | `null` |
| `AI_REPORT_VERSION_NOT_FOUND` | 404 | 指定的报告版本不存在 | `{\"report_id\": ..., \"report_version\": ...}` |
| `AI_REPORT_NOT_ANALYZABLE` | 400/409 | 报告状态或版本不可分析 | `{"status": ...}` 或版本冲突字段 |
| `AI_RUBRIC_VERSION_MISSING` | 404/409 | 未配置或找不到可用评分量规版本 | `{"experiment_id": ...}` 或 `null` |
| `AI_PARSED_ARTIFACT_MISSING` | 400 | 缺少固定报告版本的解析产物 | `null` |
| `AI_EVIDENCE_JOB_NOT_FOUND` | 404 | 证据分析任务或任务项不存在 | `null` |
| `AI_RESULT_NOT_FOUND` | 404 | 报告没有符合条件的 AI 评阅结果，或 `result_id` 不属于该报告 | `{"report_id": ..., "result_id": ...}` |
| `AI_STRUCTURED_OUTPUT_INVALID` | 502 | 模型结构化输出非法或缺少有效定位锚点 | `{"errors": ...}` 或 `{"block_id": ...}` |
| `AI_NUMERIC_VERIFICATION_FAILED` | — | 数值核验部分失败标记 | `null` |

## 动态量规与评分（`AI_RUBRIC_`，#15 已实现，定义在 `app/modules/ai_review/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `AI_RUBRIC_NOT_FOUND` | 404 | 量规不存在 | `{"rubric_id": ...}` |
| `AI_RUBRIC_VERSION_NOT_FOUND` | 404 | 量规的指定版本不存在 | `{"rubric_id": ..., "version": ...}` |
| `AI_RUBRIC_TARGET_NOT_FOUND` | 404 | 归属的实验任务或课程不存在 | `{"experiment_id": ...}` 或 `{"course_id": ...}` |
| `AI_RUBRIC_SCOPE_INVALID` | 400 | 归属必须恰好提供实验任务或课程之一 | `null` |
| `AI_RUBRIC_DIMENSION_DUPLICATE` | 400 | 同一版本内维度 key 重复 | `{"duplicate_keys": [...]}` |
| `AI_RUBRIC_WEIGHT_INVALID` | 400 | 启用维度权重之和不为 100 或没有启用维度 | `{"weight_sum": "..."}` |
| `AI_RUBRIC_VERSION_IMMUTABLE` | 409 | 已确认/已废止版本不许再确认或原地修改 | `{"rubric_id": ..., "version": ..., "status": ...}` |
| `AI_RUBRIC_NO_ACTIVE_VERSION` | 409 | 该实验任务与所属课程都没有生效量规版本 | `{"experiment_id": ...}` |

- 流水线里（`MODEL_CALL`/`SCORING` 阶段）取不到生效量规时，`ai_review_job_items.error_code`
  记 `AI_RUBRIC_VERSION_MISSING`；评分结构违约记 `AI_STRUCTURED_OUTPUT_INVALID`。
- 量规归属越权复用核心 `AUTH_FORBIDDEN`，不另立码（与 `ai_review` 既有口径一致）。

## 教师复核与发布（`REVIEW_` / `GRADE_PUBLICATION_`，#16 已实现，定义在 `app/modules/review/errors.py`、`app/modules/grades/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `REVIEW_NOT_FOUND` | 404 | 尚未开始复核会话，或要发布的报告不存在 | `{"report_id": ...}` 或 `{"report_ids": [...]}` |
| `REVIEW_REPORT_NOT_REVIEWABLE` | 409 | 报告不在待复核状态 | `{"report_id": ..., "status": ...}` |
| `REVIEW_AI_RESULT_NOT_FOUND` | 404 | 报告还没有可用的 AI 评阅结果 | `{"report_id": ...}` |
| `REVIEW_AI_RESULT_STALE` | 409 | 会话绑定的 AI 结果已被新评阅取代或对不上当前提交版本 | `{"report_id": ...}` |
| `REVIEW_RUBRIC_VERSION_STALE` | 409 | 会话所用量规版本已非生效版本（`SUPERSEDED`/缺失） | `{"report_id": ..., "rubric_version_id": ...}` |
| `REVIEW_ALREADY_CONFIRMED` | 409 | 复核已确认（重复确认、并发抢先或确认后继续编辑） | `{"review_id": ...}` |
| `REVIEW_NOT_CONFIRMABLE` | 409 | 确认闸门未过 | `{"reasons": [...], "missing_dimension_ids": [...], "unresolved_high_count": ...}` |
| `REVIEW_DIMENSION_SCORE_INVALID` | 400 | 维度缺失/未知/超出满分 | 对应 id 列表或 `{dimension_id, max_score}` |
| `REVIEW_SCORE_REASON_REQUIRED` | 400 | 覆盖 AI 建议分未写理由 | `{"dimension_id": ...}` |
| `REVIEW_UNCERTAINTY_NOT_FOUND` | 404 | 不确定项不存在或不属于该报告 | `{"uncertainty_id": ..., "report_id": ...}` |
| `REVIEW_UNCERTAINTY_ALREADY_RESOLVED` | 409 | 不确定项已被裁决 | `{"uncertainty_id": ..., "status": ...}` |
| `GRADE_PUBLICATION_NOT_FOUND` | 404 | 发布批次不存在 | `{"publication_id": ...}` |
| `GRADE_PUBLICATION_EMPTY` | 400 | 空批次（当前由 `report_ids` 最少一项的契约校验兜住） | `null` |
| `GRADE_PUBLICATION_IDEMPOTENCY_CONFLICT` | 409 | `Idempotency-Key` 已被他人用过 | `{"idempotency_key": ...}` |
| `GRADE_REVIEW_NOT_CONFIRMED` | 409 | 报告没有已确认的复核记录或缺少量规版本引用 | `{"report_ids": [...]}` |
| `GRADE_PUBLICATION_NOT_READY` | 409 | 状态不符：报告未确认/不在班/草稿被撤回后再发布等 | `{"report_ids": [...], "publication_id": ...}` |
| `GRADE_PUBLICATION_ALREADY_PUBLISHED` | 409 | 批次已发布（并发或重复提交） | `{"publication_id": ...}` |
| `GRADE_PUBLICATION_REVOKED` | 409 | 批次已撤回，需新建草稿重发 | `{"publication_id": ...}` |
| `GRADE_PUBLICATION_REPORT_CONFLICT` | 409 | 报告已在其他生效批次中（#17 起：每报告至多一个生效批次，先撤回再发） | `{"publication_id": ..., "report_ids": [...]}` |

- 报告状态机自身的拒绝仍走 `REPORT_STATE_INVALID` / `REPORT_ALREADY_SUBMITTED`（#9 的口径），
  `REVIEW_*` 只描述复核业务规则的失败。
- 越权与数据范围复用 `AUTH_FORBIDDEN`；发布对"报告不存在"复用 `REVIEW_NOT_FOUND` 语义族是刻意的：
  调用方分支都是"这批 id 有问题"，不关心是哪个模块先查到的。
- `REVIEW_SCORE_REASON_REQUIRED` 只在**覆盖 AI 建议分**（含 AI 判了 `NEEDS_HUMAN_REVIEW`、
  教师首次给分）时触发；原样采纳不强制理由。

## 成绩导出（`GRADE_EXPORT_` / `GRADE_NOT_PUBLISHED`，#17 已实现，定义在 `app/modules/grades/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `GRADE_NOT_PUBLISHED` | 409 | 导出范围内没有生效发布的成绩（草稿与已撤回批次不算） | `{"experiment_id": ..., "class_id": ...}` |
| `GRADE_EXPORT_NOT_FOUND` | 404 | 导出任务不存在 | `{"export_id": ...}` |
| `GRADE_EXPORT_IDEMPOTENCY_CONFLICT` | 409 | `Idempotency-Key` 已属于另一个人的导出任务 | `{"idempotency_key": ...}` |
| `GRADE_EXPORT_LIMIT_EXCEEDED` | 400 | 超过单次导出行数上限（20000），需分班导出 | `{"rows": ..., "limit": 20000}` |
| `GRADE_EXPORT_FAILED` | —（终态码） | 渲染/落库失败后写在导出行 `error_code` 上；查询该任务仍是 200 + `status=FAILED` | `null` |

- 成绩读取与三个分析接口没有私有码：范围越界是 `AUTH_FORBIDDEN`，实验不存在是核心 `NOT_FOUND`，
  `pass_ratio` 越界是 `VALIDATION_ERROR`（422）。空总体不是错误，返回 `count=0` + 统计量 `null`。
- 导出失败**不自动重试**：Worker 把行落到 `FAILED` + `error_code`，恢复动作是教师换个幂等键重发。
  存储不可达时 `error_code` 是核心的 `COMMON_SERVICE_UNAVAILABLE`（503 语义），不是 `GRADE_EXPORT_FAILED`。
- `GRADE_EXPORT_NOT_READY`（#5 期预留）作废：提前取下载地址不是错误分支，
  200 + `status` 字段即可表达，`download_url` 只在 `SUCCEEDED` 时非空。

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

## 报告（`REPORT_`，#9 已实现，定义在 `app/modules/reports/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `REPORT_NOT_FOUND` | 404 | `reports` 里没有这一行 | `{"report_id": 18}` |
| `REPORT_VERSION_NOT_FOUND` | 404 | 版本回放到一个没存在过的版本号；回滚与版本详情共用 | `{"report_id": 18, "version": 99}` |
| `REPORT_ANOMALY_NOT_FOUND` | 404 | 异常行不存在（异常只标记不删除，所以不会出现"已被别人删掉"） | `{"report_anomaly_id": 4021}` |
| `REPORT_IMPORT_BATCH_NOT_FOUND` | 404 | 批次不存在，或整批被拒过（被拒的请求不建批次行） | `{"batch_id": 77}` |
| `REPORT_STATE_INVALID` | 409 | 当前状态不允许这个动作；`action` 用接口名，排障时一眼对得上 | `{"report_id": 18, "status": "SUBMITTED", "action": "confirm"}` |
| `REPORT_ALREADY_SUBMITTED` | 409 | 重复提交。单独成码而不复用 `STATE_INVALID`：它是网络重试最常撞上的一种，前端要给的下一步动作也具体（先撤回再改） | `{"report_id", "status", "submitted_at"}` |
| `REPORT_EXPERIMENT_NOT_OPEN` | 409 | 实验任务不在可提交阶段（未发布、已归档） | `{"experiment_id": 3, "status": "ARCHIVED"}` |
| `REPORT_DEADLINE_PASSED` | 409 | 已过截止时间。教师退回之后的再交不算迟交，所以这条只拦在线提交那一次 | `{"experiment_id": 3, "due_at": "..."}` |
| `REPORT_TEMPLATE_MISSING` | 409 | 实验任务没有已确认的模板：报告结构没有依据，开写与导入都不收 | `{"experiment_id": 3}` |
| `REPORT_CONTENT_EMPTY` | 400 | 正文为空或没有任何文本，提交无内容可钉快照 | `{"report_id": 18}` |
| `REPORT_IDEMPOTENCY_CONFLICT` | 409 | 同一个 `Idempotency-Key` 被**别人**用过（唯一索引是全局的，不能顶用） | `{"idempotency_key": "..."}` |
| `REPORT_IMPORT_LIMIT_EXCEEDED` | 400 | 单次导入条数超 `REPORT_IMPORT_MAX_ITEMS`。整体拒绝而不是截断执行：少导几十份教师不会发现，只会当成学生没交 | `{"count": 300, "limit": 100}` |
| `REPORT_IMPORT_FAILED` | 400 | 导入引用的文件不可用（不存在 / 还在 `PENDING` / 类别不是 `REPORT` / 不是发起人上传的），整批不收 | `{"files": [{"file_id": 4311, "reason": "..."}]}` |

三条口径值得单独说：

- **400 与 409 的分界沿用规范第 4 节**：状态机冲突用 409（改一改状态就能重放），
  请求本身的参数逻辑不成立用 400（重试一百次也是那个结果）。
- **越界不另立 `REPORT_` 码**，复用 `AUTH_FORBIDDEN`（#6/#8/#10 同一口径）：学生调教师动作是
  `{"role": "STUDENT", "required": ["TEACHER", "ADMIN"]}`，看别人的报告是 `{"report_id": 18}`，
  教师看一条已撤回的报告额外带 `{"status": "WITHDRAWN"}`——报告确实存在，说成 404 只会让人以为数据丢了。
- **`REPORT_IMPORT_FAILED` 与逐条失败是两层**：能怪到具体某一条头上的（学号查不到人、不在名单、
  同一批里重复、目标报告已定论）走 `200 + data.failed_items`，见[规范第 13.6 节](api-conventions.md)。

下面两组值**不对应任何 HTTP 状态码**，与 #10 的 `FailureReason` 同类：它们落在
`report_anomalies.error_code` 或 `report_import_items.error_code` 列里，描述"这一条/这一次为什么没成"。
异常行要能被前端按码分支，所以库里只存码，不存供应商或解析器的原文。

`ParseFailure`（`modules/reports/parsing.py` 与 `errors.py`）：

| 值 | 含义 |
|---|---|
| `REPORT_PARSE_UNWIRED` | 该来源没登记解析器。#9 交付期只有 `ONLINE` 有实现，导入的报告因此带着它进待复核，#11 上线后点一次"重新解析"就补算 |
| `REPORT_PARSE_INVALID_CONTENT` | 结构不完整：正文不是对象、章节容器形状不对、必填章节缺席、章节键长度非法 |
| `REPORT_PARSE_FILE_UNREADABLE` | 原件读不出来（对象存储里没有这个键，或下载失败）。#9 只在契约里留出这个值，产生它的是 #11 |
| `REPORT_PARSE_FAILED` | 解析器抛了没预料到的异常，堆栈进日志不进响应 |

是否重投由解析器逐次标 `ParseOutcome.retryable`，**#9 内置的失败一律不重投**：结构问题要教师或学生
先改，队列自己转圈只会烧预算。留给 #11 的正是另一类——版面还原撞上对象存储抖动值得退避重试，
而"这份 PDF 根本不是报告"重试一百次也是那个结果。预算耗尽或不可重试的失败仍然让报告进
`AWAITING_REVIEW` 并留下异常行，失败也因此看得见、处理得了。

`ImportItemFailure`（逐条失败，随 `data.failed_items` 回给发起导入的教师）：

| 值 | 含义 |
|---|---|
| `REPORT_IMPORT_STUDENT_NOT_FOUND` | 学号在 `users` 里查不到人 |
| `REPORT_IMPORT_NOT_ENROLLED` | 这个人不在该实验任务的下发班级名单里 |
| `REPORT_IMPORT_STATE_LOCKED` | 目标报告已 `CONFIRMED`/`PUBLISHED`：已定论的结论不能被一次导入顶掉 |
| `REPORT_IMPORT_DUPLICATE` | 同一个批次里这个学号出现了两次 |

## 教学组织（`TEACHING_`，#7 已实现，定义在 `app/modules/teaching/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `TEACHING_COURSE_NOT_FOUND` | 404 | 课程不存在 | `{"course_id": 3}` |
| `TEACHING_COURSE_CODE_TAKEN` | 409 | 课程编号已存在 | `{"code": "EE101"}` |
| `TEACHING_COURSE_IN_USE` | 409 | 课程下仍有教学班或实验任务，不能删除 | `{"course_id": 3}` |
| `TEACHING_CLASS_NOT_FOUND` | 404 | 教学班不存在 | `{"class_id": 12}` |
| `TEACHING_CLASS_NAME_TAKEN` | 409 | 同一课程下已存在同名教学班 | `{"course_id": 3, "name": "..."}` |
| `TEACHING_CLASS_HAS_ACTIVE_TASKS` | 409 | 教学班仍有在册成员、关联文件或已下发实验任务，不能删除 | `{"class_id": 12, "reason": "..."}` |
| `TEACHING_MEMBER_INVALID` | 400 | 成员列表中存在不存在或角色不匹配的账号 | `{"invalid_user_ids": [...]}` |

## 实验任务（`EXPERIMENT_`，#7 已实现，定义在 `app/modules/experiments/errors.py`）

| code | HTTP | 含义 | `details` |
|---|---|---|---|
| `EXPERIMENT_NOT_FOUND` | 404 | 实验任务不存在 | `{"experiment_id": 5}` |
| `EXPERIMENT_TITLE_TAKEN` | 409 | 同一课程下已存在同名实验任务 | `{"course_id": 3, "title": "..."}` |
| `EXPERIMENT_STATE_INVALID` | 409 | 实验任务当前状态不允许该操作（如非草案删除、已归档下发） | `{"experiment_id": 5, "status": "PUBLISHED", "action": "delete"}` |
| `EXPERIMENT_NOT_PUBLISHED` | 409 | 预留：实验任务尚未发布 | `{"experiment_id": 5}` |
| `EXPERIMENT_TEMPLATE_NOT_FOUND` | 404 | 该实验任务还没有报告模板 | `{"experiment_id": 5}` |
| `EXPERIMENT_TEMPLATE_UNCONFIRMED` | 409 | 没有可确认的模板草案，或下发前尚未确认模板 | `{"experiment_id": 5}` |
| `EXPERIMENT_MATERIAL_NOT_FOUND` | 404 | 实验材料不存在 | `{"experiment_id": 5, "material_id": 9}` |
| `EXPERIMENT_MATERIAL_FILE_INVALID` | 400 | 关联文件类别不是 `MATERIAL` | `{"file_id": 43}` |
| `EXPERIMENT_PUBLISH_CLASSES_INVALID` | 400 | 下发班级不存在或不属于该实验所属课程 | `{"class_ids": [12]}` |

## 模块命名空间（待对应任务定稿）

| 前缀 | 归属模块 / 任务 | 预留示例 |
|---|---|---|
| `USER_` | `users` #31 | `USER_IMPORT_PARTIAL_FAILED`（#6 已定稿的三个码见上节） |
| `TEACHING_` | `teaching` #7、#31 | 已定稿的七个码见上节 |
| `EXPERIMENT_` | `experiments` #7、#13 | `EXPERIMENT_NOT_FOUND`、`EXPERIMENT_MATERIALS_MISSING`、`EXPERIMENT_DRAFT_NOT_FOUND`、`EXPERIMENT_DRAFT_LOCKED`、`EXPERIMENT_DRAFT_UNCERTAIN`、`EXPERIMENT_TEMPLATE_NOT_FOUND`、`EXPERIMENT_TEMPLATE_UNCONFIRMED`、`EXPERIMENT_UNDERSTANDING_JOB_NOT_FOUND`、`EXPERIMENT_TITLE_TAKEN`、`EXPERIMENT_STATE_INVALID`、`EXPERIMENT_NOT_PUBLISHED`、`EXPERIMENT_MATERIAL_NOT_FOUND`、`EXPERIMENT_MATERIAL_FILE_INVALID`、`EXPERIMENT_PUBLISH_CLASSES_INVALID` |
| `REPORT_` | `reports` #9、#24 | 已定稿的十三个码见上节；#24 的辅助检查若需要新码，沿用 `REPORT_CHECK_` 子前缀 |
| `FILE_` | `files` #8 | 已定稿，见上节 |
| `AI_` | `ai_review` #11–#15 | `AI_PROVIDER_UNAVAILABLE`、`AI_PROVIDER_TIMEOUT`、`AI_STRUCTURED_OUTPUT_INVALID`、`AI_EVIDENCE_INSUFFICIENT`、`AI_COST_LIMIT_EXCEEDED`、`AI_REPORT_NOT_FOUND`、`AI_REPORT_VERSION_NOT_FOUND`、`AI_RUBRIC_VERSION_MISSING`（#10 已定稿的 `AI_JOB_*`、#12 已定稿的适配层码与 #15 已定稿的 `AI_RUBRIC_*` 八个码见上节） |
| `REVIEW_` | `review` #16 | 已定稿的十一个码见上节 |
| `GRADE_` | `grades` #16、#17 | #16 的 `GRADE_PUBLICATION_*`（含 #17 补的 `GRADE_PUBLICATION_REPORT_CONFLICT`）与 `GRADE_REVIEW_NOT_CONFIRMED` 见复核节；#17 的 `GRADE_NOT_PUBLISHED`、`GRADE_EXPORT_*` 见导出节 |

## 特殊约定

- AI 无法可靠判断时不使用错误码，而是返回 `200` + 结果内的 `NEEDS_HUMAN_REVIEW` 不确定项；错误码只用于“请求失败”，不用于“评价结论”。
- 批量接口部分失败返回 `200` + `data.failed_items`；整体失败才用错误码。
- 校验类错误禁止逐字段自定义 code，统一 `COMMON_VALIDATION_ERROR`，字段问题放 `details.fields`。
