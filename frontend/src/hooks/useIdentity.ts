import { useQuery } from "@tanstack/react-query";
import { IDENTITY_QUERY_KEY } from "@/api/queryClient";
import { fetchIdentity } from "@/api/modules/auth";

/** 身份是路由守卫与按钮级权限的唯一数据源（api-conventions 第 8 节）。 */
export function useIdentity(enabled = true) {
  return useQuery({
    queryKey: IDENTITY_QUERY_KEY,
    queryFn: fetchIdentity,
    enabled,
    staleTime: 5 * 60_000,
    retry: false,
  });
}
