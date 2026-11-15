# 评分量规台（#27）

教师端 `/teacher/rubrics`：量规列表 → 详情 → 版本编辑器。数据契约在 `/ai-reviews/rubrics*`（`ai_review` 模块），产品语义归教师量规台，因此独立成 `api/modules/rubrics.ts` 而不是塞进 aiReviews。

## 版本状态机（硬口径，抄自后端 `rubric_service.py`）

```
DRAFT ──确认──▶ ACTIVE ──被更高版确认挤下──▶ SUPERSEDED
```

- **没有原地改版端点**：`POST /versions` 永远生成 `latest + 1` 的 DRAFT。UI 上所有编辑动作都是「另存为新草案」，保存前后生效版本不变。
- **确认仅接受 DRAFT**：对 ACTIVE/SUPERSEDED 确认 → `409 AI_RUBRIC_VERSION_IMMUTABLE`。确认后旧 ACTIVE 自动转 SUPERSEDED，既有评阅结果不受影响（结果锚定当时的版本与维度行）。
- `dimensions` 省略时复制最近一版；首版省略则落默认五维。

## 结构与校验

默认五维（与后端 `DEFAULT_RUBRIC_DIMENSIONS` 同键同名同权重）：

| key | 名称 | 权重 |
| --- | --- | --- |
| principle_design | 原理掌握与方案设计 | 25 |
| implementation_data | 实验实施与数据完整性 | 25 |
| analysis_problem_solving | 结果分析与问题解决 | 20 |
| engineering_practice | 综合应用与工程实践 | 15 |
| report_presentation | 报告规范与科学表达 | 15 |

校验口径同 `_validate_weights`，`features/rubric.ts` 只做即时预检、服务端仍是最终裁判：

- 维度 key 同版本内重复 → `400 AI_RUBRIC_DIMENSION_DUPLICATE`，details 带 `duplicate_keys`。
- 无启用维度 / 启用权重和 ≠ 100 → `400 AI_RUBRIC_WEIGHT_INVALID`，details 带 `weight_sum`。
- 维度满分推导：`max_score = total_score × weight_percent / 100`（两位小数）；输入显式给 `max_score` 则以输入为准。
- 检查项（check_items）severity 三档：阻断/重要/次要，`required` 标记必查；它是 #29 AI 预评疑点的锚点，可空。

`AI_RUBRIC_NO_ACTIVE_VERSION`（errors.py 登记 409）不在量规 CRUD 触发——它的真实触发点是「发起 AI 评阅时实验没有生效版本」，由 #29 的评阅受理端上报；mock 侧通过 `experimentHasActiveRubricVersion()` 供 aiReviews handler 诚实复用。

## 页面动线

1. 列表：状态筛选（含归档——服务端默认不过滤归档，UI 不擅自隐藏）；「新建量规」落默认五维首版 DRAFT，创建后直落详情。
2. 详情左列版本列表（新→旧），右列所选版本内容。DRAFT 可「确认生效」（弹窗说明旧 ACTIVE 的去向）；任何版本都能「基于此版本新建草稿」进入编辑器。
3. 编辑器：维度增删、启停、权重、key、说明、检查项；权重和与 key 冲突即时提示，未过校验不能保存；保存 = 新 DRAFT，所选自动切到新版。
4. ACTIVE/SUPERSEDED 只读横条明示不可改原因。

## 演示数据

- MSW（`mocks/handlers/rubrics.ts`）：**401** 实验5「RC 电路报告量规」v1 已取代 / v2 生效 / v3 草案，三态齐活，v2 维度检查项与 reviews mock 疑点码（DATA_CONTRADICTION 等）同源；**402** 实验9「有源滤波器设计量规」仅 v1 DRAFT——喂给 #29 的 NO_ACTIVE_VERSION 闸门；**403** 归档示例。
- 真实后端：`deploy/scripts/seed_demo.py` 的 `add_experiment` 已随实验落 ACTIVE 量规版本（每实验一把：RC 电路/RLC 谐振/组合逻辑量规），并按 `CHECK_ITEMS` 挂阻断/重要检查项——量规台直连真实后端即可复现同一套故事。

## 边界

- 量规归档是状态迁移（`ARCHIVED`，204），不是物删——历史评分结果外键指向维度行。
- 学生端不感知量规版本细节；AI 分数不构成最终成绩（视觉规范见 docs/ai-visual-language.md）。
- 证据查看器、评阅三栏工作台属 #29；本册只覆盖量规本身。
