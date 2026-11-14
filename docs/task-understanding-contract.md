# 实验任务理解与模板草案服务契约（#13）

本文面向下游 #26（教师端任务理解审核）、#7（实验任务发布）与 #11（文档解析/OCR），冻结 #13 的服务边界、结构化字段与 HTTP 契约。

## 1. 职责与输入边界

- #13 **消费 #11 的结构化解析产物**（`ParsedMaterialDocument` / `ParsedMaterialBlock`），不直接解析 PDF/Word 原文。
- 所有模型推理经 `app.core.ai_gateway.ModelGateway.complete()` 执行（`operation="task.understand"`），供应商切换（如 OpenAI ↔ Anthropic）无需改业务代码。
- 模型输出必须严格满足 `ModelTaskUnderstandingOutput` JSON schema，且每个 `PRESENT` 字段至少附带一条指向输入 `block_id`/页码/偏移或 `bbox` 的来源证据。
- 材料缺失或语义存疑的字段显式标记为 `MISSING`（`content=null`）或 `UNCERTAIN`，并给出 `uncertainty_reason`，禁止猜测补全。

## 2. 核心字段（`TaskFieldKind`）

1. `PURPOSE` — 实验目的
2. `PRINCIPLE` — 实验原理
3. `OPERATION_REQUIREMENTS` — 操作要求
4. `KEY_PARAMETERS` — 关键参数
5. `DATA_RECORDING` — 数据记录要求
6. `REPORT_REQUIREMENTS` — 报告编写规范

## 3. 状态流转与版本化

- AI 生成的任务理解草案（`experiment_task_drafts`）与报告模板（`report_templates`）初始状态均为 `DRAFT`。
- 教师可通过 `PUT /api/v1/experiments/{experiment_id}/template-drafts` 或 `PUT /api/v1/experiments/{experiment_id}/template` 修改并保存草案。
- 教师确认（`POST .../template-drafts/confirm`）默认拒绝存在 `MISSING`/`UNCERTAIN` 字段的草案（`409 EXPERIMENT_DRAFT_UNCERTAIN`），除非教师已修订为 `PRESENT` 或显式传 `allow_unresolved_uncertainties=true`。
- 确认后草案与关联模板同步变为 `CONFIRMED`，并把此前已确认的历史版本标记为 `SUPERSEDED`；已确认草案不允许再次编辑（`409 EXPERIMENT_DRAFT_LOCKED`）。
- #7/#26 下发实验前可调用 `TaskUnderstandingService.ensure_ready_for_publish(experiment_id)` 校验是否具备已确认的模板与任务草案（未确认返回 `409 EXPERIMENT_TEMPLATE_UNCONFIRMED`）。

## 4. REST 端点清单

| 方法与路径 | 用途 | 成功码 |
|---|---|---|
| `POST /api/v1/experiments/{experiment_id}/template-drafts` | 受理 AI 任务理解与模板草案生成（支持 `Idempotency-Key` 与材料指纹幂等） | 202 |
| `GET /api/v1/experiments/{experiment_id}/template-drafts/jobs/{job_id}` | 查询理解作业状态、阶段与错误码 | 200 |
| `GET /api/v1/experiments/{experiment_id}/template-drafts` | 获取最新或指定 `draft_id` 的任务草案（含 6 大字段、证据与模板草案） | 200 |
| `PUT /api/v1/experiments/{experiment_id}/template-drafts` | 教师编辑保存 `DRAFT` 任务草案及关联模板 | 200 |
| `POST /api/v1/experiments/{experiment_id}/template-drafts/confirm` | 教师确认草案并固化报告模板 | 200 |
| `GET /api/v1/experiments/{experiment_id}/template` | 获取当前生效/最新报告模板 | 200 |
| `PUT /api/v1/experiments/{experiment_id}/template` | 教师单独修改报告模板草案 | 200 |
| `POST /api/v1/experiments/{experiment_id}/template/confirm` | 教师单独确认报告模板 | 200 |
