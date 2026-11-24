# 前端工程骨架与状态/请求层规范（issue #19）

Vite + React + TypeScript + Ant Design 的工程基座，含三端路由骨架、统一请求层、会话与查询缓存的状态层，以及可脱离后端跑通请求链的本地 mock。

**验收对照**
- 三端路由可切换：`/student`、`/teacher`、`/admin` 按角色守卫互斥进入，菜单按归属 issue 渲染禁用项。
- 请求层统一处理鉴权与错误：信封解包、`code` 分支、401 清会话并回登录页、429 读 `Retry-After`、非信封响应兜底为 `COMMON_INTERNAL_ERROR`。

本骨架**不是**登录页与三端界面设计（归 #20 体验、#33/#41/#44 视觉）；那些页面以最小可用形态存在，只为验证这条链跑通。

---

## 1. 命令

在 `frontend/` 下执行（需要 Node ≥ 20.19；本机已装 Node LTS）：

| 命令 | 作用 |
|---|---|
| `npm run dev` | 起 Vite dev server（默认 5173），`/api`、`/healthz`、`/readyz` 代理到 `VITE_DEV_API_TARGET` |
| `npm run build` | `tsc --noEmit` 通过后 `vite build`，产物在 `dist/` |
| `npm run preview` | 预览 `dist/` 构建产物 |
| `npm run typecheck` | 仅类型检查 |
| `npm run lint` | ESLint（flat config） |
| `npm run test` | `vitest run`，当前覆盖请求层行为 |
| `npm run gen:api` | 从 `../docs/api/openapi.json` 生成 `src/api/types/openapi.d.ts` |
| `npm run check:api` | 校验已提交类型与契约快照逐字节一致（后端改了接口没人重生成时报警） |

环境见 [.env.example](.env.example)：`VITE_API_BASE_URL` 默认相对路径走代理；`VITE_DEV_API_TARGET` 由 `vite.config.ts` 用 `process.env` 读取（dev 代理目标）；`VITE_MOCK_MODULES` 决定哪些模块被 MSW 接管，仅 DEV 生效。

## 2. 目录约定

```
src/
  api/
    client.ts          # 唯一出入口：注入 Bearer/X-Request-ID、解信封、按 code 抛 ApiError
    envelope.ts        # Envelope 形状、ApiError 类、code→中文提示、可重试判定
    config.ts          # API_BASE_URL / MOCK_MODULES，全部来自 VITE_ 变量
    queryClient.ts     # TanStack Query 客户端与失效/重试策略；IDENTITY_QUERY_KEY
    modules/           # 按后端模块分文件：auth / meta / teaching / experiments / reviews / grades
    types/
      openapi.d.ts     # 生成物，勿手改；由 gen:api 覆盖
      draft.ts         # 契约草案类型（后端未交付模块的临时形状，交付后删除）
  mocks/               # MSW handlers，按模块拆分，envelope.ts 复用同一信封
  stores/session.ts    # zustand：令牌 + 身份，sessionStorage 持久化；登录/登出对缓存的影响
  hooks/useIdentity.ts # 以 GET /auth/me 为准的身份查询
  router/              # createBrowserRouter、RequireRole 守卫、AuthBoundary 会话失效出口、navigation 常量
  layouts/RoleLayout.tsx  # 顶栏身份 + 侧边菜单 + mock 提示条的三端共用骨架
  components/          # RequestState（加载/错误规范）、ServiceStrip（后端/ mock 状态）
  pages/               # 产品首页（LandingPage + landing.css + landingMocks，懒加载）、登录页与三端页面
  e2e/                 # Playwright：a11y.spec.ts（axe 目标集）与 visual.spec.ts（win32 视觉基线）
```

约定：跨目录引用一律走 `@/` 别名；`api/modules/*` 是唯一发请求的地方，页面与组件不直接 `fetch`。

## 3. 请求层规范

对齐 [docs/api-conventions.md](../docs/api-conventions.md)，落到 `src/api/client.ts`：

- **只分支于 `code`，绝不解析 `message`**（规范第 3 节）。`message` 是给人看的中文，可随文案变动。`ApiError.code` 保留后端原值，`CODE_HINTS` 只在没有后端文案时兜底。
- **返回值即 `data`**：`request()` 成功返回信封里的 `data`（无数据为 `undefined`）；`details` 只在抛出的 `ApiError` 上可见，方便错误 UI 读取。
- **请求头**：自动带 `Authorization: Bearer <token>`（有令牌时）、32 位 hex `X-Request-ID`（客户端生成，链路追踪）、`Idempotency-Key`（`options.idempotencyKey`，提交/导入/导出用）。
- **401 统一处理**：无论业务 `code` 是缺令牌 / 口令错 / 会话过期，后端都用 401 表达且令牌无刷新接口——请求层一律清本地会话并通知应用根（`setUnauthenticatedHandler`），跳转决定权在 `AuthBoundary`/`RequireRole`，请求层不碰路由器。
- **429**：`Retry-After` 头与 `details.retry_after` 任取其一即接受（规范第 4 节要求两处同值）。
- **204**：直接返回 `undefined`，不尝试解析信封。
- **非信封兜底**：`ok` 且无 `code`、或反向代理返回 HTML 等，统一抛 `COMMON_INTERNAL_ERROR`，把上游畸形响应挡在类型边界内。
- **重试**：TanStack Query 只对 `isRetryable()`（网络错误 / 5xx / 429）退避重试，最多 2 次；业务错误不重试。

## 4. 状态层规范

- **会话**：`stores/session.ts` 用 zustand，令牌与身份存 `sessionStorage`（关标签即失效，公共机房不留令牌）。角色与可见范围**不信任本地副本**，每次以 `GET /auth/me` 现算（规范第 8 节：后端无刷新令牌，权限即时生效）。
- **缓存键约定**：`[module, resource, params]`，如 `["auth","me"]`、`["reports", {status}]`。失效按模块前缀 `queryClient.invalidateQueries({ queryKey: ["reports"] })`。
- **换人不换缓存**：`setSession()` / `clear()` 都会 `queryClient.clear()`。这是踩过坑的地方——漏掉时，教师登录后守卫仍读到上一个学生的缓存身份，界面仍渲染学生端。规则钉在 store 一处而非各页面。
- **会话失效原因**：401 记录一次性 `reason`（`router/sessionNotice.ts`），`AuthBoundary` 与 `RequireRole` 两条出口共用，避免竞争时丢参数；登录成功即清除，正常登出不会误显示"会话已失效"。

## 5. 本地 mock 策略

判据见 `qoder-trail/TRAIL.md` T0003：

- 默认只 mock **main 的 openapi 快照里还没有端点**的模块：`teaching,experiments,reviews,grades`。`auth/users/files/reports/ai-reviews` 打真实后端。
- 想脱离后端演示：`VITE_MOCK_MODULES=auth,meta,...` 加上 auth/meta。此时 mock 登录**不校验口令**（`ACCOUNTS` 表按登录名给身份），仅供无后端跑通请求层与三端切换，不代表真实鉴权。演示账号见第 8 节——**只记在文档，登录页与任何 UI 不得明文渲染账号口令**。
- `onUnhandledRequest: "bypass"`：列表外的请求透传给 dev proxy，因此 mock 与真实后端可并存。
- UI 顶部的 `ServiceStrip` 会显示后端 meta 并列出被 mock 的模块，评审时不会把假数据当成已交付功能。
- mock 复用同一套信封（`mocks/envelope.ts`），保证测的是真实解包路径。

## 6. 代码风格

- TS `strict` + `verbatimModuleSyntax` + `noUnusedLocals/Parameters`：类型引用用 `import type`，避免运行时导入。
- ESLint flat config（`eslint.config.js`）：typescript-eslint recommended + react-hooks + react-refresh；生成类型与 `public/mockServiceWorker.js` 不参与 lint。
- 不为省事建 barrel re-export；`api/modules/*` 一模块一文件，边界即后端模块边界。
- 注释只写"为什么"（契约约束、踩过的坑、归属 issue），不复述代码在做什么。

## 7. 明确不做 / 已知遗留

- 登录页、产品首页与三端界面已按 #33 的设计系统（单一青绿）落地；未收口的视觉细节仍按 issue 队列推进，不在本文另列清单。
- #21 学生端只交付"提交动线"：任务列表、要求查看、报告状态与版本查看、提交/撤回；报告正文的只读预览保留在报告页。#22 的结构化编辑器见下条，块内专业编辑（KaTeX/CodeMirror）见 #23 条，提交前辅助检查归 #24，成绩反馈归 #25。DRAFT 的下一步文案已是"继续撰写"。
- #22 编辑器已交付：七类块（文本/公式/表格/电路图/波形图/代码/附件）与四态（空/编辑/错误/预览）接通；`free: true` 是自由块的可删除标记，不是第八类块。草稿保存是真实请求——停止输入 2 秒、上传成功或块改动触发 `PATCH /reports/{id}/draft`，带 429 `Retry-After` 退避、1 MiB 预检、sessionStorage 暂存与刷新恢复；离开页面时未保存内容有拦截。版本回滚在报告页"查看"旧版时提供，复制为新版本，不删历史。
- #22 的块字段与规范第 1 节一致：`formula.src`、`code.lang/code`、`table.caption/head/rows` 都结构化存储；`free` 只是前端可删除标记，后端正文按自由 JSON 接受，不依赖模板白名单。
- 章节纯文本按后端 #11 实测口径：表格逐格换行、`code.lang` 与附件文件名计入；规范第 5 节的"行内空格连接"已加实现勘误。
- #22 上传以后端 `files/service.py` 的 `CATEGORY_POLICY` 为唯一事实源：图片 png/jpeg/webp/gif、附件 pdf/zip/doc(x)/xls(x)/ppt(x)/txt，前端再限 10 MiB；SVG 可携带脚本且不内联预览，CSV 需另存 XLSX 或打包 ZIP。
- 列表一律逐页收集（`src/api/paginate.ts` 的 `collectAllPages`，页长夹在契约第 7 节的 1..100）：只取第 1 页会让后面的任务消失、已有报告被 join 成"尚未创建"。取不全时 `truncated` 必须在界面说明，不许静默少列。
- 生效模板决定必要项，模板请求失败时禁用提交并给出重试入口；模板确实没有必要项时单独说明，不与"0/0"混为一谈。
- 未实现的菜单项以禁用态标注归属 issue（#26/#27/#29/#30），不造空页面。
- #23 已交付：公式块的校验与渲染都走 `src/features/formula.ts` 一个入口（`katex.renderToString`，`trust: false`），编辑态输入即出实时预览，报错文案仍按 #35 冻结口径映射，KaTeX 的英文 ParseError 只作兜底；必要项完成度在报告页也只调这一个函数，不允许界面与校验各有一套。代码块是 CodeMirror 6 NodeView，python/c/cpp 与 matlab（Octave 流式模式，CM6 无官方 MATLAB 包）按需动态 import；块内按键与粘贴一律 `stopPropagation`，不让 ProseMirror 抢 Enter/Backspace/Ctrl+Z。括号配对检查改为先剔除字符串与注释再配对，注释符随语言走（`//`、`/* */`、`#`、`%`），修掉了此前把 C/MATLAB 注释当代码判错的旧口径；MATLAB 的 `'` 兼作共轭转置，只有前一个非空白字符是操作数时才按转置放行（`A'`、`A.'`、`x(1)'`），否则仍按字符串处理，`'it''s'` 的连写引号也不会被当成提前闭合。
- #24 已交付：编写辅助检查是**不拦截提交**的建议层（`src/features/checks.ts`），与必要项门槛、提交后 AI 不确定项分属三层。三条规则：表格空单元格聚合、数值列符号表头缺单位、波形图注缺「空载/负载」；图/表前缀派生。编辑器右栏「辅助检查 · 建议」可定位（`focusBlock` 命令）/忽略/恢复，忽略记录 `{ id, ignored_at, actor }` 挂正文顶层 `check_ignores` 随自动保存与提交快照保存（后端解析只读 `sections`，不改后端）；报告页提交确认展示未处理/已忽略条数与记录去向。
- #28 已交付教师提交管理台（`/teacher/submissions`，口径见 `docs/submission-console.md`）：课程/实验收敛作用域，四个 Tab 共用「名单 × 报告」数据——**未提交**由 `roster-gaps` 现算并区分从未创建/草稿未提交/退回未重交/已撤回，**异常**只列 OPEN 并可标记已处理（后端幂等），**待复核**只认 `AWAITING_REVIEW`，**全部**支持多选批量退回/确认/重解析。批量按钮要求选中项**全部**满足门槛（`allRowsMatch`），`PARSING` 不可退回/确认，执行结果逐项汇总成败。导入历史报告走「前端预检（PDF/DOC/DOCX/TXT ≤80 MiB）→ 文件上传 → `POST /reports/import` + `Idempotency-Key` → 按批次回查明细」，部分失败按 `failed_items[]` 如实展示；导入报告 `source=IMPORTED`，与正常提交同权进入解析管线。上游 #39 视觉走查未到前按现有 token/`StatusTag` 实现，不改数据口径。
- #31 已交付管理员工作区（`/admin`，口径见 `docs/admin-console.md`）：用户与角色、课程、教学班、操作记录四页签。账号表逐页取全后在前端按姓名/学号/邮箱/电话筛，角色过滤与角色变更走独立接口并留痕；课程编号创建后不可改，删除遇 `TEACHING_COURSE_IN_USE` 只报错不级联；教学班教师与名单都是全量替换，保存后按 `added_count/removed_count` 汇报；操作记录只读、时间倒序，支持操作人/动作/对象过滤，筛选项变化回第 1 页。后端新增 `GET /operation-logs`（仅管理员），写入口仍分散在各业务模块的 `record_operation()`；`POST /users/import` 本轮明确不做。
- 分包按"库"切，不按组件切：`vendor-react`、`vendor-tiptap`、`vendor-codemirror`、`vendor-katex`（`vite.config.ts` 的 `manualChunks`）。antd/rc/icons **不再手工分块**（#23）：手工切会造出跨 chunk 循环初始化，改由 rollup 按实际引用切——首屏用到的组件留在入口块，`Table` 等重量组件随各自页面按需下载（单独 165 kB 块）。报告页与撰写页整体懒加载，列表页与登录页不下载 KaTeX/CodeMirror；三端外壳 `RoleLayout` 也在 `RequireRole` 里懒加载（Suspense 骨架兜底），登录页不再为菜单与抽屉买单。实测入口块 **541.64 kB raw / 182.26 kB gzip**（外壳懒加载前 603.85 kB raw，超阈值 0.6%），登录首屏传输（html + 入口 + vendor-react + css）**299.58 kB**、其中 JS 294.19 kB（改前 318.66 / 312.86）；产品首页 `/` 同口径 **313.71 kB**，多出来的是首页懒加载块 JS 8.85 kB + CSS 5.27 kB——复刻画面那套假界面（`src/pages/landingMocks.ts` + `landing.css`）只跟 `/` 一起下载，三端工作台与登录页不为它买单；口径为浏览器实际收到的响应体加头、十进制 kB，与 vite 警告的 raw 口径一致。首页与登录页两张品牌图另计 92.27 kB（mascot 84.20 kB），是首屏剩下的最大单项。`chunkSizeWarningLimit` 保持 600 kB 未抬：入口降到阈值以下后构建警告自然消失，不靠调阈值掩盖超大块。
- 测试覆盖请求层、异步进度 hook 与 #21 学生动线的纯函数：`client.test.ts`（头注入、409/401/429、非信封、204、参数过滤）、`sse.test.ts`、`reports.test.ts`、`experiments.test.ts`（详情/模板/素材路径与默认分页）、`useReportParseProgress.test.ts`、`useReviewJobProgress.test.ts`（含切换任务时的状态重置）、`features/studentTasks.test.ts`（实验 × 报告 join、下一步分发、截止口径）、`features/reportView.test.ts`（状态机→阶段、正文抽取、必要项完成度）、`features/formula.test.ts`（KaTeX 输出含 MathML、空源码、五类常见错误的冻结文案、未映射错误保留原文、以及旧白名单误杀的合法输入 `a \ b`/`\approx`/pmatrix/`\sqrt[3]{x}`/积分号必须通过）、`features/checks.test.ts`（#24 三规则、编号前缀派生、忽略记录读写脏数据丢弃、未处理/已忽略分区）、`api/paginate.test.ts`（逐页收集、越界页终止、重复条目去重、撞上轮数上限标 truncated）、`api/paginate.lists.test.ts`（小页长打在 mock 端点上，跨页 join 后最后一页的实验仍带着自己的报告）、`pages/StudentReportPage.test.tsx`（模板失败禁用提交 + 重试恢复、模板无必要项不说 0/0、旧版回滚复制为新版本且最新版不给入口；jsdom 下 msw 的 node 拦截不走 fetch 链，故用 `vi.mock` 只替网络出入口）、`hooks/useDraftAutosave.test.tsx`（2 秒防抖边界、429 退避、网络失败保留本地并重试、1 MiB 预检不发请求、离页拦截、卸载即时保存、刷新恢复、只读不保存）、`pages/StudentReportEditorPage.test.tsx`（插入块触发自动保存与指示器、恢复上次未保存改动、只读态无提交入口）、`features/editor/editor.test.ts`（命令与 doc 契约）、`features/editor/views.test.tsx`（真 Tiptap + React NodeView：四态轨迹、预检不过不发上传请求、删块后图号回退、补充章节可改名不可换 key、公式实时预览与 CodeMirror 挂载/外部同步/切语言不丢内容）、`api/modules/reports.management.test.ts`（#28 导入 body/幂等键、批次明细、异常查询与处理说明、名额缺口查询、退回原因与确认路径）、`features/submissions.test.ts`（异常标签、四类缺口口径、退回/确认门槛、批量门槛空集/混合集、只收 OPEN）、`pages/TeacherSubmissionsPage.test.tsx`（默认实验与缺口行、异常 Tab、待复核筛选与退回取消、无实验时导入置灰）、`features/admin.test.ts`（角色兜底、关键字筛选、时间格式、动作/对象可读化）、`api/modules/admin.test.ts`（#31 账号逐页收集与角色过滤、创建/资料修改/角色变更请求口径、操作记录筛选与分页）、`pages/AdminHome.test.tsx`（四页签并存、课程与教学班加载、操作记录中文动作与对象）、`mocks/editorContract.test.ts`（线格式与后端 save_draft 判定顺序、429 与容量闸）、`router/navigation.test.ts`（角色侧栏每个菜单 key 都能匹配到真实路由，不许落到 404 通配——成绩分析入口曾经只注册了 `analytics/:experimentId`，点侧栏就 404）。用 `@testing-library/react` + `jsdom` 跑 `renderHook` 与页面级渲染，其余组件级 UI 快照测试仍待真实界面稳定后引入。

## 8. 演示账号与种子（仅文档记录，不上页面）

安全约定：演示凭据只存在于本文档与种子脚本的终端输出，登录页等任何 UI 不得明文展示账号或口令。

**MSW 演示身份**（仅 DEV 且 `VITE_MOCK_MODULES` 含 `auth`；mock 不校验口令，任意非空值即可）：

| 登录名 | 角色 |
|---|---|
| `2024001` | 学生 |
| `lin` | 教师 |
| `admin` | 管理员 |

**真实后端种子**：`deploy/scripts/seed_demo.py`（#18 官方种子，唯一一份；幂等，`DEMO-RC101` 课程已存在就跳过，重灌用 `docker compose down -v` 起干净栈）：

```bash
cd deploy && cp .env.example .env && docker compose up -d   # 前置：编排在跑
sh deploy/scripts/seed.sh                                   # 默认 24 人、口令 Demo-2026!
sh deploy/scripts/seed.sh --class-size 24 --extra-students 0 --password 'Demo-2026!'
```

| 登录（学号或邮箱） | 角色 |
|---|---|
| `20260001` … `20260024` / `demo-student{n}@eelab.test` | 学生（电子2401班；另有 `demo-student-b*/c*` 各 12 人） |
| `demo-teacher1@eelab.test` | 教师（电子2401/2402 主讲，2401 协同） |
| `demo-teacher2@eelab.test` | 教师（电子2401 协同，数逻2401 主讲） |
| `demo-admin@eelab.test` | 管理员 |

种子同时写入两门课程、三个教学班与名单、已发布实验与生效模板/量规，以及覆盖
`DRAFT / SUBMITTED(+PARSE_FAILED) / AWAITING_REVIEW / PUBLISHED` 的报告、AI 结果与发布批次，
供 #19/#32 及成绩反馈联调。
