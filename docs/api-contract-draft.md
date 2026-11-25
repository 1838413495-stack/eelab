# REST 契约草案 v0

**用途**：issue #4 交付的端点清单，让 #19 前端与 #12 AI 线在后端业务接口实现前就能并行搭建请求层与原型。
**状态**：草案。每条端点由“定稿任务”负责最终确定字段与状态码，改动需回写本文档并遵循 [api-conventions.md](api-conventions.md) 的变更规则。

已实现的接口如下，其余均为待实现清单：

| 接口 | 状态 |
|---|---|
| `GET /healthz`、`GET /readyz` | 已实现 |
| `GET /api/v1/meta` | 已实现 |
| `POST /auth/login`、`POST /auth/logout`、`GET /auth/me` | #6 已实现 |
| `GET/POST /users`、`GET/PATCH /users/{user_id}`、`PATCH /users/{user_id}/role` | #6 已实现；批量导入归 #31 |
| `GET/POST /teaching/courses*`、`GET/POST /teaching/classes*`、`PUT/GET /teaching/classes/{class_id}/students`、`PUT /teaching/classes/{class_id}/teachers` | #7 已实现（课程、教学班、任课教师与名册同步） |
| `GET/POST /experiments*`、`/experiments/{experiment_id}/materials*`、`GET/PUT /template`、`POST /template/confirm`、`POST /publish` | #7 已实现（任务、材料关联、手工模板确认与下发）；AI 草案生成 `template-drafts` 归 #13 |
| `POST /ai-reviews/jobs`、`GET /ai-reviews/jobs/{job_id}`、`GET /ai-reviews/jobs/{job_id}/events`、`POST /ai-reviews/jobs/{job_id}/resume` | #10 已实现（受理、快照、SSE 进度流、中断恢复）；评阅结果与量规归 #11–#15 |
| `POST/PATCH/GET /reports*`、`POST /reports/import`、`GET /reports/anomalies`、`GET /reports/roster-gaps` | #9 已实现（编写、提交、版本、导入、异常与未提交名单）；解析原件归 #11，辅助检查归 #24 |
| 其余全部 | 草案 |

---

## 1. 模块与前缀

| 模块 | 前缀 | 定稿任务 |
|---|---|---|
| `auth` | `/auth` | #6 |
| `users` | `/users` | #6、#31 |
| `teaching` | `/teaching` | #7、#31 |
| `experiments` | `/experiments` | #7、#13 |
| `reports` | `/reports` | #9 |
| `files` | `/files` | #8（横切模块，注册在业务模块之后） |
| `audit` | `/operation-logs` | #31（只读查询，写入口仍在各业务模块） |
| `ai_review` | `/ai-reviews` | #10–#15 |
| `review` | `/reviews` | #16 |
| `grades` | `/grades` | #17 |

## 2. 认证与会话（#6）

| 方法与路径 | 用途 | 成功码 |
|---|---|---|
| `POST /api/v1/auth/login` | 账号登录，签发 Bearer Token | 200 |
| `POST /api/v1/auth/logout` | 注销当前会话 | 204 |
| `GET /api/v1/auth/me` | 当前用户身份、角色与可见教学范围 | 200 |

`POST /auth/login` 请求体 `{"login", "password"}`，`login` 接受学号或邮箱；响应 `data` 为
`{"token", "token_type": "Bearer", "expires_at", "user"}`。令牌是不透明随机串，**没有刷新接口**：
过期或吊销后 `AUTH_SESSION_EXPIRED`，前端据此回到登录页。

`GET /auth/me` 响应 `data` 至少含：`user_id`、`name`、`role`（`STUDENT`/`TEACHER`/`ADMIN`）、`class_ids`、`course_ids`。#20 的登录页与路由守卫直接依赖该结构；`ADMIN` 的两个数组为空，表示"不限范围"。字段以 `docs/api/openapi.json` 为准。

## 3. 用户与角色（#6、#31）

| 方法与路径 | 用途 |
|---|---|
| `GET /api/v1/users?role=&class_id=&page=` | 分页查询用户 |
| `POST /api/v1/users` | 管理员创建用户 |
| `GET /api/v1/users/{user_id}` | 用户详情 |
| `PATCH /api/v1/users/{user_id}` | 修改姓名、状态等 |
| `PATCH /api/v1/users/{user_id}/role` | 变更角色（留痕） |
| `POST /api/v1/users/import` | 批量导入学生账号（#31 明确不做，学生账号逐个创建） |

## 3.1 操作记录（#31）

| 方法与路径 | 用途 |
|---|---|
| `GET /api/v1/operation-logs?actor_user_id=&action=&target_type=&target_id=&page=` | 管理员只读查询跨模块审计记录，时间倒序 |

`operation_logs` 表与各业务模块内的写入保持不变；本端点只负责按条件分页读取，并批量回填操作人姓名与角色。学生与教师访问返回 `403 AUTH_FORBIDDEN`。

## 4. 课程与教学班（#7 已实现，#31 补充运维视图）

| 方法与路径 | 用途 |
|---|---|
| `GET/POST /api/v1/teaching/courses` | 课程列表与创建 |
| `GET/PATCH/DELETE /api/v1/teaching/courses/{course_id}` | 课程详情、修改、删除 |
| `GET/POST /api/v1/teaching/classes` | 教学班列表与创建 |
| `GET/PATCH/DELETE /api/v1/teaching/classes/{class_id}` | 教学班维护 |
| `PUT /api/v1/teaching/classes/{class_id}/teachers` | 全量设置班级任课教师 |
| `PUT /api/v1/teaching/classes/{class_id}/students` | 全量设置班级学生名单 |
| `GET /api/v1/teaching/classes/{class_id}/students` | 班级学生名册 |

## 5. 实验任务与报告模板（#7 已实现，#13 补充 AI 草案生成）

| 方法与路径 | 用途 |
|---|---|
| `GET/POST /api/v1/experiments` | 实验任务列表与创建 |
| `GET/PATCH/DELETE /api/v1/experiments/{experiment_id}` | 任务详情、修改、删除 |
| `POST /api/v1/experiments/{experiment_id}/materials` | 登记课件与指导材料（配合 #8 上传） |
| `GET /api/v1/experiments/{experiment_id}/materials` | 材料清单 |
| `DELETE /api/v1/experiments/{experiment_id}/materials/{material_id}` | 移除材料登记 |
| `POST /api/v1/experiments/{experiment_id}/template-drafts` | 触发 AI 生成任务理解与模板草案（#13，异步 202，见 [task-understanding-contract.md](task-understanding-contract.md)） |
| `GET /api/v1/experiments/{experiment_id}/template-drafts/jobs/{job_id}` | 查询任务理解作业状态（#13） |
| `GET /api/v1/experiments/{experiment_id}/template-drafts` | 获取任务理解与模板草案（#13） |
| `PUT /api/v1/experiments/{experiment_id}/template-drafts` | 教师修改并保存任务理解草案（#13） |
| `POST /api/v1/experiments/{experiment_id}/template-drafts/confirm` | 教师确认任务理解草案与模板（#13） |
| `GET /api/v1/experiments/{experiment_id}/template` | 当前模板（#13） |
| `PUT /api/v1/experiments/{experiment_id}/template` | 教师修改模板（#13） |
| `POST /api/v1/experiments/{experiment_id}/template/confirm` | 教师确认模板（#13） |
| `POST /api/v1/experiments/{experiment_id}/publish` | 下发任务与学生可见范围 |

## 6. 报告编写、提交与版本（#9 已实现）

| 方法与路径 | 用途 | 成功码 |
|---|---|---|
| `POST /api/v1/reports` | 学生按实验任务开一份报告（一人一实验一份，重复调用返回同一行） | 201 |
| `GET /api/v1/reports?experiment_id=&status=&source=&has_anomaly=&page=` | 报告列表（学生看自己、教师看下发范围、管理员看全部） | 200 |
| `GET /api/v1/reports/{report_id}` | 报告详情：最新一版正文 + 未处理异常 | 200 |
| `PATCH /api/v1/reports/{report_id}/draft` | 自动保存（两道闸：429 限流 + 草稿合并窗口） | 200 |
| `POST /api/v1/reports/{report_id}/submit` | 提交，钉一个不可变快照并投递解析，可带 `Idempotency-Key` | 200 |
| `POST /api/v1/reports/{report_id}/withdraw` | 学生撤回（只对未进管线的报告开放） | 200 |
| `POST /api/v1/reports/{report_id}/rollback` | 回到某一版：复制成新版本，历史不删 | 200 |
| `POST /api/v1/reports/{report_id}/return` | 教师退回学生修改 | 200 |
| `POST /api/v1/reports/{report_id}/confirm` | 教师确认结论（只认 `AWAITING_REVIEW`） | 200 |
| `POST /api/v1/reports/{report_id}/reparse` | 重新解析：送回队列并清零重试预算 | 202 |
| `GET /api/v1/reports/{report_id}/versions` | 版本历史（只有元信息，不带正文） | 200 |
| `GET /api/v1/reports/{report_id}/versions/{version}` | 某一版的正文（提交快照可回放） | 200 |
| `GET /api/v1/reports/{report_id}/events` | 流转轨迹，投影自 `operation_logs` | 200 |
| `POST /api/v1/reports/import` | 教师单份/批量导入与历史报告导入，可带 `Idempotency-Key` | **200** |
| `GET /api/v1/reports/import/batches/{batch_id}` | 批次历史与逐条结果 | 200 |
| `GET /api/v1/reports/anomalies?kind=&status=&experiment_id=&report_id=` | 异常集中视图（重复提交、解析失败两类） | 200 |
| `POST /api/v1/reports/anomalies/{anomaly_id}/resolve` | 标记异常已处理（异常行不删） | 200 |
| `GET /api/v1/reports/roster-gaps?experiment_id=` | 未提交名单：下发班级在册名单减有效提交 | 200 |

字段、状态机八值与全部边、幂等与导入的两层闸门、解析接缝口径见
[api-conventions.md](api-conventions.md) 第 13 节；错误码见 [error-codes.md](error-codes.md)。
本节只留三条最容易记错的：

- `POST /reports/import` 用 **200** 而不是 201：响应体是这批的处理结果（含逐条失败原因），
  部分失败不改变"这批我们收下了"这件事。
- 草案里的 `POST /reports/{report_id}/checks`（格式与完整性辅助检查）**不属于 #9**，
  仍归 #24；#9 交付的解析接缝（`modules/reports/parsing.py`）只做结构校验，不产生检查结论。
- 报告的 `source` 只有 `ONLINE`/`IMPORTED` 两值，`import_batch_id` 只在导入来的报告上非空；
  教师导入一份学生已开的 `DRAFT` 时 `source` 会跟着交付物变成 `IMPORTED`——真相在文件里。

## 7. 文件服务（#8）

| 方法与路径 | 用途 | 成功码 |
|---|---|---|
| `POST /api/v1/files/uploads` | 初始化上传：落一行 `PENDING` 元数据并返回上传计划 | 201 |
| `PUT /api/v1/files/uploads/{upload_id}` | 代理方式下上传裸二进制，一次调用即完成 | 200 |
| `POST /api/v1/files/uploads/{upload_id}/complete` | 直传收尾：`HEAD` 核对大小后转 `READY` | 200 |
| `GET /api/v1/files/{file_id}/download-url` | 签名下载地址（`Content-Disposition: attachment`） | 200 |
| `GET /api/v1/files/{file_id}/preview-url` | 签名预览地址（`inline`，仅 PDF 与浏览器可渲染的图片） | 200 |

与草案的偏差，已回写规范第 10 节：

- `upload_id` 就是 `file_id`：初始化即建元数据行，不再引入第二个只描述同一对象的 ID。草案里
  "先拿 `upload_id`、`complete` 之后才出 `file_id`"的两段式没有保留。
- 上传计划带 `mode`（`DIRECT`/`PROXY`）与必须照发的 `headers`：两种方式由服务端按大小判定，调用方不选。
  代理上传因此不需要再调 `complete`。
- 不提供 `GET /api/v1/files/{file_id}` 这类元数据查询接口。业务侧的文件由各归属模块在自己的响应里
  内联 `file_id` 与展示字段（#7 课件、#11 导出、#29 证据），避免出现第二个"谁有权看这份文件"的判定入口；
  跨模块要判读取范围时复用 `FileService.readable`。
- `url` 与 `expires_at` 只出现在上传计划与两个 `-url` 接口里，不混进可缓存的元数据响应。

## 8. AI 评阅任务与结果（#10–#15）

| 方法与路径 | 用途 | 状态 |
|---|---|---|
| `POST /api/v1/ai-reviews/jobs` | 受理一批报告的评阅（202 + 任务快照） | #10 已实现；四段流水线自 #15 起全部登记（#11 解析/证据 + #15 模型评分/聚合落库） |
| `POST /api/v1/ai-reviews/reports/{report_id}/evidence-jobs` | 发起固定报告版本的多模态证据分析与数值核验（202 + 任务快照） | #14 已实现 |
| `GET /api/v1/ai-reviews/jobs/{job_id}` | 任务状态与进度快照 | #10 已实现 |
| `GET /api/v1/ai-reviews/jobs/{job_id}/events` | SSE 进度流（格式见规范第 9 节） | #10 已实现 |
| `POST /api/v1/ai-reviews/jobs/{job_id}/resume` | 中断恢复：只重放确实没人管了的行 | #10 已实现 |
| `GET /api/v1/ai-reviews/reports/{report_id}/result` | AI 建议分、维度分与总评（`scores[]`，形状见 evidence-schema 第 4/5 节） | #15 已实现（#14 交付证据摘要；`?result_id=` 回看历史） |
| `GET /api/v1/ai-reviews/reports/{report_id}/evidence` | 证据引用 `PageData[Evidence]`，支持 `dimension_id`/`kind`/`report_version` | #15 已实现（分页与过滤按出参冻结文档第 5 节） |
| `GET /api/v1/ai-reviews/reports/{report_id}/uncertainties` | 需人工复核项 `PageData[Uncertainty]`，支持 `status`/`severity`/`report_version` | #15 已实现（`severity` 降序按 HIGH→MEDIUM→LOW） |
| `GET/POST /api/v1/ai-reviews/rubrics` | 量规列表（分页 + `experiment_id`/`course_id`/`status` 过滤）与创建 | #15 已实现 |
| `GET/PUT/DELETE /api/v1/ai-reviews/rubrics/{rubric_id}` | 量规详情与修改；`DELETE` 为归档（204），历史结果的维度引用不悬空 | #15 已实现 |
| `POST /api/v1/ai-reviews/rubrics/{rubric_id}/versions` | 量规新版本（草案；`dimensions` 省略时复制最近一版，首版落默认五维） | #15 已实现 |
| `GET /api/v1/ai-reviews/rubrics/{rubric_id}/versions` | 量规历史版本 | #15 已实现 |
| `GET /api/v1/ai-reviews/rubrics/{rubric_id}/versions/{version}` | 版本详情（含维度与检查项） | #15 已实现 |
| `POST /api/v1/ai-reviews/rubrics/{rubric_id}/versions/{version}/confirm` | 教师确认量规版本：草案生效、旧生效版本转 `SUPERSEDED` | #15 已实现 |

与草案的两处偏差，已回写规范第 9 节：

- 任务标识是 `data.id`（标准资源沿用 `ID` 约定），不是草案里的 `data.job_id`。
- 请求体不带 `experiment_id`：实验任务由报告反推并要求全体一致，入参是 `report_ids`（1..500）+ 可选 `rubric_version_id`。

### 8.1 真供应商运行基线（#72 实测，单供应商样本 n=5）

链路 `POST /ai-reviews/jobs → SSE 进度 → 结果落库 → 教师复核 → 确认 → 发布`
对真实模型供应商跑通 5 份真实报告，5/5 成功、0 重试、0 限流（详见 issue #72 的联调记录）。
数字来自 deepseek 系模型经 OpenAI 兼容中转的一次样本，**只作配置起点，不是通用结论**：

- 单次 `MODEL_CALL` 延迟：min 10.4s / 中位 22.3s / max 32.1s；一份报告一次调用。
- token 用量：合计输入 34,615 / 输出 14,363，即约 6.9k 输入 + 2.9k 输出每份；
  输入量与报告文件大小不成正比（解析后只送证据文本）。
- `CELERY_ITEM_STALE_AFTER_S=900` 相对真实延迟有充足余量，可维持。
- `CELERY_REVIEW_RATE_LIMIT`：本轮未触发 429；按供应商 RPM 上限的 60–80% 设定，
  换供应商/模型必须重新实测，不能沿用本值。
- 成本：`AI_*_COST_PER_MILLION_TOKENS` 演示环境保持 0（中转计费与官方不同），
  生产按账单回填后 `estimated_cost` 列才有意义；它只是统计口径，不是扣费凭证。
- 复现命令与口径见 `docs/ai-live-integration.md` 与 `deploy/scripts/live_ai_review.py`。

## 9. 教师复核与成绩确认（#16）

| 方法与路径 | 用途 | 状态 |
|---|---|---|
| `POST /api/v1/reviews/reports/{report_id}/start` | 开始/恢复本人复核会话（`{"mode": "FULL" \| "FOCUS"}`） | #16 已实现 |
| `GET /api/v1/reviews/queue?experiment_id=&mode=&page=&page_size=` | 复核队列，`FOCUS` 只列有 `HIGH`/`MEDIUM` 未决疑点或 `NEEDS_HUMAN_REVIEW` 维度的报告 | #16 已实现 |
| `GET /api/v1/reviews/reports/{report_id}` | 聚合视图：报告头 + `ai_result`（字段不改名，内嵌 #15 第 5 节三份数据）+ 教师分 + 批语 + **确认闸门 `gate`** | #16 已实现 |
| `PUT /api/v1/reviews/reports/{report_id}/dimension-scores` | 全量提交启用维度教师分（PUT 语义，缺维度 400）；覆盖 AI 分必须带 `reason` | #16 已实现 |
| `POST /api/v1/reviews/reports/{report_id}/comments` | 补充批语（可挂维度/章节，`visibility` 默认 `STUDENT`） | #16 已实现 |
| `POST /api/v1/reviews/reports/{report_id}/uncertainties/{uncertainty_id}/resolve` | 疑点裁决：`ACCEPTED`/`OVERRIDDEN`（evidence-schema 3.2，教师专属） | #16 已实现 |
| `POST /api/v1/reviews/reports/{report_id}/confirm` | 确认评价：闸门全绿 + 服务端重算总分 + 报告推进 `CONFIRMED` | #16 已实现 |
| `POST /api/v1/reviews/batches` | 建发布草稿：逐份校验最新复核已确认并**当场冻结分数快照**，可带 `Idempotency-Key` | #16 已实现 |
| `GET /api/v1/reviews/batches/{batch_id}` | 批次详情与逐份快照 | #16 已实现 |
| `POST /api/v1/reviews/batches/{batch_id}/publish` | 批量发布成绩：批次 `DRAFT → PUBLISHED`，报告推进 `CONFIRMED → PUBLISHED`（同一事务） | #16 已实现 |
| `POST /api/v1/reviews/batches/{batch_id}/revoke` | 撤回发布：只动批次状态，历史快照原样保留 | #16 已实现 |

与草案的三处补充（不是偏差，是草案没写完的动作）：

- 会话入口 `start` 按教师幂等：重复调用拿回自己的 `IN_PROGRESS` 会话；不同教师各开各的，
  先确认者赢（条件更新），后来者拿 `REVIEW_ALREADY_CONFIRMED`。
- 确认前必查的闸门（`gate.reasons` 与 confirm 的 409 details 同源）：启用维度分齐全、
  分数不超维度满分、`HIGH + UNRESOLVED` 疑点清零、AI 结果与量规版本都还新鲜。
  总分由服务端按 `score/max_score × weight` 重算，客户端传什么都不采信。
- 发布是两步走（草稿 → 发布），因为验收要点"未经教师确认不发布成绩"要有一个可检查、
  可幂等重放的中间态；重发=新批次，不改旧快照。成绩读取/导出接口（`/grades/*`）见第 10 节。
- #17 落地后补的两处口径（发布动作本身不变，边界更紧）：快照行新增 `review_id`，钉住产生它的
  那次确认复核（维度分与批语都从这一行取，历史行由迁移按"最新一次 `CONFIRMED`"回填）；
  `publish` 拒绝与**其他生效批次**重叠的报告（`GRADE_PUBLICATION_REPORT_CONFLICT`），
  因为"每份报告至多一个生效批次"是统计不重复计数的前提。草稿仍可并存，撤回旧批次后即可发新的。

## 10. 成绩与教学分析（#17 已实现）

| 方法与路径 | 用途 | 状态 |
|---|---|---|
| `GET /api/v1/grades/me?page=&page_size=` | 学生本人成绩与反馈（`PageData`） | #17 已实现 |
| `GET /api/v1/grades/experiments/{experiment_id}/summary?class_id=&pass_ratio=` | 覆盖率 + 总分统计 + 维度表现 + 口径说明 | #17 已实现 |
| `GET /api/v1/grades/experiments/{experiment_id}/distribution?class_id=&pass_ratio=` | 分布数据（#30 图表）：固定 10 档 + 四分位 | #17 已实现 |
| `GET /api/v1/grades/experiments/{experiment_id}/common-issues?class_id=&pass_ratio=` | 共性问题归纳（确定性统计，不由模型生成结论） | #17 已实现 |
| `POST /api/v1/grades/exports` | 受理导出任务：202 + `QUEUED`，可带 `Idempotency-Key` | #17 已实现 |
| `GET /api/v1/grades/exports/{export_id}` | 导出状态；`SUCCEEDED` 时同框返回签名下载地址与有效期 | #17 已实现 |

教师端三个分析接口要 `TEACHER`/`ADMIN` 且实验在可见范围内；`/grades/me` 只认 `STUDENT`。
越界一律 `AUTH_FORBIDDEN`（403），与 #6/#8/#16 同一口径。

### 10.1 统计口径（唯一实现点 `backend/app/modules/grades/stats.py`）

口径随响应回显在 `definitions` 里，前端展示"这个数怎么算的"时直接引用，不要各自转述；
改口径必须同时改 `stats.DEFINITIONS` 与本节。

- **总体**：每份报告取当前**生效发布批次**（`PUBLISHED`）的快照行；同报告多批次时取最新一次发布。
  草稿与已撤回批次不计入。统计与导出共用同一条取数函数，两边看到的"生效成绩"必然一致。
- **比例**：跨量规版本一律比 `score / 满分`。总分满分取 `rubric_versions.total_score`；
  维度满分取 `rubric_dimensions.max_score`，缺省按权重推导（`total_score × weight_percent / 100`）。
  满分为 0 的快照不参与统计（不是除零错误）。
- **均值/标准差**：算术平均；标准差是**总体标准差**（`pstdev`，一个班就是总体，不是抽样）。
- **中位数与四分位**：`statistics.quantiles(method="inclusive")` 的第 2/1/3 分位；
  只有一个个体时三者都等于它自己。
- **及格**：`ratio >= pass_ratio`。`pass_ratio` 是查询参数，默认 `0.6`，取值 `[0, 1]`（越界 422），
  原样回显在响应里；`common-issues` 的弱项判定用同一条线。
- **分档**：固定 10 档（步长 10%），**含下不含上**，100% 落最后一档；无样本时 10 个 0 档照发。
- **维度分组**：按（量规版本, 维度）分组，跨版本不合并——同名 `key` 在不同版本里可能不同义。
  `low_share` = 比例低于及格线的份额；`override_share` = 教师改分（`is_overridden`）的份额。
- **数值出口**：统计量四舍五入到 4 位小数输出 `float`（图表用）；逐生分数保持两位小数原值。
  空总体返回 `count=0` + 统计量全 `null`，不是错误。

### 10.2 响应字段

`summary`：`experiment_id`、`class_id`、`pass_ratio`、`definitions`、
`coverage{roster_count, submitted_count, confirmed_count, published_count}`、
`totals{count, mean, median, std_dev, min_score, max_score, q1, q3, pass_count, pass_rate}`、
`dimensions[]{rubric_version_id, rubric_version_number, dimension_id, dimension_key, dimension_name,
weight_percent, count, mean_ratio, low_share, override_share}`。
覆盖率的分母是**下发班级的在册学生**（`class_id` 给了就只算那个班），`confirmed_count` 含 `PUBLISHED`。

`distribution`：`bins[]{lower_percent, upper_percent, count}`（恒 10 项）+ 同结构 `totals`。

`common-issues`：`low_dimensions[]`（`mean_ratio < pass_ratio`，按比例升序取前 5）、
`frequent_uncertainties[]{code, count, share, sample_reason}`（`count` 去重到报告，`code` 取自
evidence-schema 3.1 的封闭集合，按热度降序）、`recent_comments[]{student_name, dimension_key,
section_key, content, created_at}`（最近 20 条，**只含 `STUDENT` 可见批语**）。

`/grades/me` 每项：`publication_id`、`experiment_id`、`experiment_title`、`course_id`、`report_id`、
`report_title`、`total_score`、`rubric_total_score`、`published_at`、
`dimensions[]{key, name, score, max_score, weight_percent}`、`comments[]{section_key, content}`。
维度分是**教师确认分**；AI 建议分、置信度、疑点与 `TEACHER_ONLY` 批语都不出现在学生视图里。
未发布、已撤回的报告一律不可见（列表为空，不是 403）。

### 10.3 异步导出

`POST /grades/exports` 请求体：`{experiment_id, class_id?, format?: "XLSX"|"CSV"（默认 XLSX）,
include_comments?: bool（默认 false）}`。范围就是 10.1 的生效发布快照，**不提供导出未确认草稿**。

- 受理即返回 202 + `QUEUED`，任务投递到既有 `default` 队列（不新增队列，`-Q` 不用改）。
  响应里没有下载地址：签名地址只出现在 `SUCCEEDED` 后的取用响应里（api-conventions 第 10 节）。
- `Idempotency-Key` 与发布批次同款：同键同人拿回同一个任务且不重复投递；同键他人 409。
- 行数上限 20000（超出 400，提示分班导出）；范围内没有生效成绩 409 `GRADE_NOT_PUBLISHED`。
- Worker 领取是条件更新（`QUEUED`，或 `RUNNING` 但 `started_at` 超过 stale 窗口），
  `attempts` 记在行上，重复投递不会渲染第二份产物。
- 失败落**终态** `FAILED` + `error_code`（存储不可达带 `COMMON_SERVICE_UNAVAILABLE`，
  其他渲染异常带 `GRADE_EXPORT_FAILED`），不在 Worker 里自动重试；恢复动作是教师换个幂等键重发。
- 产物经 `FileService.store_generated` 落库：`category=EXPORT`、`visibility=PRIVATE`、
  归属人=申请人，桶写失败则整行不落库。CSV 带 UTF-8 BOM，字符串单元格与表头统一做公式注入中和
  （`= + - @ \t \r` 前缀加 `'`）；XLSX 第二页「统计口径」随文件带走口径说明。
- `GET /grades/exports/{export_id}` 只有申请人或 `ADMIN` 可读；`SUCCEEDED` 时返回
  `download_url` + `expires_at`，其余状态两者为 `null`。

### 10.4 本节新增错误码

| code | HTTP | 触发 |
|---|---|---|
| `GRADE_PUBLICATION_REPORT_CONFLICT` | 409 | 发布的报告已在其他生效批次中（先撤回再发） |
| `GRADE_NOT_PUBLISHED` | 409 | 导出范围内没有生效发布的成绩 |
| `GRADE_EXPORT_NOT_FOUND` | 404 | 导出任务不存在 |
| `GRADE_EXPORT_IDEMPOTENCY_CONFLICT` | 409 | 幂等键已属于另一个人的导出任务 |
| `GRADE_EXPORT_LIMIT_EXCEEDED` | 400 | 超过单次导出行数上限 |
| `GRADE_EXPORT_FAILED` | —（终态码） | 导出渲染失败后写在导出行 `error_code` 上；查任务仍是 200 + `status=FAILED` |

`GRADE_EXPORT_NOT_READY`（#5 期预留）作废：提前取下载地址不是错误分支，200 + 状态字段即可表达。

---

## 11. 示例：一次完整的批量评阅交互（#10 已实现）

```http
POST /api/v1/ai-reviews/jobs
Authorization: Bearer <teacher-token>
Idempotency-Key: 7d2a1e9c-2f31-4b6a-9c11-0d5e7f1a3b22
Content-Type: application/json

{ "report_ids": [18, 19, 20], "rubric_version_id": 5 }
```

```http
HTTP/1.1 202 Accepted
X-Request-ID: 3c9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b

{
  "code": "OK",
  "message": "success",
  "data": {
    "id": 8891, "status": "QUEUED", "stage": "QUEUED", "progress": 0,
    "total": 3, "succeeded": 0, "failed": 0, "error_code": null,
    "started_at": null, "finished_at": null, "updated_at": "2026-11-13T14:02:01.000Z"
  },
  "request_id": "3c9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b"
}
```

同一个 `Idempotency-Key` 再点一次返回同一个 `data.id`，不会排第二遍队；换一份报告列表也一样——
**键代表这次动作，不代表这批报告**。

```http
GET /api/v1/ai-reviews/jobs/8891/events
Accept: text/event-stream
Authorization: Bearer <teacher-token>
```

```text
event: progress
data: {"id":8891,"status":"RUNNING","stage":"MODEL_CALL","progress":62,"total":3,"succeeded":1,"failed":0,"error_code":null,"started_at":"2026-11-13T14:02:05.000Z","finished_at":null,"updated_at":"2026-11-13T14:02:11.000Z","message":"已完成 2/3 份，模型评阅"}

: heartbeat

event: done
data: {"id":8891,"status":"COMPLETED","stage":"COMPLETED","progress":100,"total":3,"succeeded":3,"failed":0,"error_code":null,"started_at":"2026-11-13T14:02:05.000Z","finished_at":"2026-11-13T14:03:40.000Z","updated_at":"2026-11-13T14:03:40.000Z","message":"全部完成，共 3 份"}

```

连上第一帧就是当前状态，因此重连不需要先查一次快照；`done`/`failed` 之后服务端收线，客户端以事件名为停止条件。

```http
POST /api/v1/ai-reviews/jobs/8891/resume
Authorization: Bearer <teacher-token>

HTTP/1.1 202 Accepted
{
  "code": "OK",
  "message": "success",
  "data": { "job_id": 8891, "replayed": 2, "skipped_succeeded": 1, "skipped_in_flight": 0, "skipped_exhausted": 0, "status": "RUNNING" },
  "request_id": "..."
}
```

中断恢复的入口是给"批次跑到一半 Worker 挂了"准备的：正在算的行不动，只重排 `QUEUED`、预算内的 `FAILED`
和超过 `CELERY_ITEM_STALE_AFTER_S` 判定为卡死的行。没有可重放的行时返回 `409 AI_JOB_NOT_RESUMABLE`。

## 12. 示例：状态冲突错误（#9 已实现）

```http
POST /api/v1/reports/18/submit
Idempotency-Key: 9a8b7c6d-...

HTTP/1.1 409 Conflict
{
  "code": "REPORT_ALREADY_SUBMITTED",
  "message": "该报告已提交，如需修改请先撤回",
  "data": null,
  "details": {
    "report_id": 18,
    "status": "SUBMITTED",
    "submitted_at": "2026-11-13T14:00:02.000Z"
  },
  "request_id": "..."
}
```

`REPORT_ALREADY_SUBMITTED` 由 #9 在 `modules/reports/errors.py` 定义并登记到 [error-codes.md](error-codes.md)。
文案与 `details` 的三个键都是契约的一部分：前端据此显示"先撤回"的按钮，并把上次提交时间原样报出来。
