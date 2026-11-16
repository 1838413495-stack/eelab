# Qoder 比赛过程日志

本日志按 Issue 记录 EELab 在 2026 Qoder 高校创造力大赛 StudyHack 赛道中的开发过程。记录原则：只写实际执行过的操作与可复核的结果；不记录密钥、令牌、真实学生报告或个人隐私；不把已有代码描述成本次由 Qoder 从零生成。

## 起点说明

为避免把仓库原有内容与本次工作混淆，先区分三类来源：

1. **比赛前的旧原型**：旧项目 `physics_correct_web/new` 位于本仓库之外，是比赛前已有的原型。本次 #33 未进入、未读取、未修改该项目，也未将其代码复制进本仓库。本日志不对其生成过程作任何归属声明。
2. **比赛仓库原有基座**：`D:\VS Code项目\eelab` 在本任务开始前已包含后端骨架（#4）、核心数据模型与迁移基线（#5）、对象存储/备份恢复/规模基线（#18）、门户站点 `site/`、项目规范与协作文档等。这些内容由团队此前完成，不是本次 Qoder 从零生成。任务开始时 `main` 的最新提交为 `9790cd7`（合并 PR #46），此前还合并了 PR #47。
3. **本次由 Qoder 完成的内容**：在 `feat/design-system` 分支上新增 `design/` 设计系统与预览工程、`docs/design-system.md`、本日志及预览截图。正式 `frontend/` 工程仍未建立，#44 登录页与 #36 批阅工作台未在本次实现。

---

## Issue #33：设计系统与 AntD 主题规范

| 项目 | 内容 |
| --- | --- |
| 日期 | 2026-11-14 |
| Issue | [#33 设计系统与 AntD 主题规范](https://github.com/1838413495-stack/eelab/issues/33) |
| 分支 | `feat/design-system`（从更新后的 `main` 建立） |
| Qoder 账号 | Qoder Desktop 本地状态显示的账号标识 `dt_8900948440`（仅记录显示标识，不记录令牌或凭据） |
| 任务目标 | 为三个角色建立共用设计规范与可直接接入的 Ant Design 主题，提供预览与验证，不实现具体业务页面 |
| 当前状态 | v1.1 主题、规范文档与三端可操作原型完成并经用户确认，已提交并推送 `feat/design-system`，PR #63 已创建待合并；`main` 未直接修改 |

### 1. 任务目标

按 Issue #33 的验收要求，交付：

- 三端共用的色彩、字体、间距、圆角、组件状态规范；
- 可直接用于 Ant Design `ConfigProvider` 的主题配置与简短接入说明；
- 窄屏布局、键盘焦点、文字对比度等可访问性基线；
- 足以检查主题的组件预览；
- 主题与说明的一致性检查及可运行的验证命令。

明确不做：正式前端工程、#44 登录页、#36 批阅工作台、后端业务代码。

### 2. 关键提示词摘要

用户在本任务中给出的关键约束（摘要，非逐字全文）：

- 只在 `D:\VS Code项目\eelab` 工作，不进入或修改旧项目 `physics_correct_web\new`。
- 第一阶段先只读核对目录、Git 状态、分支、`origin`、远端 `main`、现有前端与 #33 全文，汇报后再实施；不要把 README 中“计划采用”当成已实现。
- 从更新后的 `main` 建立 `feat/design-system`，不直接在 `main` 提交；只做 #33 设计交付，不改后端业务代码。
- 如果 `frontend/` 不存在，不为展示主题擅自搭建整套前端；把可独立交付的规范和主题放在清晰位置，并说明 B 如何接入。
- 预览只展示三角色共用的基础控件，不提前实现 #44 或 #36。
- 检查主题与说明一致，运行适用的格式、类型或构建检查；没有正式前端时如实说明，并给出 B 接入后的验证步骤。
- 建立 `docs/competition/qoder-log.md`，如实记录账号、提示词、Qoder 实际工作、人工决策、验证、commit/PR 与截图路径；不编造截图、测试结果或 Qoder 使用过程。
- **Git 边界**：完成代码和本地验证后先展示 `git status`、改动清单、关键 diff、检查结果、截图和拟写的 commit/PR 说明；未经用户确认，不执行 `git add`、`git commit`、`git push`、创建或合并 PR，不修改 `main`。

### 3. 第一阶段：只读核对结果

Qoder 实际执行并确认：

- 工作目录为 `D:\VS Code项目\eelab`，Git 仓库位于 `main` 分支；远端为团队仓库，任务开始时最新 `main` 为 `9790cd7`（合并 PR #46）。
- 仓库中**没有** `frontend/` 正式前端工程，也**没有**已落地的 Ant Design 主题接入点或 B 线前端骨架。
- `README.md` 与 `docs/project-spec.md` 将 React + TypeScript + Vite + Ant Design 列为计划技术栈；但 Ant Design 版本未固定，前端代码尚未开始。因此本次不能声称“已接入现有前端”。
- Issue #33 的验收要点为：主题可直接用于前端 AntD 配置；规范覆盖常用组件；同时包含响应式与可访问性基线。
- 仓库原有后端、部署、门户与文档基座保持不动；未发现需要覆盖或清理的用户未提交改动。

### 4. 第二阶段：Qoder 实际完成的工作

#### 4.1 版本与结构决策

- 选定并验证 **antd 6.7.0 + React 19**。仓库此前未固定 AntD 版本；选择当前稳定版并在独立预览中完成实测。该选择需 B 建立正式前端时确认或经回归后调整。
- 不在 `frontend/` 不存在时搭建整套产品前端，而是在 `design/` 建立可独立复制、可独立运行预览的设计交付。
- 使用 `tokens.json` 作为唯一事实源，派生 Ant Design 主题与 CSS 变量，避免规范、主题和文档三处漂移。

#### 4.2 新增文件

| 文件 | 内容 |
| --- | --- |
| `design/tokens.json` | 品牌/语义/中性/角色/状态色，字体、间距、圆角、阴影、焦点、布局、动效 token |
| `design/tokens.ts` | 类型化 token 导出，`roleMeta`、`statusMeta` |
| `design/antd-theme.ts` | Ant Design 6 `ThemeConfig`，覆盖基础 token 与常用组件 token |
| `design/tokens.css` | 由脚本生成的 147 个 CSS 变量 |
| `design/global.css` | 全局排版、2px 焦点基线、容器、表格滚动、触摸目标、减少动效、强制色 |
| `design/scripts/build-tokens-css.mjs` | token 扁平化生成 CSS 变量，支持 `--check` 漂移检测 |
| `design/scripts/check-contrast.mjs` | 28 项 WCAG 对比度阈值检查 |
| `design/preview/` | Vite + React 预览，覆盖色彩、排版、控件、反馈、表格、无障碍与 B 接入说明 |
| `design/README.md` | 预览运行与 B 接入快速说明 |
| `docs/design-system.md` | 完整规范、状态矩阵、对比度表、验证结果与边界 |
| `docs/competition/qoder-log.md` | 本日志 |
| `docs/competition/screenshots/issue-33/*.png` | 10 张桌面/窄屏/焦点实测截图 |

#### 4.3 实施要点

- 色彩：确定主色 `#0B63B8`、成功/警告/错误/信息语义色、中性色、三角色身份色和五种状态色；逐项计算对比度。
- 状态：为按钮、输入、选择器、勾选、单选、开关、表格、标签、提示定义默认/悬停/按下/聚焦/禁用/错误/加载/只读行为。
- 焦点：Ant Design 6 默认焦点色偏浅且选择器优先级较高；在 `global.css` 中显式覆盖为 2px `#0B63B8` 焦点环、外偏移 2px，并用真实 Tab 键验证 `:focus-visible`。
- 响应式：在 1440、768、390 宽度检查；表格只在容器内横向滚动，页面在 390px 下 `scrollWidth = clientWidth = 390`。
- AntD 6 API：将 `Space direction` 改为 `orientation`，`Alert message` 改为 `title`，最终控制台无弃用警告。
- 预览数据全部为虚构示例，未使用真实学生报告或个人信息。

### 5. 用户与队友的决策/修改

- 用户指定 Issue #33、工作目录、只读核对优先、分支与 Git 边界，明确不修改旧项目与 `main`。
- 用户要求把设计系统做成 B 可复制的独立交付，而不是提前搭建完整前端；本次遵守。
- 队友此前完成的后端、数据模型、部署与门户基座作为仓库起点，本次未改动。
- 截至本日志编写时，用户尚未对本次改动提出修改意见，也未授权提交或推送；因此没有“用户修改后”的记录，不能虚构。

### 6. 验证结果

执行目录：`D:\VS Code项目\eelab\design`

| 命令/检查 | 结果 |
| --- | --- |
| `npm ci` | 通过，按 `package-lock.json` 安装 |
| `npm run check` | 通过；`tokens.css` 147 个变量与 `tokens.json` 同步，TypeScript 无错误 |
| `npm run contrast:check` | 28 项阈值全部通过；禁用文字 1 项仅参考 |
| `npm run build` | 通过；Vite 7.3.8，3144 个模块 |
| 预览控制台 | 无错误；修复后无 Ant Design 弃用警告 |
| 键盘焦点 | 真实 Tab 键实测 `outline: rgb(11, 99, 184) solid 2px`、`outline-offset: 2px`、`:focus-visible: true` |
| 390px 窄屏 | `innerWidth = 390`、`scrollWidth = 390`、`clientWidth = 390`，无整页横向滚动 |
| 表格窄屏 | 表格在容器内滚动，页面不横移 |
| 预览构建体积 | 990.79 kB（gzip 320.34 kB），仅预览包含完整 AntD，不代表正式前端拆包 |

未验证项：正式前端尚不存在，因此无法在真实业务页面中验证 `ConfigProvider` 接入；已在本日志与规范中给出 B 接入后的验证步骤，未把预览结果冒充正式前端结果。

### 7. Commit / PR

- 当前分支：`feat/design-system`。
- 本次尚未执行 `git add`、`git commit`、`git push`，未创建或合并 PR；按用户要求等待人工审阅与明确指示。
- Commit/PR 链接：待用户确认后补充，当前不填写不存在的链接。

拟使用的提交说明（待确认）：

```text
feat(design): 建立三端设计系统与 AntD 主题（issue #33）
```

拟使用的 PR 说明（待确认）：

```text
## 变更
- 新增 design/ token、AntD 6 主题、全局可访问性基线与组件预览
- 新增 docs/design-system.md 与设计系统接入说明
- 新增 #33 比赛过程日志与预览截图

## 验证
- npm run check / contrast:check / build 通过
- 1440px 与 390px 预览检查通过，键盘焦点与表格滚动实测通过

## 边界
- 不包含 #44 登录页、#36 批阅工作台
- 正式 frontend/ 尚未建立，接入步骤见文档
```

### 8. 截图

截图由本地预览实测截取，保存于 `docs/competition/screenshots/issue-33/`：

| 相对仓库根目录的路径 | 证明内容 |
| --- | --- |
| `docs/competition/screenshots/issue-33/01-desktop-overview.png` | 桌面总览、角色切换、分区导航 |
| `docs/competition/screenshots/issue-33/02-color-system.png` | 品牌、语义、中性、角色、状态色 |
| `docs/competition/screenshots/issue-33/03-controls.png` | 按钮、输入、选择、勾选、单选、开关、错误态 |
| `docs/competition/screenshots/issue-33/04-feedback.png` | 提示与状态标签 |
| `docs/competition/screenshots/issue-33/05-data-table.png` | 表格样式与容器内滚动 |
| `docs/competition/screenshots/issue-33/06-a11y.png` | 无障碍清单与焦点测试 |
| `docs/competition/screenshots/issue-33/07-keyboard-focus.png` | 真实 Tab 键触发的 2px 深蓝焦点环 |
| `docs/competition/screenshots/issue-33/08-mobile-overview.png` | 390px 总览，无整页横向滚动 |
| `docs/competition/screenshots/issue-33/09-mobile-controls.png` | 390px 控件与错误态 |
| `docs/competition/screenshots/issue-33/10-mobile-table.png` | 390px 表格容器内滚动 |

### 9. 后续记录格式

后续 Issue 按同一结构追加：日期、Issue、分支、账号标识、任务目标、关键提示词摘要、Qoder 实际工作、用户/队友决策与修改、验证结果、commit/PR、截图路径。没有实际发生的步骤不补写，未验证的结果不写成已验证。

### 10. 三端探索与视觉收敛（2026-11-14，同日后续会话）

用户决策与修改：

- 学生端报告列表初版获认可，作为信息结构基线（细节不锁死）。
- 要求只读核对 README、建设目标、角色权限与 Issue #33/#36/#38/#41/#44 后，做教师端（待批阅队列 + 单份批阅入口）与管理员端（课程与成员管理）探索稿，先写角色任务说明再出桌面/手机截图，并给三端并排对照。
- 五点反馈：AI 分数降为次级、队列按证据缺口/不确定项/提交时间排优先级；补 #36 单份复核工作台闭环样例；管理员异常分风险/待处理两层并给可执行动作；去掉"示例数据/第 10 周"等评审语境；先修字号/间距/状态密度。
- 随后覆盖"配色不动"约定，确认白底 + 浅紫主色 + 浅绿辅助 + 无黄色方向，要求统一四份探索稿并重截截图。

Qoder 实际工作：

- 产出 `eelab-teacher.html`、`eelab-review.html`、`eelab-admin.html` 探索稿与三端/流程对照板（临时目录，未入库）；按反馈迭代三轮。
- 第三轮统一白底 token，移除全部黄色/渐变；headless Edge + CDP 实测截图归档至 `docs/competition/screenshots/issue-33/explore/`，逐元素计算样式扫描确认 amber 命中 0、无横向溢出。

### 11. 第一版可操作原型与正式主题同步（2026-11-14）

用户要求：停止新增视觉方向，按"用户能否顺利完成任务"收敛成可点击第一版；P0 走通三端核心任务并修正误导细节；#33 在正式主题与文档同步、三端核心流程验收后关闭。

Qoder 实际工作：

- 新增 `design/prototype/`：`student.html`、`teacher.html`、`admin.html` + 共享 `state.js`（localStorage 持久化）与 `app.css`（全部引用 `../tokens.css` 变量）。
- 学生：列表"还差 1 项"直达编辑器任务清单缺项；补齐后才可提交；提交成功页与列表状态联动；退回批注按章节展示并可修改重交。
- 教师：队列按缺口/不确定项优先；复核页缺口可定位原文并返回评分；AI 建议逐项采用/修改/拒绝，全部处理后才可发布；最终分仅由教师决定求和；草稿刷新后恢复（脚本断言 RESTORED）；发布弹窗展示"发布后学生可见"清单，缺口存在时强制批语说明处理结论；发布后队列计数实时更新。
- 管理员：风险/待处理分层；指派教师、去分组、重发激活邮件均为可完成弹窗流程，完成后状态与计数更新。
- 用 headless Edge + CDP 脚本真实点击走查三端，23 张关键步骤截图存 `docs/competition/screenshots/issue-33/v1/`；探针确认 amber 0、无横向溢出、无 <11px 文字。
- 正式同步：`design/tokens.json` 升 v1.1.0（紫 #544BC6、绿 #2F7A4F、warning 改中性墨、红仅真实风险、页面白底）；`tokens.css` 由脚本重新生成；对比度复核发现三级文字与控件边框不足，修正为 #6E6C78（5.15:1）与 #8F8D99（3.26:1）；`docs/design-system.md` 色彩/对比度/焦点章节同步；`npm run check` 与 `contrast:check` 全部通过。
- 未实现项如实记录：真实文件上传、后端/AI 服务对接、批量操作、课程设置编辑（原型中仅供查看）。

### 12. 提交（2026-11-14）

- 用户确认"没问题的话可以先提交了"。提交前复核：`npm run check`、`contrast:check` 通过；`.gitignore` 覆盖 `node_modules/`、`dist/`；README 改动与 #33 交付一致。
- 在 `feat/design-system` 执行 `git add`（README.md、design/、docs/design-system.md、docs/competition/）与 `git commit`；本记录所在提交即该 commit。未推送、未创建或合并 PR、未修改 `main`；推送与 PR 仍待用户另行确认。
- 同日用户另行确认"推送并创建 PR"：`git push -u origin feat/design-system` 成功，`gh pr create` 创建 [PR #63](https://github.com/1838413495-stack/eelab/pull/63)（base `main`）。合并仍待人工 review；本条补记随后续提交推送。

### 13. 学生编写体验与编辑器信息架构（issue #34，2026-11-14）

用户决策：

- 在核对仓库现状（v1.1 已提交、PR #63 待合并）与 #34 分析后指示"开始做34"；C 线以 #34 起头连起来跑，批内顺序 #34 → #35 → #41 → #36 → #39 → #38 → #37 → #40 → #44 → #20；UI 代码等整套跑通再统一提交，本轮不提交。

Qoder 实际工作：

- `design/prototype/state.js`：exp05 追加 `templateVersion`/`lastSavedAt`/`edits`/`aux`/`freeSections`/`freeBlocks` 字段；保留 checklist 等既有字段，教师/管理员端不受影响。
- `design/prototype/app.css`：新增编辑器 IA 样式（三栏布局、章节大纲、检查面板、内容块表格、移动端折叠）；实测后修复两处布局：检查项按钮窄面板换行、520px 弹窗在 390px 视口裁切（`max-width: calc(100vw - 32px)`）。
- `design/prototype/student.html`：编写视图升级为数据驱动 IA——章节大纲（逐章状态 + 定位高亮）、模板章节锁定与两级自由补充、两层检查（必要项门槛 + 辅助建议可定位/可忽略留记录）、自动保存指示、提交确认弹窗（含辅助检查摘要）。列表 v1 与退回/修改流程一行未改。
- 新增 `docs/student-editor-ia.md` 交互说明：IA、章节 key 锚点约定（复用 `report_template_sections.key`）、两层检查模型、草稿/版本表达、编写→提交时序、与 #22/#24/#35/#41 边界、验收对照。
- 验证：in-app 浏览器与 headless Edge + CDP 真实点击——忽略/恢复留记录、定位高亮与大纲联动、自由章节/块增删、自动保存防抖、门槛与确认闭环；列表/退回/修改与教师/管理员端回归通过；1440/390 无横向溢出、最小字号 12px、控制台零异常。
- 6 张截图存 `docs/competition/screenshots/issue-34/`：01 桌面总览、02 定位高亮、03 忽略留记录、04 提交确认弹窗、05 移动总览、06 移动检查弹层。

Commit / PR：尚未提交，待用户统一确认（整套 UI 跑通后提交）。

### 14. 拉取远程更新并对齐 #34 契约（2026-11-14）

用户决策：

- 指示"去看远程仓库代码，有更新，全部拉到本地，对着新代码看看 34 是不是有地方需要修改"。

Qoder 实际工作：

- 拉取：先核对远程改动与本地 #34 未提交文件无重叠，再 `git fetch origin main:main` + `git merge --ff-only origin/main`，`c4563b8 → a38135b` 快进（含 PR #63 合并与后端 auth、对象存储、提交状态机 #9、队列/SSE、解析管道 #11、AI 适配、证据分析 #14、教学实验 #7 等模块）；本地 `main` 引用同步更新，#34 六个本地改动完整保留。
- 对照定稿契约找出差异：状态枚举八值（含 `PARSING`/`AWAITING_REVIEW`/`CONFIRMED`/`PUBLISHED`/`WITHDRAWN`，无 `AI_REVIEWED`）；版本类型 `SUBMISSION`（原稿误写 `SUBMITTED`）；自动保存 2s 限流 + 300s 合并窗口 + 1 MiB 容量闸；提交闸只查状态/幂等/判重，必填章节缺席在解析期落 `PARSE_FAILED` 异常、留空归评分；正文形状 `content.sections[key].blocks[].block_id`、偏移按码点；模板 `answer_type` 七值；证据结构 v1 冻结（`locator` 键表、不确定项 `code` 封闭集合）；`SUBMITTED` 无学生撤回边。
- `docs/student-editor-ia.md`：第 2 节补 content 形状/`answer_type`/`block_id` 与码点口径；第 3 节明确门槛是前端产品选择而非后端契约、辅助检查与 `ai_uncertainties` 分层；第 4 节重写为定稿契约（八值枚举 + 学生端显示映射 + 合法边 + 自动保存/幂等/判重参数）；第 5/6/8 节同步。
- `design/prototype/student.html`：提交后即时状态措辞由「已提交 · 待评阅」改为「已提交 · 解析中」（成功页、确认弹窗、列表动态行、重交 toast 共 5 处；exp03 等历史已解析报告仍显示「待评阅」，对应 `AWAITING_REVIEW`）；输入防抖 500ms → 2s 对齐 `REPORT_DRAFT_MIN_INTERVAL_S`。列表 v1 结构未动；未加撤回入口（`SUBMITTED` 无撤回边）。
- 验证：headless Edge + CDP 重生成 6 张截图（04 弹窗措辞更新），1440/390 无横向溢出、最小字号 12px、教师/管理员回归通过、控制台零异常；目检 04 确认新措辞渲染正确。

Commit / PR：尚未提交，仍待用户统一确认。

### 15. 同步桌面-only 基线并移植 #34（2026-11-14）

用户决策：

- 指示"拉取最新代码同步，现在应该是没有手机端的了，34/35 继续做下去"。

Qoder 实际工作：

- 拉取：`git fetch` + `--ff-only` 快进至 `07607d3`（PR #65 后端 #16 教师复核与成绩发布；PR #66 `feat/design-desktop-only`：移除手机端设计、tokens 升 v1.2、三端独立导航、可辨识状态色）。
- 调和：本地 #34 未提交改动先备份到临时目录并 `git stash push -u`，快进后 `stash apply`；`student.html`/`app.css` 与远程冲突，按"远程新基线 + 手工移植 #34 增量"重写合并，`state.js`/qoder-log/规范/截图从 stash 恢复。
- 移植结果：编写视图 IA 全量保留（大纲/两层检查/自由补充/自动保存/提交闭环），移动端结构全部移除（大纲 details、检查弹层、底栏、matchMedia 焦点逻辑、media query）；缺项标记由 v1.1 主紫改为 v1.2 warning 琥珀（`tag-warning`/`oi-status.missing`/空单元格），完成绿、进行中紫不变；「模板章节」标签改 `tag-neutral`（`tag-ink` 在 v1.2 为琥珀警示语义）。
- 验证：合并稿首跑 CDP 报 `window.route is not a function`，定位为表格空单元格字符串引号错配（单引号开头、反引号结尾）致内联脚本解析失败；修复后 `node --check` 通过，重跑脚本：01–04 四张桌面截图在新基线重生成，1440 无横向溢出、最小字号 12px、成功页「已提交 · 解析中」、列表「解析中/待评阅」、教师/管理员冒烟通过、控制台零异常；四张截图逐一目检。移动端截图 05/06 删除。
- `docs/student-editor-ia.md`：第 1 节 IA 表改桌面-only 单列；第 3 节标记语言改 v1.2 状态色口径（v1.1「无黄色、缺项主紫」作废）；第 5 节删窄屏弹层句；第 8 节验证改桌面-only 并追加同步记录。
- 备份 stash `eelab-34-pre-desktop-only-sync-20261114` 的删除被权限策略拦截（需用户确认），条目暂保留，不影响交付物；待用户确认后删除。

Commit / PR：尚未提交，仍待用户统一确认（整套 UI 跑通后提交）。

### 16. C→B 同步：#34 推送与 #19 简报（2026-11-14）

用户决策：

- 暂停 #35，先核对前端同步面。核对结果：#19 OPEN 零评论、无前端分支/目录；#21/#22/#24 被 #34 阻塞、#23 被 #35 阻塞，而 #34 交付物此前不在远程。
- 用户确认：现在单独提交推送 #34；简报发 #19 评论；为 #34 创建 PR。

Qoder 实际工作：

- 新分支 `feat/student-editor-ia`，commit `2a7d774`（原型三件套、`docs/student-editor-ia.md`、qoder-log、4 张桌面截图），推送 origin；创建 [PR #67](https://github.com/1838413495-stack/eelab/pull/67)（base main）。
- 简报全文经用户过目确认后发 [#19 评论](https://github.com/1838413495-stack/eelab/issues/19#issuecomment-6880713336)：#19 主题/请求层输入（tokens v1.2、api-conventions）、编辑器线契约、内容块线预告（KaTeX + CodeMirror 6 边界）、分工（登录页留 #44）。
- #35 随后恢复。

Commit / PR：#34 已推送并建 PR #67（用户确认）；合并仍待人工 review。

### 17. 内容块交互与视觉规范（issue #35，2026-11-14）

用户决策：

- C→B 同步完成后按连跑顺序恢复 #35。

Qoder 实际工作：

- `state.js`：块模型迁入 `reports.exp05.sections`（四态字段、caption/file/src/lang/code/head/rows；aux 编号前缀改派生）；localStorage key 升 v2。
- `student.html` 编写视图重写：插入菜单七值；四态状态机与逐类校验（公式白名单渲染 + 实时提示、代码括号配对、表头/表题、图片/附件格式与容量）；模拟上传弹窗（格式/容量失败 → 错误态）；图表编号按文档顺序派生、增删重排；SVG 模拟截图（空载正弦/负载削顶/共射电路）；附件卡片与下载模拟。
- 一致性修复：上传成功后补校验（空图题落错误态、必要项校验通过才完成）；错误态补「预览」重试；最小字号修到 12（公式上下标 75%、SVG 标签 13px、file-icon 12px）。
- 新增 `docs/content-blocks.md`：序列化契约（四态与编号不写入正文）、状态机与冻结文案、编号/格式规范、Tiptap 节点/命令映射（正式 KaTeX + CodeMirror 6）、验收对照。
- 验证：CDP 真实点击全断言通过（四态转换、编号 1/2/3 重排与回退、门槛 4/4、提交闭环、1440 无溢出、最小字号 12、三端零异常）；9 张 issue-35 截图；issue-34 四张截图在最终代码重生成。

Commit / PR：用户确认 #35 单独分支提交+推送+建 PR（同 #34 先例，解除 #23 阻塞）；提交 `d4ede52`（feat/content-blocks），PR #69（base main，叠在 #67 上）；备份 stash `eelab-34-pre-desktop-only-sync-20261114` 经确认删除。

### 18. AI 建议 / 教师确认 / 不确定性状态视觉语言（issue #41，2026-11-16）

用户决策：

- 核查远程进度后确认「前后端都完成」不成立：后端主线收口、B 线已合并，但 C 线 6 条设计规范未交付、#25/#30 缺页面。用户要求把成员 C 名下 8 条全部做完。
- #36–#39 的原型/规范与已合并的教师端实现（#26–#29）冲突时：**以设计规范为准，顺手把前端改到符合规范**。
- 节奏：按依赖顺序连续做完，每条一个 commit，最后一次性汇报；推送与 PR 等汇报后再确认。
- 原型图标方案二选一时选 1：原型自带内联 SVG，规范登记「以 #33 图标资产为准」，不抽公共图标模块。

Qoder 实际工作：

- 补齐被四处引用却不存在的事实源 `docs/ai-visual-language.md`：一句话规则 + 五层语义（L1 来源 / L2 判断 / L3 处置 / L4 证据 / L5 留痕）+ 色彩与非色彩通道表和 4 条禁则 + 封闭词表（verdict 两态、九 `code` 的图标/默认严重度/操作入口/定位口径、severity 三档、status 三态）+ 数字口径 + 证据标识 + 修改留痕与发布边界 + 无障碍 + 落点与偏差登记 + 验收对照。
- 前端唯一词表 `features/aiState.ts`：`AI_DISCLAIMER` / `AI_DRAFT_DISCLAIMER`、`VERDICT_NHR_LABEL`、`AI_TOTAL_WITHHELD_LABEL`、来源 `provenanceOf`、九 code 标签与图标、severity tone/label/icon、处置态标签、`fieldStatusTone`、`formatConfidence`、证据 kind/source 文案（从 `review.ts`、`taskDraft.ts` 迁入并删除重复映射与死代码 `TASK_FIELD_STATUS_TONE`）。
- 新组件 `components/AiStateTag.tsx`（`UncertaintyTags`）：严重度标签 + code 图标与文案 + 处置态 + 处置人/时间留痕；`TeacherReviewDetailPage` 疑点区、AI 维度行 NHR、AI 建议总分三态、`缺引用`、置信度小字全部改走词表；`TeacherHome` 队列计数标签与 AI 预评列同步；`TaskFieldReviewCard` 的来源用容器、处置用标签按规范归位。
- mock 补一条 `OVERRIDDEN` 中危疑点（`CRITERIA_AMBIGUOUS`），使「已改判」留痕有真实数据可演示。
- 原型 `teacher.html` 新增 `#states` 状态语言三屏（五层与色彩 / 九 code / 数字与留痕），`app.css` 加 `.prov-ai` / `.prov-teacher` / `.unc-*` / `.ev-chip` / `.matrix` / `.tag-processing`；九 code 图标由 ASCII 字形换成内联 SVG 路径；疑点「定位」入口跳回 linxiao 复核屏并点亮锚点。
- 修掉规范定稿时发现的偏差：教师为准由琥珀改成功绿、`ACCEPTED`/`OVERRIDDEN` 分流为 success/processing、置信度统一百分比取整、`ConflictOutlined`（v6 未导出）改 `DiffOutlined`、`PRESENT` 不再固定绿、批阅页 4 处 `#eef0f2` 硬编码换成 `var(--eelab-color-neutral-border-subtle)`。
- 验证：`npx tsc --noEmit` 无输出；`npx vitest run` 33 文件 294 测试全通过（含新增 `features/aiState.test.ts` 9 条词表与禁则守卫）；浏览器实测 `/teacher/reviews/307`（高危未处置 + 已采信 + 已改判留痕）、`/teacher/reviews/308`（NHR 不给总分 + 缺引用）与原型 `#states` 三屏，控制台无异常；5 张 issue-41 截图。

Commit / PR：#41 单条 commit 落在本地分支 `feat/role-c-design`；推送与 PR 待 8 条全部完成后统一确认。

### 19. 批阅工作台布局与证据定位（issue #36，2026-11-16）

用户决策：

- 沿用上一轮三条约束：以设计规范为准并顺手把前端改到符合规范、按依赖顺序连续做完、每条一个 commit 最后统一汇报。

Qoder 实际工作：

- 先核对本屏已有的事实源：`docs/review-workbench.md` 是 B 线 #29 的实现记录（commit `6458674`），不是空白文件。**Qoder 初次误以 Write 整体覆盖了它**，随即用 `git show 6458674:docs/review-workbench.md` 恢复原文，改为在文末追加「补充：布局、滚动与定位动线（issue #36）」章节（36.1–36.7），并把原文两处「双向交叉引用归 #36」改写为 #36 的收敛结论。B 线记录未丢失，本条如实登记该失误。
- 规范定稿：36.1 三栏宽度与滚动（6/11/7、`SIDE_COL` 口径、窄屏堆叠顺序正文→教师决定→AI 预评）；36.2 定位四步（徽标→滚动→点亮 2.4s→回执），定稿为**单向**定位，上下文由吸顶面板保证，不做反向跳转；36.3 疑点区块字段；36.4 聚焦模式（视图过滤不改判定、折叠必须报数、两层口径不同且界面必须说清）；36.5 五步动线表；36.6 落点与偏差；36.7 验收对照。
- 前端 `TeacherReviewDetailPage.tsx`：左右两栏包 `SIDE_COL`（sticky + 栏内独立滚动），页面顶部加 antd `Steps` 复核动线（`FLOW_STEPS` 五步，当前步由 `stale / 未处置高危 / 未给分维度 / 闸门 / 已确认` 真实状态推导，不靠手点）。
- 原型 `teacher.html`：新增疑点区块 `UNC_BY_REPORT`（沿用 #41 九 code、严重度、置信度、处置态与锚点）、AI 卡「聚焦疑点」开关、`.flow` 五步条、队列「重点复核」页签；`data-anchor` 定位改为已在复核屏则原地点亮、否则跳转后点亮（`jumpToAnchor()`），并删除死函数 `locate()`；`app.css` 加 `.flow`（完成用 success、当前用主色反白）与 `.loc-receipt`。
- 规范定稿后自查出的四处偏差，均已改到与文档一致：① 原型正文卡缺 36.2 第四步「回执」，补 `loc-receipt`（文案只写到小节，不编造块级目标）；② 原型队列「AI 预评」列实际显示的是「待确认/已确认」（我的批阅态），与列名不符，改为按 #41 §4.1 给 `AI 建议 N / 100` 或「待人工判断」；③ 聚焦开关的说明文案写「口径同队列『重点复核』」属过度声明——详情聚焦含已处置与低危疑点维度，队列 FOCUS 只按未处置高/中或待人工判断，改为写明两者口径不同；④ 原型同时存在吸顶面板与右下角「↑ 返回评分处」浮钮，违反 36.2「两种做法取其一」，按前端同口径保留吸顶、删除浮钮及其 CSS 与 `scrollScore()`。
- `.report-body h3:first-child` 选择器在插入回执条后不再命中首个小节标题（会把标题挤下去），改为 `:first-of-type`。

验证：

- `npx tsc --noEmit` 无输出；`npx vitest run`（pages / mocks / reviewContract / features 子集）19 文件 188 测试全通过。
- 浏览器实测前端 `/teacher/reviews/307`：`getComputedStyle` 两侧栏 `position === "sticky"`，滚动到第 4 节后两侧 `top ≈ 7px` 仍在视野内、中栏正文 `top` 变负；`Steps` 当前步为「处置高危疑点」。
- 原型走查（真实点击）：定位后回执文案 `定位：三、仿真与波形（证据所在小节）`、`.lit` 点亮、浮钮已不存在；`#states` 与队列 5 行回归正常；控制台零消息。
- 截图 5 张存 `docs/competition/screenshots/issue-36/`：01 前端动线+吸顶、02 原型复核屏（flow=5、疑点 3 条）、03 聚焦模式开启（维度 10→6、隐藏报数）、04 队列重点复核页签（3 行 + AI 预评列）、05 定位回执。

Commit / PR：#36 单条 commit 落在本地分支 `feat/role-c-design`；推送与 PR 待 8 条全部完成后统一确认。

