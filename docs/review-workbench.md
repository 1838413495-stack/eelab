# 批阅工作台（#29）

教师端 `/teacher`（队列）+ `/teacher/reviews/:reportId`（三栏批阅详情）。数据契约在 `/reviews/*` 与 `/ai-reviews/reports/*`，规则镜像 `backend/app/modules/review/service.py`：前端只做即时自检，服务端仍是最终裁判。

## 队列（硬口径）

- **必须选实验**：`GET /reviews/queue` 缺 `experiment_id` 直接 422。未选实验时页面给出去「任务与模板」（#26）的空态指引，不打无参请求。
- 队列 = `AWAITING_REVIEW` 且**有非 SUPERSEDED 的 AI 结果**的报告；先发起 AI 评阅（#32 进度面）才会出现在这里。
- **FULL / FOCUS**：FOCUS 只留「未处置高/中疑点或存在待人工判断维度」的行（`isFocusRow`，与后端过滤同口径），按 report_id 升序。
- AI 预评列守视觉硬规则：任一维度 NHR → 显示「待人工判断」，**绝不显示 0 或总分**（`aiTotalLabel`）。

## 三栏详情

| 栏 | 内容 |
| --- | --- |
| 左 | AI 预评卡（逐维建议分/置信/理由 + 「证 n」芯片）与疑点列表（采信 / 改判 / 看证据） |
| 中 | 钉住版本的只读正文（`ReportBody`，无 Tiptap）+ 版本切换下拉 |
| 右 | 教师决定（采用 / 修改 / 拒绝 + 必填理由）、批语（学生可见 / 仅教师可见）、确认与发布 |

- 进页自动 `POST .../start`（按教师幂等，断点续批复：已存分从 `teacher_scores` 回显）。
- 版本下拉默认停在 **AI 钉住的版本**（`ai_result.report_version`），可切到任意历史版；`gate.ai_result_stale` 时顶部黄条点破「AI 预评基于 v{n}，学生已重交到 v{m}」。

## 证据查看器（features/evidence/）

`evidenceTarget` 把 `EvidenceRecordRead`（kind + locator + 偏移）翻译成渲染层目标，全部单测覆盖（locate.test.ts）：

| kind / source | 落点 | 高亮方式 |
| --- | --- | --- |
| TEXT / FORMULA（REPORT） | `block_id` + 码点偏移 | `Array.from` 切片包 `<mark>`，与后端 `section_plain_text` 同口径；公式整块 |
| TABLE | `row/column`（0 基、不含表头）+ `header` | 单元格底色 |
| CODE | `line_from/line_to`（1 基闭区间） | 行级底色 |
| IMAGE | 归一化 `x/y/w/h`（0..1） | 图上百分比包围盒；缺 `block_id` 回退章节内第一张图 |
| MATERIAL（指导书） | `page` | 「指导书第 n 页」→ pdfjs 弹窗懒加载当前页 canvas |

定位是**单向的**（证据 → 正文 / 疑点 → 证据），双向交叉引用归 #36。高亮为 AI 语义紫，2.4s 自动淡出，重复点击会重新闪烁。

## 教师决定与闸门

- 每维三态：`采用`（锁到 AI 建议分）/ `修改` / `拒绝`（清空重填）。**偏离 AI 建议或 AI 未给分时理由必填**，前后端同谓词（`needsReason` ↔ `SCORE_REASON_REQUIRED`）。
- `PUT dimension-scores` 是全量两阶段校验：未知维度 → 缺维度 → 超满分 → 缺理由，逐项 400 且无部分写入。
- 确认闸门顺序（`confirmBlockers`，与服务端一致）：`ai_result_stale` → `rubric_version_stale` → 缺分 / 超界 / 未处置高危。被拦时按钮禁用并逐条给中文可执行文案。
- 发布：确认后「发布成绩」按钮 → `POST /reviews/batches`（Idempotency-Key 防重）→ 立即 publish；报告回写 `PUBLISHED`，学生端（#25）才可见。撤回归成绩发布管理。

## 视觉硬规则

1. AI 卡常驻「仅供教师参考，不构成最终成绩」。
2. NHR 维度只显示「待人工判断」，永不显示 0 / —。
3. 任一 NHR ⇒ 不给 AI 总分。
4. 学生端（#21/#22/#25）不出现任何 AI 数字、置信度或疑点——契约上 `StudentGradeRead` 只含教师确认分与 STUDENT 可见批语。
5. 疑点 code 是封闭九词表（`UNCERTAINTY_CODES`），词表外照常显示原文但无图标。

## 演示数据（mock）

实验 5 的三份待评阅报告讲三个故事：307 = 重交过期 + 高危疑点 + 断点续批；308 = 待人工判断维度 + 中危疑点；309 = 干净可确认（只在 FULL 出现）。证据覆盖全部五类落点；演示资产是运行时生成的 1×1 PNG 与三页文本 PDF（files mock 的 `seedBytes`），无外部文件依赖。

已知简化（同记于 reports mock 注释）：教师班级作用域在 mock 里从宽；学生 1001 在实验 5 上并存 301 草稿与 307 待评阅报告，只为把队列讲圆，真实后端一人一实验一份。

## 边界

- 队列只列已出 AI 结果的报告；发起 AI 评阅与批次全景归 #32/#30。
- 仅单向定位（#36 做双向交叉引用）。
- 真机 AI 链路（T0013 复盘条目）等用户跑通会话导出后再补，不虚构。
