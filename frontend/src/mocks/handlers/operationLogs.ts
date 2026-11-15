import { http } from "msw";
import { API_BASE_URL } from "@/api/config";
import { fail, ok } from "@/mocks/envelope";
import { allMockOperationLogs } from "@/mocks/audit";
import { identityFromToken } from "@/mocks/handlers/auth";
import { findMockUser } from "@/mocks/handlers/users";

/** 审计只读面：与后端一致，仅管理员可读，时间倒序由 mock 存储维持。 */
export const operationLogsHandlers = [
  http.get(`${API_BASE_URL}/operation-logs`, ({ request }) => {
    const identity = identityFromToken(request.headers.get("Authorization"));
    if (!identity) return fail(401, "AUTH_UNAUTHORIZED", "缺少或无效的访问令牌");
    if (identity.role !== "ADMIN") return fail(403, "AUTH_FORBIDDEN", "没有该操作的权限");

    const url = new URL(request.url);
    const actorUserId = url.searchParams.get("actor_user_id");
    const action = url.searchParams.get("action");
    const targetType = url.searchParams.get("target_type");
    const targetId = url.searchParams.get("target_id");
    const rows = allMockOperationLogs()
      .filter((row) => !actorUserId || String(row.actor_user_id) === actorUserId)
      .filter((row) => !action || row.action === action)
      .filter((row) => !targetType || row.target_type === targetType)
      .filter((row) => !targetId || String(row.target_id) === targetId)
      .map((row) => ({
        ...row,
        actor_name:
          (row.actor_user_id != null ? findMockUser(row.actor_user_id)?.name : null) ??
          row.actor_name,
      }));

    const page = Math.max(Number(url.searchParams.get("page") ?? 1) || 1, 1);
    const pageSize = Math.min(
      Math.max(Number(url.searchParams.get("page_size") ?? 20) || 20, 1),
      100,
    );
    return ok({
      items: rows.slice((page - 1) * pageSize, page * pageSize),
      total: rows.length,
      page,
      page_size: pageSize,
    });
  }),
];
