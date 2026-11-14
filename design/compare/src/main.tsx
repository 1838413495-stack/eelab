import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import "antd/dist/reset.css";

import { eelabTheme } from "../../antd-theme";
import "../../tokens.css";
import "../../global.css";
import "./compare.css";
import "./white.css";
import "./middle.css";
import Scenario, { type Variant } from "./Scenario";
import WhiteScenario from "./WhiteScenario";
import MiddleStudent from "./MiddleStudent";
import MiddleTeacher from "./MiddleTeacher";
import { summerTheme } from "./summer-theme";
import { whiteTheme } from "./white-theme";

const params = new URLSearchParams(window.location.search);
const requested = params.get("variant");
const variant: Variant =
  requested === "proposal" || requested === "white" || requested === "middle"
    ? requested
    : "current";
const page = params.get("page") === "teacher" ? "teacher" : "student";

document.body.dataset.variant = variant;
document.body.dataset.page = page;

const theme =
  variant === "white" || variant === "middle"
    ? whiteTheme
    : variant === "proposal"
      ? summerTheme
      : eelabTheme;

const content =
  variant === "middle" ? (
    page === "teacher" ? (
      <MiddleTeacher />
    ) : (
      <MiddleStudent />
    )
  ) : variant === "white" ? (
    <WhiteScenario />
  ) : (
    <Scenario variant={variant} />
  );

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ConfigProvider locale={zhCN} theme={theme}>
      {content}
    </ConfigProvider>
  </StrictMode>,
);
