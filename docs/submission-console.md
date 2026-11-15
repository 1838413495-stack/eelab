# 教师提交管理台（#28）

页面：`/teacher/submissions`，代码：`frontend/src/pages/TeacherSubmissionsPage.tsx`、纯逻辑：`frontend/src/features/submissions.ts`。

上游设计 issue #39 尚未交付，本页先按后端契约与现有设计 token / `StatusTag` 自行定交互；#39 的走查结论回来后应只改视觉与文案，不改数据口径。

## 信息架构

页面按「课程 → 实验 → 视图」三段收敛：

- 课程筛选可清空（跨课程时取第一个实验兜底），实验下拉决定后面所有数据的作用域。
- 没有实验时不发提交/名单请求，`导入历史报告` 置灰。
- 视图四个 Tab 用同一份「实验 × 名单 × 报告」数据源，不各建一套账本：

| Tab | 数据来源 | 回答的问题 |
|---|---|---|
| 未提交 | `GET /reports/roster-gaps` | 名单里谁还没交，处在哪一步 |
| 异常 | `GET /reports/anomalies?status=OPEN` | 哪些解析/重复提交异常还没人处理 |
| 待复核 | `GET /reports?experiment_id=` 前端筛 `AWAITING_REVIEW` | 现在能确认/退回哪些 |
| 全部 | 同实验全部报告 | 按状态、来源、学生抽查 |

## 未提交的语义

名单 × 报告状态现算，不落第二张表。缺口标签区分四种「没交」：

- `从未创建`（neutral）：名单内有学生、没有任何报告记录；
- `草稿未提交`（neutral）：有 DRAFT；
- `退回未重交`（warning）：有 RETURNED；
- `已撤回`（warning）：有 WITHDRAWN。

四者都能在缺口行直接进入报告详情。名单来源是教学班学生（`/teaching/classes/{id}/students` 逐页收集后按 `student_id` 去重合并），学生姓名用于展示，学号用于导入对账。

## 异常处理

异常是**报告级**记录（`ReportAnomalyOut`），不是另一套待办。列表只展示 OPEN；「标记已处理」调 `POST /reports/anomalies/{id}/resolve`，可附处理说明。后端对重复 resolve 幂等（已处理再调返回 200），前端因此允许重试而不必先探测状态；成功后失效 `reports` 与异常查询，计数随之回落。

`DUPLICATE_SUBMISSION` 与解析异常共用同一入口，但标签分开（`anomalyKindLabel`），处理动作一致。

## 导入历史报告

入口：实验作用域内的「导入历史报告」。流程：

1. 每行填学号、选文件；前端先按报告原件策略预检（PDF/DOC/DOCX/TXT，≤80 MiB），不通过不发请求。
2. 文件走既有文件通道上传（`uploadReportOriginal`），拿到 `file_id`。
3. `POST /reports/import`，body `{ experiment_id, items:[{student_no, file_id, submitted_at?}] }`，必带客户端生成的 `Idempotency-Key`；重放同一键返回首次结果，不产生重复报告。
4. 逐项结果按 `ImportOut` 展示：部分失败也是 200，`failed_items[]` 逐条给原因（学号不存在 / 文件不存在 / 该实验已有报告）。
5. 成功后按 `batch_id` 拉 `GET /reports/import/batches/{id}` 展示批次明细与 `imported_by`，便于事后对账。

导入生成的报告 `source=IMPORTED`，状态进 `SUBMITTED` 解析管线，后续与正常提交同权：可解析重试、可退回、可确认。列表「来源」列标「历史导入」，不与学生本人提交混淆。

## 批量动作与门槛

全部 Tab 支持多选后批量退回 / 批量确认 / 批量重解析：

- 批量退回：选中项必须全部满足 `canReturnReport`（SUBMITTED / AWAITING_REVIEW）；退回必填原因。
- 批量确认：选中项必须全部 `AWAITING_REVIEW`，二次确认弹窗列出条数。
- 批量重解析：选中项必须全部满足 `canReparseReport`（SUBMITTED / AWAITING_REVIEW）；后端会清零 `parse_attempts`。
- 门槛用 `allRowsMatch` 统一判断（非空且全满足），不满足时按钮禁用，避免「部分成功」把状态说糊。
- 执行用 `Promise.allSettled`，逐项结果汇总提示；成功与失败并存时明确报「成功 N 条、失败 M 条」并列出失败原因。
- 注意 `PARSING` 不在可退回/可确认集合内（管线进行中），与管理端状态机一致。

## 与 #39 的边界

- 本页负责：数据契约、状态机门槛、批量策略、导入闭环、异常闭环。
- 留给 #39：信息密度、四 Tab 的视觉分组、空态插画、批量操作条的呈现形式；走查后如需调整，应保持本页的数据口径与后端守卫不变。
