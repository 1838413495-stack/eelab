import { request } from "@/api/client";
import type { components } from "@/api/types/openapi";

export type LoginData = components["schemas"]["LoginData"];
export type Identity = components["schemas"]["Identity"];
export type LoginRequest = components["schemas"]["LoginRequest"];

export function login(body: LoginRequest): Promise<LoginData> {
  return request<LoginData>({ method: "POST", path: "/auth/login", body });
}

/** 后端成功返回 204 无响应体，调用方负责清本地会话。 */
export function logout(): Promise<void> {
  return request<void>({ method: "POST", path: "/auth/logout" });
}

export function fetchIdentity(): Promise<Identity> {
  return request<Identity>({ path: "/auth/me" });
}
