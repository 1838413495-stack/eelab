import { Navigate } from "react-router-dom";
import { ROLE_HOME } from "@/router/navigation";
import { useSession } from "@/stores/session";

/** 入口分流：只按本地缓存决定去哪一端，真正的角色校验由 RequireRole 拿 /auth/me 现算。 */
export default function RootRedirect() {
  const token = useSession((state) => state.token);
  const identity = useSession((state) => state.identity);
  if (!token || !identity) return <Navigate to="/login" replace />;
  return <Navigate to={ROLE_HOME[identity.role]} replace />;
}
