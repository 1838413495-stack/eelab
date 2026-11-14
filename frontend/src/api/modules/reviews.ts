import { request } from "@/api/client";
import type { PageData, ReviewQueueItem } from "@/api/types/draft";

export type ReviewMode = "FULL" | "FOCUS";

/** 复核队列：mode 为逐份完整复核与重点疑点复核（api-contract-draft 第 9 节，定稿归 #16）。 */
export function listReviewQueue(
  experimentId?: number,
  mode: ReviewMode = "FULL",
): Promise<PageData<ReviewQueueItem>> {
  return request<PageData<ReviewQueueItem>>({
    path: "/reviews/queue",
    query: { experiment_id: experimentId, mode },
  });
}
