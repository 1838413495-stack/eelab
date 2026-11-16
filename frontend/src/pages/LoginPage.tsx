import { Alert, Button, Form, Input, Typography } from "antd";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { ApiError, apiErrorHint } from "@/api/envelope";
import { login } from "@/api/modules/auth";
import { ROLE_HOME } from "@/router/navigation";
import { useSession } from "@/stores/session";

/**
 * 登录页（#20/#44）：左右分栏布局。
 * 左侧品牌区（渐变背景 + 系统名称），右侧登录表单。
 * 参考高校统一身份认证门户的视觉风格。
 */
export default function LoginPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const setSession = useSession((state) => state.setSession);
  const next = params.get("next");
  const reason = params.get("reason");

  const signIn = useMutation({
    mutationFn: login,
    onSuccess: (data) => {
      setSession(data.token, data.user);
      const home = ROLE_HOME[data.user.role];
      const target = next === home || (next && next.startsWith(`${home}/`)) ? next : home;
      navigate(target, { replace: true });
    },
  });

  const error = signIn.error;

  return (
    <div style={{ display: "flex", height: "100vh", width: "100vw" }}>
      {/* 左侧品牌区 */}
      <div
        style={{
          flex: 1,
          minWidth: 400,
          background: "linear-gradient(135deg, #667eea 0%, #764ba2 100%)",
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          alignItems: "center",
          color: "#fff",
          padding: 48,
          position: "relative",
          overflow: "hidden",
        }}
      >
        {/* 装饰性背景元素 */}
        <div
          style={{
            position: "absolute",
            top: -100,
            left: -100,
            width: 300,
            height: 300,
            borderRadius: "50%",
            background: "rgba(255,255,255,0.1)",
          }}
        />
        <div
          style={{
            position: "absolute",
            bottom: -150,
            right: -150,
            width: 400,
            height: 400,
            borderRadius: "50%",
            background: "rgba(255,255,255,0.08)",
          }}
        />

        <div style={{ position: "relative", zIndex: 1, textAlign: "center", maxWidth: 400 }}>
          <div style={{ fontSize: 72, marginBottom: 24 }}>🔬</div>
          <h1 style={{ fontSize: 42, fontWeight: 600, marginBottom: 16, margin: 0, lineHeight: 1.2 }}>
            eelab
          </h1>
          <p style={{ fontSize: 20, opacity: 0.95, margin: "0 0 32px 0", lineHeight: 1.4 }}>
            电子信息实验智能辅助评阅系统
          </p>
          <div
            style={{
              padding: "20px 28px",
              background: "rgba(255,255,255,0.15)",
              borderRadius: 12,
              backdropFilter: "blur(10px)",
            }}
          >
            <p style={{ fontSize: 15, margin: 0, opacity: 0.9, lineHeight: 1.6 }}>
              AI 辅助报告解析 · 智能评分建议 · 教学数据分析
            </p>
          </div>
        </div>
      </div>

      {/* 右侧登录表单区 */}
      <div
        style={{
          width: 480,
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          padding: "0 64px",
          background: "#fff",
        }}
      >
        <div style={{ maxWidth: 360, margin: "0 auto", width: "100%" }}>
          <div style={{ marginBottom: 32 }}>
            <h2 style={{ fontSize: 28, fontWeight: 600, marginBottom: 8, color: "#1a1a1a" }}>
              统一身份认证登录
            </h2>
            <p style={{ fontSize: 14, color: "#666", margin: 0 }}>
              请使用学号/工号或邮箱登录
            </p>
          </div>

          {(reason === "AUTH_SESSION_EXPIRED" || reason === "AUTH_UNAUTHORIZED") && (
            <Alert
              type="info"
              showIcon
              title="会话已失效，请重新登录"
              style={{ marginBottom: 24 }}
            />
          )}

          <Form
            layout="vertical"
            size="large"
            onFinish={(values) =>
              signIn.mutate({ login: values.login, password: values.password })
            }
          >
            <Form.Item
              name="login"
              label="用户名"
              rules={[{ required: true, message: "请输入学号/工号/手机号" }]}
            >
              <Input
                placeholder="请输入学号/工号/手机号"
                autoComplete="username"
                style={{ height: 44 }}
              />
            </Form.Item>

            <Form.Item
              name="password"
              label="密码"
              rules={[{ required: true, message: "请输入密码" }]}
            >
              <Input.Password
                placeholder="请输入密码"
                autoComplete="current-password"
                style={{ height: 44 }}
              />
            </Form.Item>

            <Form.Item style={{ marginBottom: 24 }}>
              <Button
                type="primary"
                htmlType="submit"
                block
                loading={signIn.isPending}
                style={{
                  height: 44,
                  fontSize: 16,
                  background: "#1a73e8",
                  borderColor: "#1a73e8",
                }}
              >
                登 录
              </Button>
            </Form.Item>
          </Form>

          {error && (
            <Alert
              type="error"
              showIcon
              title={apiErrorHint(error)}
              description={
                error instanceof ApiError ? (
                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                    code={error.code} · http={error.httpStatus}
                  </Typography.Text>
                ) : null
              }
              style={{ marginTop: 16 }}
            />
          )}

          <div style={{ marginTop: 32, textAlign: "center" }}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              演示账号：2024001（学生）/ lin（教师）/ admin（管理员）
              <br />
              口令任意
            </Typography.Text>
          </div>
        </div>
      </div>
    </div>
  );
}
