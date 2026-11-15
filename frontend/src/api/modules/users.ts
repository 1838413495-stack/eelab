import { request } from "@/api/client";
import type { Query } from "@/api/client";
import { collectAllPages } from "@/api/paginate";
import type { Collected } from "@/api/paginate";
import type { components } from "@/api/types/openapi";

export type UserOut = components["schemas"]["UserOut"];
export type UserPage = components["schemas"]["PageData_UserOut_"];
export type CreateUserRequest = components["schemas"]["CreateUserRequest"];
export type UpdateUserRequest = components["schemas"]["UpdateUserRequest"];
export type ChangeRoleRequest = components["schemas"]["ChangeRoleRequest"];
export type RoleChangeOut = components["schemas"]["RoleChangeOut"];
export type UserRole = components["schemas"]["UserOut"]["role"];

export function listUsers(
  query: Query = {},
  page = 1,
  pageSize = 20,
  signal?: AbortSignal,
): Promise<UserPage> {
  return request<UserPage>({
    path: "/users",
    query: { ...query, page, page_size: pageSize },
    signal,
  });
}

/** 管理端名单需要跨页：只看第一页会让第 101 个之后的账号在筛选与教师下拉里消失。 */
export function listAllUsers(
  query: Query = {},
  options: { signal?: AbortSignal; pageSize?: number } = {},
): Promise<Collected<UserOut>> {
  return collectAllPages(
    async (page, pageSize, signal) => {
      const result = await listUsers(query, page, pageSize, signal);
      return { items: result.items, total: result.total };
    },
    options,
  );
}

export function fetchUser(userId: number, signal?: AbortSignal): Promise<UserOut> {
  return request<UserOut>({ path: `/users/${userId}`, signal });
}

export function createUser(body: CreateUserRequest, signal?: AbortSignal): Promise<UserOut> {
  return request<UserOut>({ method: "POST", path: "/users", body, signal });
}

export function updateUser(
  userId: number,
  body: UpdateUserRequest,
  signal?: AbortSignal,
): Promise<UserOut> {
  return request<UserOut>({ method: "PATCH", path: `/users/${userId}`, body, signal });
}

/** 角色变更即时生效（后端每次请求重算权限），因此不需要也不存在"刷新会话"这一步。 */
export function changeUserRole(
  userId: number,
  body: ChangeRoleRequest,
  signal?: AbortSignal,
): Promise<RoleChangeOut> {
  return request<RoleChangeOut>({
    method: "PATCH",
    path: `/users/${userId}/role`,
    body,
    signal,
  });
}
