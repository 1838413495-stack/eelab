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
  pages/               # 各端首页占位与登录页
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
- 想脱离后端演示：`VITE_MOCK_MODULES=auth,meta,...` 加上 auth/meta。此时 mock 登录**不校验口令**（`ACCOUNTS` 表按登录名给身份），仅供无后端跑通请求层与三端切换，不代表真实鉴权。
- `onUnhandledRequest: "bypass"`：列表外的请求透传给 dev proxy，因此 mock 与真实后端可并存。
- UI 顶部的 `ServiceStrip` 会显示后端 meta 并列出被 mock 的模块，评审时不会把假数据当成已交付功能。
- mock 复用同一套信封（`mocks/envelope.ts`），保证测的是真实解包路径。

## 6. 代码风格

- TS `strict` + `verbatimModuleSyntax` + `noUnusedLocals/Parameters`：类型引用用 `import type`，避免运行时导入。
- ESLint flat config（`eslint.config.js`）：typescript-eslint recommended + react-hooks + react-refresh；生成类型与 `public/mockServiceWorker.js` 不参与 lint。
- 不为省事建 barrel re-export；`api/modules/*` 一模块一文件，边界即后端模块边界。
- 注释只写"为什么"（契约约束、踩过的坑、归属 issue），不复述代码在做什么。

## 7. 明确不做 / 已知遗留

- 登录页与三端界面是占位，设计归 #44→#20/#33/#41。
- 未实现的菜单项以禁用态标注归属 issue（#22/#26/#27/#28/#29/#30/#31/#32），不造空页面。
- 构建产出单包 >500 kB 的警告未处理：首屏分包/懒加载留给有真实路由树之后再做，现在拆只会给占位页增加噪声。
- 测试目前只覆盖请求层（`client.test.ts` 7 例：头注入、409/401/429、非信封、204、参数过滤）；组件级测试需要 `@testing-library` + jsdom，等 #20 出真实界面再引入，不在骨架里铺空壳。
