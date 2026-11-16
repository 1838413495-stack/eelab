# AI 建议 / 教师确认 / 不确定性状态视觉语言（issue #41）

> 版本 1.0.0 · 更新日期 2026-11-16 · 对应 Issue [#41](https://github.com/1838413495-stack/eelab/issues/41)
>
> 上游：#33（`docs/design-system.md` v1.2 tokens 与状态色）、#35（内容块四态）。
> 交付给：#29 批阅工作台、#36 工作台布局与证据定位、#38 任务模板审核、#25 学生反馈页、#30 分析图表。
> 本文即 `docs/task-console.md`、`docs/rubric-console.md`、`frontend/src/features/taskDraft.ts`、`frontend/src/components/TaskFieldReviewCard.tsx` 此前引用但缺失的 `ai-visual-language.md` 正文。

## 0. 一句话规则

**任何界面都不把 AI 建议呈现为最终结论；不确定项必须醒目且可操作。**

这条规则不可通过"加一句说明"满足，只能通过下面的分层承载方式满足。

## 1. 五层语义，一个元素只属于一层

| 层 | 回答的问题 | 取值 | 承载方式 |
| --- | --- | --- | --- |
| L1 来源 | 这段内容是谁产生的 | `AI 生成 · 未确认` / `教师为准` / `系统事实` | 容器边框 + 底色 + 左侧色条 |
| L2 判断 | AI 对这个维度下结论了吗 | `SUGGEST` / `NEEDS_HUMAN_REVIEW` | 数值位的文案本身 |
| L3 处置 | 疑点教师处理了吗、多严重 | `UNRESOLVED` / `ACCEPTED` / `OVERRIDDEN` × `HIGH` / `MEDIUM` / `LOW` | 状态标签（双通道） |
| L4 证据 | 结论凭什么 | 证据徽标 + 定位 | 链接按钮，不是状态标签 |
| L5 留痕 | 改过什么、基于哪一版 | 字段差异 / `v{n}` 版本号 / 处置人与时间 | 小字辅助信息 + 折叠原文 |

硬规则：

- **来源不用状态标签表达，处置不用边框表达。** 混用会让"教师为准"看起来像一种告警。
- L1 是容器属性，L3 是条目属性：一张 AI 草案卡里可以同时存在红（高危未处置）和绿（已采信）的标签。
- 同一行不混用角色色与状态色（沿用 #33 4.6）。

## 2. 色彩与非色彩通道

色值全部取 `tokens.color.*`，业务代码不得硬编码。图标与文案是主通道，颜色是辅助通道。

| 语义 | tone | 前景 / 背景 / 边框 | 图标 | 文案 |
| --- | --- | --- | --- | --- |
| AI 生成 · 未确认 | — | `brand.primarySoftText` / `brand.primarySoft` / `brand.primaryBorder` | `RobotOutlined` | `AI 生成 · 未确认` |
| 教师为准 | `success` | `status.success.*` | `CheckCircleOutlined` | `教师为准` |
| 系统事实 | `neutral` | `status.neutral.*` | 无（不强调） | 按业务文案 |
| `NEEDS_HUMAN_REVIEW` | `warning` | `status.warning.*` | `ExclamationCircleOutlined` | `待人工判断` |
| severity `HIGH` | `error` | `status.error.*` | `CloseCircleOutlined` | `高危` |
| severity `MEDIUM` | `warning` | `status.warning.*` | `ExclamationCircleOutlined` | `中` |
| severity `LOW` | `neutral` | `status.neutral.*` | `MinusCircleOutlined` | `低` |
| status `UNRESOLVED` | 随 severity | 同上 | 同上 | 只标严重度，不写"未处置"字样（未处置由"有操作按钮"表达） |
| status `ACCEPTED` | `success` | `status.success.*` | `CheckCircleOutlined` | `已采信` |
| status `OVERRIDDEN` | `processing` | `status.processing.*` | `EditOutlined` | `已改判` |
| 草案字段 `MISSING` | `warning` | `status.warning.*` | `FileAddOutlined` | `材料缺失` |
| 草案字段 `UNCERTAIN` | `error` | `status.error.*` | `QuestionCircleOutlined` | `存疑待定` |
| 草案字段 `PRESENT` | 随 L1 | — | — | `已提取` |

L1 容器的非色彩通道：

- AI 容器：底色 `brand.primarySoft`，边框 `brand.primaryBorder`，**左侧 3px 虚线** `brand.primary`。
- 教师容器：底色 `status.success.bg`，边框 `status.success.border`，**左侧 3px 实线** `status.success.fg`。
- 两者都保持 12px 圆角与 14px 内边距；差异只来自色相与线型，色觉异常时靠线型与文案仍可区分。

禁则：

1. **AI 区域禁止使用成功绿。** 绿在本系统只表示"教师已确认 / 已完成"。
2. **教师为准禁止使用琥珀色。** 琥珀是"需关注"，不是权威。原型 `tag-ink` 曾这样用，见第 8 节偏差登记。
3. 不用红绿区分正负或优劣（沿用 #33 4.6）；分数升降用箭头与文字。
4. 不用纯图标表达状态；不用纯色块表达状态。

## 3. 封闭词表

前端的图标、文案与操作入口只认下面四张表。词表外的值**照常展示原文**，但拿不到图标与操作入口——封闭集合由渲染层兜底，不静默丢弃。

### 3.1 `verdict`（维度建议分，两态）

| 值 | 数值位显示 | 说明 |
| --- | --- | --- |
| `SUGGEST` | AI 建议分，如 `19` | 后面必须跟 `AI：` 前缀或 `AI 建议` 字样 |
| `NEEDS_HUMAN_REVIEW` | `待人工判断` | `score` 服务端必为 `null`；前端把文案放在分数位，**不显示 `0`、`—`、空白或任何占位数字** |

### 3.2 疑点 `code`（九值，v1 封闭集合）

来源见 `docs/evidence-schema.md` 3.1。默认严重度是 AI 的下限，可上调不可下调。

| `code` | 中文文案 | 图标 | 默认严重度 | 教师侧操作入口 | 定位口径 |
| --- | --- | --- | --- | --- | --- |
| `UNREADABLE_IMAGE` | 图像不可辨 | `FileImageOutlined` | 中 | 查看原图 · 要求重传 | 图片块 / 证据框 |
| `UNRECOGNIZED_CIRCUIT` | 电路未识别 | `ApartmentOutlined` | 中 | 查看原图 · 按拓扑人工判分 | 电路图块 |
| `VALUE_MISMATCH` | 数值不符 | `CalculatorOutlined` | 高 | 定位数据行 · 采信 / 改判 | 表格单元格 |
| `DATA_CONTRADICTION` | 数据矛盾 | `DiffOutlined` | 高 | 定位两处冲突 · 改判 | 表格 + 正文两处 |
| `CONDITION_MISSING` | 条件缺失 | `SlidersOutlined` | 中 | 定位参数区 · 改判 | 章节 / 表格 |
| `SECTION_MISSING` | 章节缺失 | `ProfileOutlined` | 高 | 定位章节标题（缺失时定位其后一节） | 章节 |
| `EVIDENCE_MISSING` | 证据缺失 | `AuditOutlined` | 高 | 整篇提示 · 必须人工判分 | 无证据锚点，落整篇 |
| `CRITERIA_AMBIGUOUS` | 标准存疑 | `QuestionCircleOutlined` | 中 | 转人工判分（**方案不同不是扣分理由**） | 维度行 |
| `LOW_CONFIDENCE` | 把握不足 | `DashboardOutlined` | 低 | 采用 / 修改 / 拒绝 | 维度行 |

### 3.3 `severity` 与处置 `status`

`severity` 三档见第 2 节。`FOCUS` 复核视图只保留 `HIGH`、`MEDIUM`（与后端同口径）。

处置态的界面义务：

| `status` | 界面必须给的东西 |
| --- | --- |
| `UNRESOLVED` | 严重度标签 + code 图标与文案 + `reason` 原文 + **两个以上可操作入口**（至少「采信」「改判」）+ 有证据锚点时给「看证据」 |
| `ACCEPTED` | `已采信` 标签 + `{处置人} {时间}` 留痕，操作入口收起 |
| `OVERRIDDEN` | `已改判` 标签 + `{处置人} {时间}` 留痕 + **折叠保留 AI 原判断**，不得消失 |

### 3.4 证据 `kind` / `source`

`kind`：`文字 / 公式 / 表格 / 代码 / 图像`；`source`：`报告 / 指导书`。两者只进徽标的悬浮说明，不进徽标正文（见第 5 节）。

## 4. 数字口径

| 场景 | 规则 |
| --- | --- |
| AI 建议总分 | 任一维度 `NEEDS_HUMAN_REVIEW` 时**不给总分**，写「待人工判断，不给总分」。部分维度未结论时加总本身就是误导。 |
| AI 分与教师分并列 | 顺序固定：教师分为主，AI 分为辅（`AI：19 / 25` 括号或小字）。禁止同权重并排。 |
| 置信度 | 只做 ≤12px 辅助小字，统一百分比取整（`置信度 41%`）。禁止换算成分数、禁止进度条、禁止参与排序。非法或缺失显示 `—`，不显示 0。 |
| 阈值 | `AI_SCORE_MIN_CONFIDENCE` 判定在服务端；前端不自行比较阈值，只跟随 `verdict`。 |
| 偏离 AI | `采用` 以外（修改 / 拒绝）必填理由；理由输入框出现时旁边固定标注「偏离 AI 建议或 AI 未给分：理由必填」。 |

## 5. 证据引用标识

- 徽标文案：`证 {维度号}-{序号}`，如 `证 3-2`。序号是本次结果的维度内序号，不是数据库 id，也不写入序列化正文。
- 呈现形态：链接按钮（可点、可聚焦），不是状态标签。悬浮说明为 `{source} · {kind}`。
- 点击行为：正文类证据滚动定位并高亮 1.6s，同时浮出「↑ 返回评分处」；PDF/图片类走预览层。
- **不可静默**：无可用落点时给明确提示（「这条证据没有可用的正文落点。」/「这条指导书证据没有页码可跳。」），不允许点击后无反应。
- `evidence_ids` 与 `uncertainty_ids` 服务端保证不同时为空（`evidence-schema.md` 硬约束 2）。前端遇到两者皆空的维度行，显示 `缺引用` warning 标签并允许人工判分——这是异常暴露，不是放行条件。

## 6. 修改留痕

| 层级 | 留痕方式 |
| --- | --- |
| 字段级（任务草案） | 教师改过的字段：容器转「教师为准」绿实线 + 小字保留「原建议：…」；拒绝建议时原值仍在，动作标 `已拒绝建议`（neutral）。 |
| 维度级（批阅） | `采用 / 修改 / 拒绝` 三态各自成标：`已采用建议`（success）、`已修改（原建议 22）`（processing）、`已拒绝建议`（neutral）。 |
| 版本级 | `v{n}` 前缀统一，`report_version`、`template_version`、`rubric_version` 各标各的，不混写。基线过期时用 warning 提示块说明「AI 预评基于 v3，学生已重交到 v5」，页面数字降级为历史参考。 |
| 处置级 | `ACCEPTED` / `OVERRIDDEN` 追加 `{姓名} {时间}`；`OVERRIDDEN` 保留折叠的 AI 原判断与改判说明。 |
| 发布边界 | 学生端只出现 L1「教师为准」的内容：最终分、维度得分、教师批语。**AI 文案、`code`、严重度、证据徽标、复核过程一律不下发**（对应 #16 契约）。 |

## 7. 无障碍与键盘

- 双通道强制：任何状态同时给文字与图标，颜色只作辅助；色觉异常下线型（虚线/实线）与文案仍可区分来源。
- 最小字号 12px，标签高度 22px；对比度纳入 `design/scripts/check-contrast.mjs` 口径。
- 证据徽标与「采信 / 改判」按钮可 Tab 聚焦，Enter 触发；定位后焦点不移走，避免打断阅读。
- `待人工判断` 是文案不是占位符，屏幕阅读器读作完整词组。

## 8. 落点与偏差登记

**实现落点**（唯一允许引用状态图标与 tone 的地方）：

- 集中映射（唯一词表：verdict / 九 `code` / severity / 处置态 / 证据 kind+source / 置信度格式化）：[frontend/src/features/aiState.ts](../frontend/src/features/aiState.ts)
- 状态标签渲染：[frontend/src/components/StatusTag.tsx](../frontend/src/components/StatusTag.tsx)
- 疑点标签组（严重度 + code 图标与文案 + 处置态 + 留痕）：[frontend/src/components/AiStateTag.tsx](../frontend/src/components/AiStateTag.tsx)
- 批阅口径（分词表、闸门文案）：[frontend/src/features/review.ts](../frontend/src/features/review.ts)
- 任务草案字段（L1 容器 + L2 标签）：[frontend/src/components/TaskFieldReviewCard.tsx](../frontend/src/components/TaskFieldReviewCard.tsx)
- 词表守卫测试：[frontend/src/features/aiState.test.ts](../frontend/src/features/aiState.test.ts)
- 原型：`design/prototype/teacher.html` 的 `#states` 状态语言页 + `design/prototype/app.css` 的 `.prov-ai` / `.prov-teacher` / `.unc-*` / `.ev-chip`
- 截图：`docs/competition/screenshots/issue-41/`

**本规范定稿时发现并处理的偏差**：

| # | 偏差 | 处置 |
| --- | --- | --- |
| 1 | 原型「教师决定」用琥珀色 `tag-ink`，前端 `TaskFieldReviewCard` 用成功绿 | 定为成功绿（禁则 2）；原型已改 `tag-green`，前端两处对齐 |
| 2 | 前端疑点处置态把 `ACCEPTED` 与 `OVERRIDDEN` 都渲染成绿色 | 按 3.3 分流：`已采信` success、`已改判` processing + 留痕，统一由 `UncertaintyTags` 渲染 |
| 3 | 置信度批阅页显示 `0.41`、任务草案显示 `41%` | 统一百分比取整（第 4 节），`formatConfidence` 从 `taskDraft` 迁入 `aiState`，两处共用 |
| 4 | code 图标在各页面缺失，只有文字 | 由 `aiState.ts` 提供统一图标映射，`UncertaintyTags` 渲染；词表外 code 退回无图标纯文案 |
| 5 | `DATA_CONTRADICTION` 原拟用 `ConflictOutlined`，@ant-design/icons v6 未导出该图标 | 改用 `DiffOutlined`；`LOW_CONFIDENCE` 用 `DashboardOutlined` |
| 6 | `PRESENT`（已提取）原按「正向=绿」上色 | 改为随 L1 来源取 tone，由 `fieldStatusTone()` 收敛；来源仍只由容器边框/底色表达 |
| 7 | 免责句只有一条 | 拆为 `AI_DISCLAIMER`（AI 建议分数）与 `AI_DRAFT_DISCLAIMER`（待确认草案/模板，挂在容器上） |
| 8 | 批阅页内联硬编码 `#eef0f2` 边框 4 处，违反 #33 4.6「不得硬编码色值」 | 已换成 `var(--eelab-color-neutral-border-subtle)`；原型状态页的内联 `style` 与页面骨架样式抽取仍登记给 #36 |
| 9 | 原型状态页自带一套内联 SVG 疑点图标，未复用 #33 图标资产 | 保留：`design/prototype/` 是纯静态原型，无法引用 React 图标组件；以 #33 图标资产为准，前端实现一律走 `aiState.ts` |


## 9. 验收对照

| Issue #41 验收要点 | 本文章节 | 可核验位置 |
| --- | --- | --- |
| 任何界面不将 AI 建议呈现为最终结论 | 0、1、2、4 | 原型 `#states` + `#review` AI 卡；前端 `aiState.ts` 与 `TaskFieldReviewCard` |
| 不确定项醒目且可操作 | 2、3.2、3.3 | 原型疑点矩阵；前端 `TeacherReviewDetailPage` 疑点区 |
| 贯穿批阅工作台 / 反馈页 / 编辑器检查提示 | 1、6、8 | `#36`（工作台）、`#40`→`#25`（反馈页不下发 AI）、`#35` 四态沿用同一 tone 口径 |
| 证据引用标识、修改留痕展示 | 5、6 | 原型 `#states` 证据与留痕两节；前端 `EvidenceChips` |
