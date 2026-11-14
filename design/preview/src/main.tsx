import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import "antd/dist/reset.css";

import { eelabTheme } from "../../antd-theme";
import "../../tokens.css";
import "../../global.css";
import "./showcase.css";
import App from "./App";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ConfigProvider locale={zhCN} theme={eelabTheme}>
      <App />
    </ConfigProvider>
  </StrictMode>,
);
