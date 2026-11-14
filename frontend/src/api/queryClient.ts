import { QueryClient } from "@tanstack/react-query";
import { ApiError, isRetryable } from "@/api/envelope";

/** 身份查询键：/auth/me 与登录响应共用它，会话建立时由 stores/session 预置。 */
export const IDENTITY_QUERY_KEY = ["auth", "me"];

/**
 * 查询键约定：[模块, 资源, 参数对象]，模块名与 docs/api-contract-draft.md 第 1 节一致。
 * 失效一律按模块前缀整片作废（invalidateQueries({ queryKey: ["reports"] })），
 * 不逐个拼精确键——列表参数组合多，精确失效会在加筛选项时静默漏掉。
 */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: false,
      retry: (failureCount, error) => {
        // 4xx 是确定性结果，重试只会把限流窗口拖长；5xx 与断网各重试两次。
        if (error instanceof ApiError && error.code === "AUTH_SESSION_EXPIRED") return false;
        return isRetryable(error) && failureCount < 2;
      },
    },
    mutations: {
      retry: false,
    },
  },
});
