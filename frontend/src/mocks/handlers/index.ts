import type { RequestHandler } from "msw";
import { aiReviewsHandlers } from "@/mocks/handlers/aiReviews";
import { authHandlers } from "@/mocks/handlers/auth";
import { experimentsHandlers } from "@/mocks/handlers/experiments";
import { filesHandlers } from "@/mocks/handlers/files";
import { gradesHandlers } from "@/mocks/handlers/grades";
import { metaHandlers } from "@/mocks/handlers/meta";
import { operationLogsHandlers } from "@/mocks/handlers/operationLogs";
import { reportsHandlers } from "@/mocks/handlers/reports";
import { reviewsHandlers } from "@/mocks/handlers/reviews";
import { rubricsHandlers } from "@/mocks/handlers/rubrics";
import { taskDraftsHandlers } from "@/mocks/handlers/taskDrafts";
import { teachingHandlers } from "@/mocks/handlers/teaching";
import { usersHandlers } from "@/mocks/handlers/users";

/**
 * 模块名与 docs/api-contract-draft.md 第 1 节一致。
 * 新增 mock 时在这里挂一个模块，别在页面里判真假——页面不该知道数据来自哪里。
 */
export const MODULE_HANDLERS: Record<string, RequestHandler[]> = {
  auth: authHandlers,
  meta: metaHandlers,
  teaching: teachingHandlers,
  experiments: [...experimentsHandlers, ...taskDraftsHandlers],
  reviews: reviewsHandlers,
  grades: gradesHandlers,
  reports: reportsHandlers,
  files: filesHandlers,
  "ai-reviews": [...aiReviewsHandlers, ...rubricsHandlers],
  users: usersHandlers,
  audit: operationLogsHandlers,
};

export function handlersFor(modules: string[]): { handlers: RequestHandler[]; unknown: string[] } {
  const handlers: RequestHandler[] = [];
  const unknown: string[] = [];
  for (const module of modules) {
    const found = MODULE_HANDLERS[module];
    if (found) handlers.push(...found);
    else unknown.push(module);
  }
  return { handlers, unknown };
}
