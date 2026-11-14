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
| `files`（待 #8 登记进注册表） | `/files` | #8 |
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
| `POST /api/v1/users/import` | 批量导入学生账号 |

## 4. 课程与教学班（#7、#31）

| 方法与路径 | 用途 |
|---|---|
| `GET/POST /api/v1/teaching/courses` | 课程列表与创建 |
| `GET/PATCH/DELETE /api/v1/teaching/courses/{course_id}` | 课程详情、修改、删除 |
| `GET/POST /api/v1/teaching/classes` | 教学班列表与创建 |
| `GET/PATCH/DELETE /api/v1/teaching/classes/{class_id}` | 教学班维护 |
| `PUT /api/v1/teaching/classes/{class_id}/students` | 全量设置班级学生名单 |
| `GET /api/v1/teaching/classes/{class_id}/students` | 班级学生名册 |

## 5. 实验任务与报告模板（#7、#13）

| 方法与路径 | 用途 |
|---|---|
| `GET/POST /api/v1/experiments` | 实验任务列表与创建 |
| `GET/PATCH/DELETE /api/v1/experiments/{experiment_id}` | 任务详情、修改、删除 |
| `POST /api/v1/experiments/{experiment_id}/materials` | 登记课件与指导材料（配合 #8 上传） |
| `GET /api/v1/experiments/{experiment_id}/materials` | 材料清单 |
| `POST /api/v1/experiments/{experiment_id}/template-drafts` | 触发 AI 生成模板草案（#13，异步 202） |
| `GET /api/v1/experiments/{experiment_id}/template` | 当前模板 |
| `PUT /api/v1/experiments/{experiment_id}/template` | 教师修改模板 |
| `POST /api/v1/experiments/{experiment_id}/template/confirm` | 教师确认模板 |
| `POST /api/v1/experiments/{experiment_id}/publish` | 下发任务与学生可见范围 |

## 6. 报告编写、提交与版本（#9）

| 方法与路径 | 用途 |
|---|---|
| `GET /api/v1/reports?experiment_id=&status=&page=` | 教师端报告列表 |
| `POST /api/v1/reports` | 学生按模板创建报告草稿 |
| `GET /api/v1/reports/{report_id}` | 报告详情（含结构化内容） |
| `PATCH /api/v1/reports/{report_id}/draft` | 保存草稿内容（自动保存高频，需限流） |
| `POST /api/v1/reports/{report_id}/checks` | 格式与完整性辅助检查（#24） |
| `POST /api/v1/reports/{report_id}/submit` | 提交，带 `Idempotency-Key` |
| `GET /api/v1/reports/{report_id}/versions` | 版本历史 |
| `POST /api/v1/reports/import` | 教师单份/批量导入已有报告 |
| `GET /api/v1/reports/anomalies` | 未提交、重复提交、解析异常集中处理视图 |

报告状态机枚举由 #9 定稿后写入 `docs/api-conventions.md` 第 13 节。

## 7. 文件服务（#8）

| 方法与路径 | 用途 |
|---|---|
| `POST /api/v1/files/uploads` | 初始化上传，返回 `upload_id` 与直传地址或代理入口 |
| `PUT /api/v1/files/uploads/{upload_id}` | 代理方式下上传二进制 |
| `POST /api/v1/files/uploads/{upload_id}/complete` | 完成上传并落元数据，返回 `file_id` |
| `GET /api/v1/files/{file_id}/download-url` | 签名下载地址 |
| `GET /api/v1/files/{file_id}/preview-url` | 预览地址（PDF/图片） |

## 8. AI 评阅任务与结果（#10–#15）

| 方法与路径 | 用途 |
|---|---|
| `POST /api/v1/ai-reviews/jobs` | 发起单份或批量评阅（202 + `job_id`） |
| `GET /api/v1/ai-reviews/jobs/{job_id}` | 任务状态与进度快照 |
| `GET /api/v1/ai-reviews/jobs/{job_id}/events` | SSE 进度流（格式见规范第 9 节） |
| `GET /api/v1/ai-reviews/reports/{report_id}/result` | AI 建议分、维度分与总评 |
| `GET /api/v1/ai-reviews/reports/{report_id}/evidence` | 证据引用（文字/表格/图片位置） |
| `GET /api/v1/ai-reviews/reports/{report_id}/uncertainties` | 需人工复核项 |
| `GET/POST /api/v1/ai-reviews/rubrics` | 量规列表与创建（#15） |
| `GET/PUT/DELETE /api/v1/ai-reviews/rubrics/{rubric_id}` | 量规详情与修改 |
| `POST /api/v1/ai-reviews/rubrics/{rubric_id}/versions` | 量规新版本（#15） |
| `GET /api/v1/ai-reviews/rubrics/{rubric_id}/versions` | 量规历史版本 |

## 9. 教师复核与成绩确认（#16）

| 方法与路径 | 用途 |
|---|---|
| `GET /api/v1/reviews/queue?experiment_id=&mode=` | 复核队列，`mode` 为 `FULL`/`FOCUS` |
| `GET /api/v1/reviews/reports/{report_id}` | 报告 + AI 草案 + 证据聚合视图 |
| `PUT /api/v1/reviews/reports/{report_id}/dimension-scores` | 调整维度分数 |
| `POST /api/v1/reviews/reports/{report_id}/comments` | 补充批语 |
| `POST /api/v1/reviews/reports/{report_id}/confirm` | 确认评价，写入修改记录 |
| `POST /api/v1/reviews/batches/{batch_id}/publish` | 批量发布成绩 |

## 10. 成绩与教学分析（#17）

| 方法与路径 | 用途 |
|---|---|
| `GET /api/v1/grades/me` | 学生本人成绩与反馈 |
| `GET /api/v1/grades/experiments/{experiment_id}/summary` | 班级成绩汇总与维度表现 |
| `GET /api/v1/grades/experiments/{experiment_id}/distribution` | 分布数据（#30 图表） |
| `POST /api/v1/grades/exports` | 创建导出任务（202 + 文件下载入口） |
| `GET /api/v1/grades/exports/{export_id}` | 导出状态与下载地址 |

---

## 11. 示例：一次完整的批量评阅交互

```http
POST /api/v1/ai-reviews/jobs
Authorization: Bearer <teacher-token>
Idempotency-Key: 7d2a1e9c-2f31-4b6a-9c11-0d5e7f1a3b22
Content-Type: application/json

{ "experiment_id": 12, "report_ids": [18, 19, 20], "rubric_id": 5 }
```

```http
HTTP/1.1 202 Accepted
X-Request-ID: 3c9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b

{
  "code": "OK",
  "message": "评阅任务已受理",
  "data": { "job_id": "8891", "total": 3, "status": "QUEUED" },
  "request_id": "3c9f0a1b2c3d4e5f6a7b8c9d0e1f2a3b"
}
```

```http
GET /api/v1/ai-reviews/jobs/8891/events
Accept: text/event-stream
Authorization: Bearer <teacher-token>
```

```text
event: progress
data: {"job_id":"8891","stage":"MODEL_CALL","progress":62,"message":"第 2/3 份正在生成维度评价","updated_at":"2026-11-13T14:02:11.000Z"}
```

## 12. 示例：状态冲突错误

```http
POST /api/v1/reports/18/submit
Idempotency-Key: 9a8b7c6d-...

HTTP/1.1 409 Conflict
{
  "code": "REPORT_ALREADY_SUBMITTED",
  "message": "该报告已提交，如需修改请先撤回",
  "data": null,
  "details": { "submitted_at": "2026-11-13T14:00:02.000Z" },
  "request_id": "..."
}
```

`REPORT_ALREADY_SUBMITTED` 由 #9 在 `modules/reports/errors.py` 定义并登记到 [error-codes.md](error-codes.md)。
