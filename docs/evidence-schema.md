# 证据与不确定项结构 v1（冻结）

**用途**：issue #14/#15 的 AI 输出、#16 的复核聚合视图、#29 批阅工作台、#41 状态视觉语言共用的一份结构。
表结构 #5 已落地（`ai_evidences`、`ai_uncertainties`、`ai_result_scores`，见 [data-model.md](data-model.md) 第 4 节），
本文档冻结的是**表里两处开放字段的取值**（`ai_evidences.locator`、`ai_uncertainties.code`）与**接口出参形状**。

**冻结的含义**：#14/#15 实现时按本文档产出，#29/#41 按本文档设计与开发，三方不用等对方。
改动走 [api-conventions.md](api-conventions.md) 的变更规则：加枚举值、加可选键属于向后兼容；
改键名、改类型、删值必须同时通知前端（B）与 UI（C），并给出示例。

---

## 1. 三条硬约束

1. **AI 结论永远是建议**。出参里没有"最终分"字段；`verdict=NEEDS_HUMAN_REVIEW` 的维度 `score` 必须是 `null`，
   前端不得显示为 0 分或任何默认分（api-conventions 第 11 节）。
2. **每个维度分至少挂一条证据或一条不确定项**。两者都没有的建议分说明模型在无依据地判断，
   #15 落库前拒收这一维（改写成 `NEEDS_HUMAN_REVIEW` + 不确定项 `EVIDENCE_MISSING`）。
3. **证据钉住版本**。`report_version` 必填（`source=REPORT` 时）；学生重交后旧证据仍指旧版本，
   前端按 `report_version` 取正文，不拿最新版去套偏移。

## 2. 证据 `Evidence`

```json
{
  "id": 5012,
  "result_id": 731,
  "dimension_id": 44,
  "source": "REPORT",
  "kind": "TABLE",
  "report_version": 3,
  "section_key": "data_record",
  "file_id": null,
  "page": null,
  "start_offset": null,
  "end_offset": null,
  "locator": { "block_id": "b-7f3a", "row": 2, "column": 3 },
  "excerpt": "R2 两端电压 3.31 V",
  "confidence": 0.92,
  "created_at": "2026-11-14T08:12:30.000Z"
}
```

| 字段 | 类型 | 说明 |
|---|---|---|
| `dimension_id` | int \| null | `null` 表示整篇级证据（不属于任何维度） |
| `source` | `REPORT` \| `MATERIAL` | 决定前端在哪一侧渲染：报告正文 / 实验指导书等附件 |
| `kind` | `TEXT` \| `FORMULA` \| `TABLE` \| `CODE` \| `IMAGE` | 决定标注框样式与查看器 |
| `report_version` | int \| null | `source=REPORT` 时必填 |
| `section_key` | string \| null | 对应 `report_template_sections.key`，段落级锚点；`source=REPORT` 时必填 |
| `file_id` | int \| null | `source=MATERIAL` 必填；`source=REPORT` 且证据来自导入原件（PDF/Word）时也填 |
| `page` | int \| null | 1 起计。只在 `file_id` 非空时有意义 |
| `start_offset` / `end_offset` | int \| null | 半开区间、按 Unicode 码点计，相对 `section_key` 那一章的纯文本（见 2.2）。只用于 `TEXT`/`FORMULA` |
| `locator` | object \| null | 按 `kind` 取键，见 2.1 |
| `excerpt` | string \| null | 服务端截好的片段，≤ 200 字；原稿改了也保留当时的文本，前端直接显示 |
| `confidence` | number \| null | 0–1，四位小数。该证据**自身识别**的可信度，和维度分的置信度是两回事 |

### 2.1 `locator` 键表

能用固定列（`page`、`start_offset`/`end_offset`）表达的不进 `locator`。

| `kind` | `locator` 键 | 必填 | 说明 |
|---|---|---|---|
| `TEXT` / `FORMULA` | `block_id` | 否 | 编辑器块 id，有则前端优先按块定位，偏移只做块内高亮 |
| `TABLE` | `block_id`、`row`、`column` | `row`/`column` 至少一个 | 0 起计，**不含表头行**；只给 `row` 表示整行，只给 `column` 表示整列 |
| `CODE` | `block_id`、`line_from`、`line_to` | `line_from` | 1 起计、闭区间；缺 `line_to` 即单行 |
| `IMAGE` | `block_id`、`bbox` | `bbox` 可空 | `bbox` = `{x, y, w, h}`，**归一化到 0–1**（相对图片原始宽高，左上角为原点）。`bbox` 为 `null` 表示整张图 |

`bbox` 用归一化坐标而不用像素：缩略图、全屏和 PDF 页内渲染尺寸都不同，像素坐标换一种视图就错位。

导入原件（PDF）里的图片与表格：`file_id` + `page` 定位到页，`bbox` 定位到页内区域，`block_id` 为空。

### 2.2 偏移的计算口径

`start_offset`/`end_offset` 相对的是"该章节的纯文本"，计算方式由 #11 与 #22 共用一个函数，避免两边各算各的：

- 在线报告：对 `content.sections[section_key]` 做深度优先遍历，按出现顺序拼接所有文本叶子，块与块之间插一个 `\n`。
- 导入报告：#11 回填 `content` 后同样按上一条计算；回填前没有偏移，只能用 `file_id` + `page` + `bbox`。

这个函数在 #11 落地为 `modules/reports/parsing.py::section_plain_text`，#22 的前端实现以它的单测样例为准。

前端注意：JS 的 `String.length` 和下标按 UTF-16 码元计，emoji 与部分生僻字占两位，会和后端的码点偏移错开。
前端换算要用 `Array.from(text)` 之后再取下标。

## 3. 不确定项 `Uncertainty`

```json
{
  "id": 902,
  "result_id": 731,
  "dimension_id": 44,
  "evidence_id": 5012,
  "code": "VALUE_MISMATCH",
  "reason": "表 2 中 R2 电压 3.31 V，按电路参数理论值应为 2.50 V，偏差 32%",
  "severity": "HIGH",
  "status": "UNRESOLVED",
  "resolved_by": null,
  "resolved_at": null,
  "created_at": "2026-11-14T08:12:30.000Z"
}
```

`evidence_id` 可空：`SECTION_MISSING`、`EVIDENCE_MISSING` 这类"缺东西"的不确定项指不到证据，前端按 `dimension_id`
或整篇显示。`reason` 是给教师看的中文说明，≤ 500 字，不含供应商名或模型原文。

### 3.1 `code` 取值（v1 封闭集合）

前端按 `code` 分支图标与操作入口，所以这是封闭集合；#14/#15 不得自造值，新值按本文档变更规则加。

| `code` | 含义 | 典型来源 | 默认 `severity` |
|---|---|---|---|
| `UNREADABLE_IMAGE` | 图片模糊、截断、分辨率过低，无法提取有效信息 | #14 图片识别 | MEDIUM |
| `UNRECOGNIZED_CIRCUIT` | 能看清但识别不出电路结构，或结构与实验要求的拓扑对不上 | #14 电路图 | MEDIUM |
| `VALUE_MISMATCH` | 测量值与理论值偏差超出阈值 | #14 数值核验 | HIGH |
| `DATA_CONTRADICTION` | 报告内部数据互相矛盾（表格与正文、两张表之间） | #14 | HIGH |
| `CONDITION_MISSING` | 缺少判断所需的实验条件（元件参数、仪器量程、测量点） | #14 | MEDIUM |
| `SECTION_MISSING` | 量规要求的内容在报告中找不到 | #15 | HIGH |
| `EVIDENCE_MISSING` | 该维度找不到可引用的证据（硬约束 2 的落点） | #15 | HIGH |
| `CRITERIA_AMBIGUOUS` | 量规准则本身不足以判断这份报告（如学生采用了合理但未预设的电路方案） | #15 | MEDIUM |
| `LOW_CONFIDENCE` | 模型给出了结论，但置信度低于阈值 | #15 | LOW |

`CRITERIA_AMBIGUOUS` 对应 #14 的验收要点"尊重不同合理电路方案"：方案不同不是扣分理由，交给教师判断。

### 3.2 `severity` 与 `status`

- `severity`：`HIGH` / `MEDIUM` / `LOW`。#16 的 `FOCUS` 复核模式只拉 `HIGH` 和 `MEDIUM`；表中的默认值 AI 可上调不可下调。
- `status`：`UNRESOLVED`（待处理）→ `ACCEPTED`（教师认可 AI 的判断）/ `OVERRIDDEN`（教师否定并改判）。
  只有教师能改 `status`，写 `resolved_by`/`resolved_at`。
- 一份报告在 `UNRESOLVED` 且 `severity=HIGH` 的不确定项清零之前，#16 的确认接口拒绝确认。

## 4. 维度建议分 `DimensionScore`

```json
{
  "dimension_id": 44,
  "score": null,
  "confidence": 0.41,
  "verdict": "NEEDS_HUMAN_REVIEW",
  "rationale": "数据记录完整，但 R2 电压与理论值偏差 32%，无法判断是测量失误还是接线方案不同",
  "evidence_ids": [5012],
  "uncertainty_ids": [902]
}
```

| 字段 | 说明 |
|---|---|
| `score` | 两位小数；`verdict=NEEDS_HUMAN_REVIEW` 时**必须**为 `null` |
| `confidence` | 0–1，四位小数；低于 `AI_SCORE_MIN_CONFIDENCE`（#15 配置，默认 0.6）时 #15 自动降为 `NEEDS_HUMAN_REVIEW` 并补一条 `LOW_CONFIDENCE` |
| `verdict` | `SUGGEST` / `NEEDS_HUMAN_REVIEW` |
| `evidence_ids` / `uncertainty_ids` | 服务端按 `dimension_id` 反查组装，库里没有这两列；两者不得同时为空（硬约束 2） |

## 5. 接口出参

三个接口都在 `/api/v1/ai-reviews/reports/{report_id}/` 下，取该报告**最新一条非 `SUPERSEDED` 的结果**；
加 `?result_id=` 可回看历史结果。还没有评阅结果时 `404 AI_RESULT_NOT_FOUND`。

| 接口 | `data` |
|---|---|
| `GET .../result` | `{result_id, report_id, report_version, rubric_version_id, status, suggested_total_score, overall_confidence, summary, scores: DimensionScore[], created_at}` |
| `GET .../evidence?dimension_id=&kind=` | `PageData[Evidence]`，按 `dimension_id`、`section_key`、`start_offset` 排序 |
| `GET .../uncertainties?status=&severity=` | `PageData[Uncertainty]`，按 `severity` 降序、`created_at` 升序 |

- `suggested_total_score`：只要有一个维度是 `NEEDS_HUMAN_REVIEW`，总分就是 `null`。不拿部分维度凑总分。
- 列表沿用 api-conventions 第 7 节的 `PageData`，与 `/reports/{id}/versions`、`/events` 一致；
  `page_size` 上限 100，一份报告的证据通常在此范围内，工作台一次拉满即可。
- #16 的 `GET /reviews/reports/{report_id}` 聚合视图直接内嵌上面三份数据，字段不改名。

## 5.1 真供应商联调对 schema 的核验（#72）

对着真实模型供应商跑通 5 份真实报告后，冻结结构逐条得到验证，**未发生冲突**（因此无需走变更规则）：

- `verdict=NEEDS_HUMAN_REVIEW` 的维度，`score` 确实为 `null`；只要有一个维度如此，
  `suggested_total_score` 就是 `null`——4/5 份报告命中，与硬约束一致。
- `AI_SCORE_MIN_CONFIDENCE=0.6` 下，真实低置信维度自动降为 `NEEDS_HUMAN_REVIEW`
  并补 `LOW_CONFIDENCE` 不确定项，实测需人工比例 **8/15 维度（53.3%）**——
  这是单供应商（deepseek 系）单批（n=5）样本，只作量级参考，不代表通用比例。
- 出参形状与 `EvidenceAnalysisResultRead` 一致，`evidence_ids`/`uncertainty_ids`
  仍由服务端按 `dimension_id` 反查组装，供应商返回体不含这两个键。

## 6. 给各线的落点

| 任务 | 按本文档做什么 |
|---|---|
| #14 多模态核验 | 产出 `Evidence`（尤其 `IMAGE`/`TABLE` 的 `locator`）与 3.1 中 #14 来源的不确定项 |
| #15 量规评阅 | 产出 `DimensionScore`、执行硬约束 1/2 与置信度阈值、补 #15 来源的不确定项、实现第 5 节三个接口 |
| #11 解析管道 | 实现 2.2 的 `section_plain_text`；导入原件给出页码与归一化 `bbox` |
| #16 复核发布 | 3.2 的确认闸门；`status` 流转只对教师开放 |
| #22 编辑器（B） | 每个块带稳定的 `block_id`（重排、编辑不变），偏移计算与 2.2 对齐 |
| #29 批阅工作台（B） | 按 `kind` 选查看器；`bbox` 乘渲染尺寸画框；`score=null` 显示"待人工判断"而不是 0 |
| #36 工作台交互（C） | 证据 ↔ 维度 ↔ 不确定项三者的互相跳转 |
| #41 状态视觉语言（C） | `verdict` 两态、`severity` 三档、`status` 三态、3.1 九个 `code` 的图标与文案 |

## 7. 待补的错误码

以下码在 #15 实现时写入 [error-codes.md](error-codes.md)：

| 码 | HTTP | 场景 |
|---|---|---|
| `AI_RESULT_NOT_FOUND` | 404 | 报告还没有评阅结果，或 `result_id` 不属于该报告 |
| `REVIEW_UNCERTAINTY_UNRESOLVED` | 409 | 确认时仍有 `HIGH` 级未处理不确定项（#16） |
