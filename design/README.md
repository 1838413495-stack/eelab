# EELab Design System

三端共用的设计 token、Ant Design 主题与组件预览。完整规范见 [`docs/design-system.md`](../docs/design-system.md)。

## 目录

```text
design/
├── tokens.json          # 唯一事实源
├── tokens.ts            # 类型化导出 + 角色/状态元数据
├── antd-theme.ts        # Ant Design 6 ThemeConfig
├── tokens.css           # 由 tokens.json 生成，勿手改
├── global.css           # 排版、焦点、容器、表格滚动、触摸基线
├── scripts/
│   ├── build-tokens-css.mjs
│   └── check-contrast.mjs
└── preview/             # 仅用于验收主题，不是正式前端
```

## 运行预览

需要 Node.js 20.19+ 或 22.12+（本次在 Node.js 24 验证）。

```bash
cd design
npm ci
npm run dev
```

打开 `http://127.0.0.1:4173/`。预览包含三种角色切换，但基础控件保持一致；学生、课程、表格数据均为虚构示例。

## 检查

```bash
npm run check           # tokens.css 是否漂移 + TypeScript
npm run contrast:check  # WCAG 对比度
npm run build           # 检查 + 生产构建
```

修改 `tokens.json` 后：

```bash
npm run tokens:build    # 重新生成 tokens.css
npm run check
```

## 接入正式前端

将 `tokens.json`、`tokens.ts`、`antd-theme.ts`、`tokens.css`、`global.css` 复制到 `frontend/src/design/`，在入口按顺序导入并包裹应用：

```tsx
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import "antd/dist/reset.css";
import "./design/tokens.css";
import "./design/global.css";
import { eelabTheme } from "./design/antd-theme";

createRoot(document.getElementById("root")!).render(
  <ConfigProvider locale={zhCN} theme={eelabTheme}>
    <App />
  </ConfigProvider>,
);
```

注意：

- 使用 antd 6.7.0；`Alert` 使用 `title`，`Space` 使用 `orientation`。
- `tokens.ts` 依赖 `resolveJsonModule`。
- 业务代码使用 `tokens` 或 `var(--eelab-...)`，不要硬编码色值。
- 不要为三个角色分别创建主题。
- 完整接入、验证步骤与禁止事项见 [`docs/design-system.md`](../docs/design-system.md) 第 10–12 节。

## 边界

本目录只交付 #33 的设计系统与预览，不包含登录页（#44）、批阅工作台（#36）或正式前端工程。预览页不可直接作为产品页面部署。
