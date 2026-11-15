import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { ok } from "@/mocks/envelope";

/** 与 main 上 GET /api/v1/meta 的真实返回同构，用于完全脱离后端跑演示。 */
const META = {
  app: "eelab",
  env: "dev",
  version: "0.0.0",
  commit: "mock",
  api_prefix: API_BASE_URL,
  modules: [
    { name: "auth", prefix: "/auth", description: "认证与会话" },
    { name: "users", prefix: "/users", description: "用户与角色" },
    { name: "files", prefix: "/files", description: "对象存储与文件服务" },
    { name: "reports", prefix: "/reports", description: "报告提交与版本" },
    { name: "ai_reviews", prefix: "/ai-reviews", description: "评阅任务与进度" },
  ],
};

export const metaHandlers = [http.get(`${API_BASE_URL}/meta`, () => ok(META))];
