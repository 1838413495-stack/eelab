import { create } from "zustand";
import { IDENTITY_QUERY_KEY, queryClient } from "@/api/queryClient";
import type { components } from "@/api/types/openapi";
import { clearUnauthenticatedReason } from "@/router/sessionNotice";

export type Identity = components["schemas"]["Identity"];
export type Role = Identity["role"];

const TOKEN_KEY = "eelab.session.token";
const IDENTITY_KEY = "eelab.session.identity";

interface SessionState {
  token: string | null;
  identity: Identity | null;
  setSession: (token: string, identity: Identity) => void;
  setIdentity: (identity: Identity) => void;
  clear: () => void;
}

/**
 * 令牌与会话身份是"未受保护资源"级别的存储：后端令牌为不透明随机串且库里只存摘要
 * （api-conventions 第 8 节），但 sessionStorage 仍是 XSS 的可读面。
 * 选 sessionStorage 而不是 localStorage：关标签即失效，避免公共机房机器上留令牌。
 */
function readPersisted(): { token: string | null; identity: Identity | null } {
  if (typeof sessionStorage === "undefined") return { token: null, identity: null };
  const token = sessionStorage.getItem(TOKEN_KEY);
  const identity = parseIdentity(sessionStorage.getItem(IDENTITY_KEY));
  return { token, identity: identity && token ? identity : null };
}

function parseIdentity(raw: string | null): Identity | null {
  if (!raw) return null;
  try {
    return JSON.parse(raw) as Identity;
  } catch {
    return null;
  }
}

const persisted = readPersisted();

export const useSession = create<SessionState>((set) => ({
  token: persisted.token,
  identity: persisted.identity,
  setSession: (token, identity) => {
    write(TOKEN_KEY, token);
    write(IDENTITY_KEY, JSON.stringify(identity));
    // 会话一变，上一位的缓存数据就不再属于这个人了：整片作废，再把刚拿到的身份预置进去。
    // 漏掉这一步的后果是教师登录后守卫仍按缓存里的学生身份放行，所以规则钉在这里而不是各页面。
    queryClient.clear();
    queryClient.setQueryData(IDENTITY_QUERY_KEY, identity);
    clearUnauthenticatedReason();
    set({ token, identity });
  },
  setIdentity: (identity) => {
    write(IDENTITY_KEY, JSON.stringify(identity));
    set({ identity });
  },
  clear: () => {
    remove(TOKEN_KEY);
    remove(IDENTITY_KEY);
    queryClient.clear();
    set({ token: null, identity: null });
  },
}));

export function getToken(): string | null {
  return useSession.getState().token;
}

/** 范围判定用的显式视图：ADMIN 的空数组表示"不限范围"，不是"没有可见班级"。 */
export function visibleClassIds(identity: Identity | null): number[] | null {
  if (!identity) return null;
  return identity.role === "ADMIN" ? null : identity.class_ids;
}

function write(key: string, value: string) {
  if (typeof sessionStorage !== "undefined") sessionStorage.setItem(key, value);
}

function remove(key: string) {
  if (typeof sessionStorage !== "undefined") sessionStorage.removeItem(key);
}
