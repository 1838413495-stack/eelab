# 学生编写体验与编辑器信息架构（issue #34）

C 线 UI 交付：高保真原型 + 交互说明。原型位于 `design/prototype/student.html` 编写视图（列表 v1 结构不变），截图位于 `docs/competition/screenshots/issue-34/`。上游 #33（v1.2 tokens，桌面-only），下游 #21（任务列表与提交）、#22（Tiptap 编辑器核心）、#24（编写辅助检查）。

## 1. 页面信息架构

学生进来要完成的事：把这份实验报告写完整、提交。第一眼应看到：还差什么（大纲逐章状态 + 必要项门槛）、有哪些规范性建议（辅助检查）。下一步：补齐缺项或处理建议，必要项齐后提交。

桌面-only（#33 v1.2 起不再提供窄屏断点，原型无 media query）：

| 区域 | 桌面布局 |
|---|---|
| 任务上下文 | 页头：实验名 · 截止时间 · 模板版本 · 自动保存指示 |
| 章节大纲 | 左栏 216px sticky，逐章状态 + 定位 |
| 编写正文 | 中栏自适应，模板章节 + 自由补充 |
| 编写检查 | 右栏 316px sticky，两层检查 |
| 提交 | 正文下方提交条 |

## 2. 章节结构与锚点约定

| key | 标题 | 性质 |
|---|---|---|
| `sec-aim` | 一、实验目的与原理 | 模板章节 |
| `sec-qpoint` | 二、静态工作点测量 | 模板章节 |
| `sec-wave` | 三、仿真与波形 | 模板章节 |
| `sec-conc` | 四、数据分析与结论 | 模板章节 |
| `free-*` | 学生自定义（如「五、误差讨论」） | 自由补充章节 |

- key 复用 `report_template_sections.key`（`docs/data-model.md` 第 2 节）。编辑器大纲、`ai_evidences.section_key`、`teacher_review_comments.section_key` 共用同一锚点；**key 不可改名**，改名即破坏历史证据与批注。
- 模板章节字段已随 #7 定稿：`key / title / guidance / answer_type / required / sort_order`。`answer_type` ∈ `TEXT / FORMULA / DATA_TABLE / CIRCUIT_IMAGE / WAVEFORM_IMAGE / CODE / ATTACHMENT`，同时是 #35 插入菜单的能力清单；`required` 是必要项门槛的来源。
- 正文 JSON 形状以 `backend/app/modules/reports/parsing.py` 为准：`content.sections` 为「key → 章节节点」对象（也接受带 `key` 的对象数组），章节节点用 `{"blocks":[{"block_id":…, …}]}`；key ≤ 64 字符。自由章节是 `sections` 里的额外 key（`free-` 前缀）——结构校验只查必填章节是否缺席，自由 key 合法。
- `block_id` 必须稳定（重排、编辑不变），证据 `locator` 优先按块定位；文本偏移按 Unicode 码点计，JS 侧用 `Array.from(text)` 换算（`docs/evidence-schema.md` 第 2.2 节，与 #11 `section_plain_text` 共用口径）。
- 模板章节：不可删除、不可排序、标题不可改（原型以「模板章节」标签 + 「不可删除或排序」说明表达）；章节内允许自由补充内容块。
- 自由补充两级：章节内「+ 自由补充」追加自由块（可删除）；「+ 添加补充章节」追加整章（标题可编辑、整章可删除）。自由内容进入报告内容 JSON，不改变模板结构。
- 自由章节 key 用 `free-` 前缀，不占用模板锚点；证据与章节级批注只挂模板 key，自由内容可挂整篇级批注。

## 3. 两层检查模型

| 层 | 来源 | 行为 | 记录 |
|---|---|---|---|
| 必要项 · 提交门槛 | 模板 `required` 章节 + 量规检查项 | 未完成禁用提交；逐项可定位到内容块；完成方式为上传/填写 | 完成状态随报告 |
| 辅助检查 · 建议 | 系统规范规则（格式、数据单位、表格完整性） | **不拦截提交**；每条 kind 标签 + 定位 + 忽略；忽略可恢复 | 忽略留时间记录；未处理与已忽略都随提交记录，供教师参考 |

- **门槛是前端产品选择，不是后端契约**：#9 的提交闸只查状态、幂等与判重，不查正文。必填章节整个缺席是解析期的结构问题（`PARSE_FAILED` 异常，报告仍进 `AWAITING_REVIEW` 由教师处理）；必填章节留空是评分问题（#12/#13）。原型模板章节不可删除，「缺席」在 UI 上不可能发生，门槛实际检查必要块已填写/已上传，帮学生避免无效提交。
- 辅助检查（提交前、规则来源、#24）与 `ai_uncertainties`（提交后、AI 产出、`code` 封闭集合，见 `docs/evidence-schema.md` 第 3 节、#41）是两层不同的东西：时机、来源、处理角色都不同。前者的忽略记录不进入后者 `UNRESOLVED/ACCEPTED/OVERRIDDEN` 的教师处理流，不得混用。
- 辅助检查不代替学生完成实验分析（建设目标 2）；当前全部为规则检查，不使用 AI 措辞。未来若引入 AI 来源建议，必须按 #41 带「AI 建议」标签与未确认标记，不得呈现为最终结论。
- 标记语言沿用 v1.2 状态色（`docs/design-system.md` §4.5）：文本优先 + 标签/图标，状态不只靠颜色。缺项/需关注用 warning 取样绿（需要行动但尚未失败：缺项、逾期、退回、临近截止），完成用 success 绿，进行中用 processing 主色浅底。v1.1 的「无黄色、缺项主紫」约束已被 v1.2 取代。
- 提交确认弹窗展示两层摘要：必要项 n/n、建议未处理/已忽略条数，并说明记录去向。

## 4. 草稿、自动保存与版本（契约随 #9 定稿，api-conventions 第 13 节）

- 任何变更（输入防抖 2s、上传、忽略/恢复、增删自由内容）触发自动保存；指示「保存中… → 已自动保存 HH:MM」。防抖对齐 `REPORT_DRAFT_MIN_INTERVAL_S=2`：窗口内第二次保存后端返回 `429 COMMON_RATE_LIMITED`（带 `Retry-After` 与 `details.retry_after`），正式编辑器按此重试，不裸抛错。
- 草稿合并窗口 `REPORT_DRAFT_SNAPSHOT_INTERVAL_S=300`：窗口内连续保存原地更新同一个 `DRAFT` 版本，超窗切新版本；响应 `data.coalesced` 区分原地/新行。正文只要求最外层是 JSON 对象（自动保存路径不细拦章节结构）；容量闸 `REPORT_CONTENT_MAX_BYTES` 默认 1 MiB，超限 `422 COMMON_VALIDATION_ERROR`（`details.fields` 给 `field: "body.content"`、`type: "content_too_large"`），编辑器用同一套红线渲染。草稿刷新不丢（原型以 localStorage 模拟）。
- 提交钉一个 `kind=SUBMISSION` 快照（`VersionKind`：`DRAFT / SUBMISSION / IMPORTED / ROLLBACK`），`reports.submitted_version` 更新；退回后重交只加版本，不覆盖历史。
- 幂等：`Idempotency-Key` ≤64 字符，键代表这次动作而非内容；同发起者同键回放第一次结果（`data.replayed=true`）。不带键时状态闸兜底：第二次提交 `409 REPORT_ALREADY_SUBMITTED`，文案冻结为「该报告已提交，如需修改请先撤回」。
- 判重发生在提交那一刻：距上次提交不足 `REPORT_DUPLICATE_WINDOW_S` 或正文二元组相似度不低于阈值 → 记 `DUPLICATE_SUBMISSION` 异常，**提交仍成功**。异常（另一类 `PARSE_FAILED`）是叠在状态上的标记，不是状态。

状态枚举八值（`reports.status`，#9 定稿）与学生端显示映射：

| 枚举 | 含义 | 学生端显示 |
|---|---|---|
| `DRAFT` | 草稿 | 待完成 · 继续撰写 |
| `SUBMITTED` | 已提交，等 Worker 领取解析 | 已提交 · 解析中 |
| `PARSING` | Worker 正在解析 | 已提交 · 解析中 |
| `AWAITING_REVIEW` | 解析有结论，等教师复核 | 已提交 · 待评阅 |
| `CONFIRMED` | 教师已确认结论 | 已评阅 · 待发布 |
| `PUBLISHED` | 成绩已发布（#17） | 已评阅 · 分数 |
| `RETURNED` | 教师退回修改 | 待修改 |
| `WITHDRAWN` | 学生撤回 | 已撤回 |

学生相关合法边：`DRAFT → SUBMITTED / WITHDRAWN`；`RETURNED → SUBMITTED / WITHDRAWN`；`WITHDRAWN → SUBMITTED`。`SUBMITTED` 只能由教师退回（`→ RETURNED`），**学生提交后不能自行撤回**，成功页因此不提供撤回入口；`AWAITING_REVIEW → CONFIRMED / RETURNED / SUBMITTED（重新解析）`、`CONFIRMED → PUBLISHED` 属教师/发布侧。AI 评阅进度不进报告状态（枚举里没有 `AI_REVIEWED`），只在评阅任务项里体现。

## 5. 编写→提交时序

1. 列表「继续撰写」或「还差 n 项」→ 编写视图；带 focus 时定位缺项与对应内容块，右栏检查同步高亮。
2. 编写/补充/上传 → 自动保存；大纲与检查计数实时联动。
3. 必要项齐 → 提交启用 → 确认弹窗（模板版本、必要项、辅助检查摘要与记录说明）→ 确认提交 → 成功页「已提交 · 解析中」→ 列表同口径；解析完成后端转 `AWAITING_REVIEW`，列表显示「已提交 · 待评阅」。
4. 退回流复用 v1：批注列表 → 修改并重新提交（批注钉在对应章节上方）。

## 6. 内容块占位与下游边界

- 现有块：文字（可编辑）、表格（含空单元格/缺单位示例）、图片（上传占位）。块 id 即定位锚点，对应 `answer_type` 的 TEXT / DATA_TABLE / WAVEFORM_IMAGE 等。
- #35 已交付 `docs/content-blocks.md`：插入菜单（能力清单 = `SectionAnswerType` 七值）、四态状态机与逐类校验文案、图表编号与格式规范（表题在上/图题在下、编号派生不序列化）、Tiptap 扩展映射。块模型已迁入 `state.js` 的 `sections`；#34 预留的块位与锚点不变。
- #22 Tiptap 映射：模板章节 = 不可删除节点；自由块 = 普通节点；每块带稳定 `block_id`；章节纯文本按 `section_plain_text` 口径（深度优先文本叶子、块间 `\n`、码点计偏移），前端实现以 #11 的单测样例为准。
- #24 检查引擎输出建议契约：`{ id, kind, section_key, block_id, label, ignorable: true }`；忽略记录 `{ ignored_at, actor }` 随提交保存。这是提交前规则建议，与提交后 AI 不确定项（`docs/evidence-schema.md`）分属两层，见第 3 节。
- #24 落地（`frontend/src/features/checks.ts`）：三条规则——表格完整性（数据区空单元格聚合一条、列出「行 · 列」，全空表说「还没有填入数据」）、数据单位（纯数值列的符号表头如 `UCE` 没有任何单位标记 `/ ( ) % °` 才提示，中文表头与非数值列不提示）、格式（波形图图注未出现「空载/负载」）。图/表前缀由 `blockNumbers` 派生。忽略记录挂正文顶层 `check_ignores: [{ id, ignored_at, actor: { user_id, name } }]`；后端解析只读 `sections`，多这个键不触发 `PARSE_FAILED`，故不改后端。忽略/恢复与编辑合并进同一份正文走自动保存；`focusBlock` 命令把选区落到具体块并滚进视口。

## 7. 验收对照

| 验收要点 | 落地 |
|---|---|
| 高保真原型 + 交互说明 | 原型编写视图 + 本文 |
| 必要章节与自由内容边界清晰 | 第 2 节 |
| 章节导航 | 大纲逐章状态 + 定位高亮 |
| 辅助检查提示方式 | 第 3 节两层模型 |
| 编写→提交动线 | 第 5 节 |

## 8. 验证与边界

headless Edge + CDP 真实点击验证：忽略/恢复留记录、定位高亮与大纲联动、自由章节/块增删、自动保存、门槛与确认闭环；1440 桌面无横向溢出，最小字号 12px；教师/管理员原型不受影响。桌面-only：不验证窄屏，原型不含 media query 与移动端弹层。

未实现：真实上传、Tiptap、后端对接（分属 #22/#24/#9）。原型不是正式前端，正式工程待 B #19。

契约对齐（2026-11-14）：远程合并 #9 状态机、#7 模板 schema 与证据结构 v1 冻结后，本文第 2/3/4/6 节已按定稿契约更新（八值枚举与显示映射、`SUBMISSION` 版本类型、自动保存 2s/300s/1 MiB 参数、提交闸语义、`content.sections` 形状与 `block_id` 口径）；原型提交后措辞改为「已提交 · 解析中」、输入防抖改为 2s，截图 04 随之重生成。

桌面-only 同步（2026-11-14）：远程 PR #66 移除手机端设计、tokens 升 v1.2（恢复 warning 琥珀状态色）后，本文第 1/3/5/8 节改为桌面-only 与 v1.2 状态色口径；原型移除全部移动端结构（大纲 details、检查弹层、底栏、matchMedia 焦点逻辑），缺项标记改琥珀 warning，截图 01–04 在新基线重生成，移动端截图删除。