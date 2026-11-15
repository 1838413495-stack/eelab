import { useEffect } from "react";
import { Outlet, useLocation, useNavigate } from "react-router-dom";
import { setUnauthenticatedHandler } from "@/api/client";
import { loginPathFor } from "@/router/navigation";
import { rememberUnauthenticatedReason } from "@/router/sessionNotice";

/**
 * 会话失效的唯一出口：请求层负责清令牌，这里负责把人送到登录页并带上来源。
 * 不在请求层直接跳 window.location——那会让 SPA 状态整页丢失，也没法带 next。
 */
export default function AuthBoundary() {
  const navigate = useNavigate();
  const { pathname, search } = useLocation();

  useEffect(() => {
    setUnauthenticatedHandler((error) => {
      if (pathname === "/login") return;
      rememberUnauthenticatedReason(error.code);
      navigate(loginPathFor(pathname, search, error.code), { replace: true });
    });
    return () => setUnauthenticatedHandler(null);
  }, [navigate, pathname, search]);

  return <Outlet />;
}
