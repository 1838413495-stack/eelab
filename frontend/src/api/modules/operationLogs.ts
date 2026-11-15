import { request } from "@/api/client";
import type { Query } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type OperationLogOut = components["schemas"]["OperationLogOut"];
export type OperationLogPage = components["schemas"]["PageData_OperationLogOut_"];

/** 审计只读面：管理员按操作人 / 动作 / 对象筛选，时间倒序（后端决定排序，前端不重排）。 */
export function listOperationLogs(
  query: Query = {},
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<OperationLogPage> {
  return request<OperationLogPage>({
    path: "/operation-logs",
    query: { ...query, page, page_size: pageSize },
    signal,
  });
}
