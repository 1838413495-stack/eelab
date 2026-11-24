# 教师任务与模板控制台（#26）

页面：`/teacher/tasks`（列表）、`/teacher/tasks/:experimentId`（详情），代码：`frontend/src/pages/TeacherTasksPage.tsx`、`TeacherTaskDetailPage.tsx`，纯逻辑：`frontend/src/features/taskDraft.ts`。

数据口径全部来自后端已交付契约（experiments + ai_review 任务理解读写端点），本页不改任何后端行为。

## AI 触发边界（硬约束）

`POST /experiments/{id}/template-drafts` 要求客户端提交 `ParsedMaterialDocument[]`——解析产物在**平台里目前没有生成入口**（解析能力归 issue #11，未交付）。因此：

- 详情页的 **`AI 生成草案` 按钮为禁用态**，提示语写明依赖 #11；这不是 UI 缺陷，是防止把契约不认识的载荷发出去。
- 真实可用路径是：教师手工建实验 → 上传材料 → 手工编辑模板章节；或由离线管线（`task-understanding-contract.md` 的作业语义）灌入草案后，本页承担**审核、修订、确认、下发**。
- MSW 与 seed 的演示草案都标 `source = AI_DRAFT`，视觉与真产物一致，方便 #11 落地后无需改页。

## 六字段审核卡

任务理解草案的六个字段按 `PURPOSE → PRINCIPLE → OPERATION_REQUIREMENTS → KEY_PARAMETERS → DATA_RECORDING → REPORT_REQUIREMENTS` 固定顺序展示（`TASK_FIELD_KINDS`），每卡三态：

| 状态 | 视觉（ai-visual-language.md） | 含义 |
|---|---|---|
| PRESENT 未修订 | 主色虚线边（`brand.primary`）+「AI 生成 · 未确认」+ 置信度小字 + 证据摘录 | 模型给了内容，教师还没背书 |
| PRESENT 已修订 | 绿色实线边 +「教师为准」 | 教师改过即以其为准，绿=定稿 |
| MISSING | 取样绿「材料缺失」 | 材料里没有，需教师补写 |
| UNCERTAIN | 红色「存疑待定」+ 疑点行 | 材料互相矛盾，需教师裁决 |

置信度只以百分数小字呈现，永不折算成分数参与任何计算。

## 确认闸门（两条路径）

确认动作先过 `confirmGate` 三态判定：

- **locked**（草案已 CONFIRMED）：整页只读，闸门不再触发；
- **ready**（全部字段 PRESENT 且已无未决）：普通确认弹窗；
- **uncertain**（存在 MISSING/UNCERTAIN）：弹窗列出未决字段中文名，提供两条出路——
  - 取消 = **修订后再确认**（回去补齐/裁决，字段转为 PRESENT 即可正常确认）；
  - 确认 = **显式允许未决**，请求体带 `allow_unresolved_uncertainties=true`。这是教师签字行为，页面把它写成按钮文案而不是暗默参数。

后端对同一闸门有对等校验（409 `EXPERIMENT_DRAFT_UNCERTAIN` / `EXPERIMENT_DRAFT_LOCKED`），前端预检只为少一次往返，不为替代。

## 模板章节编辑校验

保存前本地跑 `validateTemplateSections`（key 非空且 `^[a-z][a-z0-9_]*$` 且不重复、标题必填、answer_type 合法、required 为布尔、sort_order 不重复），违规以行内 Alert 列出。后端契约仍会在真正提交时兜底。

- 草案 DRAFT 期间：模板 PUT 直接改最新可编辑版本；
- 已 CONFIRMED 后再改：PUT 生成新的 DRAFT 影子版本，学生端 `GET /template` 只回生效版——旧版本继续服役直到教师再确认；
- 学生可见的模板永不因本页编辑而中途变化。

## 下发闸门

`下发` 按钮的禁用原因由 `publishBlocker` 给出并显示在 Tooltip/Alert：无草案、草案未确认、模板未确认各有一句人话。后端 409 `EXPERIMENT_TEMPLATE_UNCONFIRMED` 是同门闩的服务端形态。

## 演示数据

- MSW：实验 9「实验五 有源滤波器设计」为活样本——DRAFT 草案含 4 PRESENT + 1 UNCERTAIN（两处扫频范围冲突）+ 1 MISSING（未归纳关键参数），完整走「修订→确认→下发」链；实验 5 带 CONFIRMED 草案演示锁定只读。
- `deploy/scripts/seed_demo.py`：`add_task_draft_demo` 对真实库灌同构场景（DRAFT 实验 + AI_DRAFT 模板 + 完成态理解作业 + 六字段 + 七条证据），随课程标记 `DEMO-EE101` 一起清理重建。

## 未覆盖（归属其他 issue）

- 解析产物入口与作业轮询的真实完成态：#11；
- 草案/证据与报告模板的跨页互链：#36；
- 量规编辑：#27；批阅工作台：#29。
