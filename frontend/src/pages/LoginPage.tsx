import { Alert, Button, Card, Form, Input, Typography } from "antd";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { MOCK_MODULES } from "@/api/config";
import { ApiError, apiErrorHint } from "@/api/envelope";
import { login } from "@/api/modules/auth";
import { ROLE_HOME } from "@/router/navigation";
import { useSession } from "@/stores/session";

/**
 * 功能性的最小登录表单：它的存在是为了让 #19 能验证"鉴权 + 三端路由"这条链，
 * 不是 #20 的交付物。角色入口体验、视觉与文案由 #44 → #20 重做。
 */
export default function LoginPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const setSession = useSession((state) => state.setSession);
  const next = params.get("next");
  const reason = params.get("reason");
  const mockAuth = MOCK_MODULES.includes("auth");

  const signIn = useMutation({
    mutationFn: login,
    onSuccess: (data) => {
      setSession(data.token, data.user);
      const home = ROLE_HOME[data.user.role];
      // next 只在确实落在这个人自己那一端时才认，否则回首页——省得登录后又被守卫弹一次。
      const target = next === home || (next && next.startsWith(`${home}/`)) ? next : home;
      navigate(target, { replace: true });
    },
  });

  const error = signIn.error;

  return (
    <Card title="eelab 登录" style={{ maxWidth: 420, margin: "10vh auto" }}>
      {reason === "AUTH_SESSION_EXPIRED" || reason === "AUTH_UNAUTHORIZED" ? (
        <Alert type="info" showIcon message="会话已失效，请重新登录" style={{ marginBottom: 16 }} />
      ) : null}

      <Form
        layout="vertical"
        onFinish={(values) => signIn.mutate({ login: values.login, password: values.password })}
      >
        <Form.Item
          name="login"
          label="学号或邮箱"
          rules={[{ required: true, message: "请输入学号或邮箱" }]}
        >
          <Input autoComplete="username" />
        </Form.Item>
        <Form.Item name="password" label="口令" rules={[{ required: true, message: "请输入口令" }]}>
          <Input.Password autoComplete="current-password" />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={signIn.isPending}>
          登录
        </Button>
      </Form>

      {error ? (
        <Alert
          style={{ marginTop: 16 }}
          type="error"
          showIcon
          message={apiErrorHint(error)}
          description={
            error instanceof ApiError ? (
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                code={error.code} · http={error.httpStatus} · request_id={error.requestId ?? "—"}
              </Typography.Text>
            ) : null
          }
        />
      ) : null}

      {mockAuth ? (
        <Typography.Paragraph type="secondary" style={{ marginTop: 16, fontSize: 12 }}>
          mock 演示账号：2024001（学生）/ lin（教师）/ admin（管理员），口令任意非空值。
        </Typography.Paragraph>
      ) : null}
    </Card>
  );
}
