import type { RequestHandler } from "msw";
import { aiReviewsHandlers } from "@/mocks/handlers/aiReviews";
import { authHandlers } from "@/mocks/handlers/auth";
import { experimentsHandlers } from "@/mocks/handlers/experiments";
import { gradesHandlers } from "@/mocks/handlers/grades";
import { metaHandlers } from "@/mocks/handlers/meta";
import { reviewsHandlers } from "@/mocks/handlers/reviews";
import { teachingHandlers } from "@/mocks/handlers/teaching";

/**
 * 模块名与 docs/api-contract-draft.md 第 1 节一致。
 * 新增 mock 时在这里挂一个模块，别在页面里判真假——页面不该知道数据来自哪里。
 */
export const MODULE_HANDLERS: Record<string, RequestHandler[]> = {
  auth: authHandlers,
  meta: metaHandlers,
  teaching: teachingHandlers,
  experiments: experimentsHandlers,
  reviews: reviewsHandlers,
  grades: gradesHandlers,
  "ai-reviews": aiReviewsHandlers,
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
