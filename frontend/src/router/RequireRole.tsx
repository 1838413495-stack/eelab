import { useEffect } from "react";
import { Navigate, Outlet, useLocation } from "react-router-dom";
import RequestState from "@/components/RequestState";
import { useIdentity } from "@/hooks/useIdentity";
import RoleLayout from "@/layouts/RoleLayout";
import { loginPathFor, ROLE_HOME } from "@/router/navigation";
import { currentUnauthenticatedReason } from "@/router/sessionNotice";
import { useSession } from "@/stores/session";
import type { Role } from "@/stores/session";

/**
 * 角色守卫的最小实现：只判"有没有会话"和"角色对不对"，
 * 登录后的落点与入口体验归 #20（设计归 #44）。
 *
 * 身份以 GET /auth/me 为准，不采信 sessionStorage 里的旧副本——
 * 后端没有刷新令牌，角色与可见范围每次请求现算（api-conventions 第 8 节）。
 */
export default function RequireRole({ role }: { role: Role }) {
  const token = useSession((state) => state.token);
  const identity = useSession((state) => state.identity);
  const setIdentity = useSession((state) => state.setIdentity);
  const location = useLocation();
  const query = useIdentity(Boolean(token));

  // 渲染期不能写 store，身份同步放到提交之后。
  useEffect(() => {
    if (query.data) setIdentity(query.data);
  }, [query.data, setIdentity]);

  if (!token) {
    return <Navigate to={loginPathFor(location.pathname, location.search, currentUnauthenticatedReason())} replace />;
  }

  const current = query.data ?? identity;
  if (current && current.role !== role) {
    return <Navigate to={ROLE_HOME[current.role]} replace />;
  }

  return (
    <RequestState query={query}>
      {() => (
        <RoleLayout role={role}>
          <Outlet />
        </RoleLayout>
      )}
    </RequestState>
  );
}
