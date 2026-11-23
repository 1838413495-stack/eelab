import { Alert, Button, Form, Input, Typography } from "antd";
import { RobotOutlined } from "@ant-design/icons";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { ApiError, apiErrorHint } from "@/api/envelope";
import { login } from "@/api/modules/auth";
import { ROLE_HOME } from "@/router/navigation";
import { useSession } from "@/stores/session";

/**
 * 登录页（#20/#44）：左右分栏布局。
 * 左侧品牌背景区，右侧登录表单卡片。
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
    <div
      style={{
        display: "flex",
        height: "100vh",
        width: "100vw",
        fontFamily: "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif",
      }}
    >
      {/* 左侧品牌区（complementary 地标，登录表单之外的辅助内容） */}
      <aside
        aria-label="产品介绍"
        style={{
          flex: "0 0 65%",
          background: "linear-gradient(135deg, #667eea 0%, #764ba2 100%)",
          position: "relative",
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "48px 56px",
        }}
      >
        {/* 装饰圆形 */}
        <div
          style={{
            position: "absolute",
            top: -80,
            right: -80,
            width: 240,
            height: 240,
            borderRadius: "50%",
            background: "rgba(255,255,255,0.1)",
          }}
        />
        <div
          style={{
            position: "absolute",
            bottom: -120,
            left: -120,
            width: 320,
            height: 320,
            borderRadius: "50%",
            background: "rgba(255,255,255,0.08)",
          }}
        />

        {/* 顶部 Logo */}
        <div style={{ position: "relative", zIndex: 1, display: "flex", alignItems: "center", gap: 14 }}>
          <div
            style={{
              width: 44,
              height: 44,
              borderRadius: 10,
              background: "rgba(255,255,255,0.95)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              boxShadow: "0 4px 12px rgba(0,0,0,0.15)",
            }}
          >
            <RobotOutlined style={{ fontSize: 24, color: "#667eea" }} />
          </div>
          <div>
            <div style={{ color: "#fff", fontSize: 22, fontWeight: 700, letterSpacing: 0.5 }}>
              eelab
            </div>
            <div style={{ color: "rgba(255,255,255,0.8)", fontSize: 12, marginTop: 2 }}>
              电子信息实验智能辅助评阅系统
            </div>
          </div>
        </div>

        {/* 中间标语 */}
        <div style={{ position: "relative", zIndex: 1, color: "#fff", maxWidth: 380, marginTop: -260 }}>
          <h1 style={{ fontSize: 32, fontWeight: 600, margin: "0 0 16px 0", lineHeight: 1.3 }}>
            智能辅助评阅
            <br />
            提升教学效率
          </h1>
          <p style={{ fontSize: 15, margin: 0, opacity: 0.9, lineHeight: 1.7 }}>
            AI 驱动的报告解析、智能评分建议与教学数据分析，
            为电子信息类实验课程提供全流程支持。
          </p>
        </div>

        {/* 底部版权 */}
        <div style={{ position: "relative", zIndex: 1, color: "rgba(255,255,255,0.6)", fontSize: 12 }}>
          Copyright © eelab Team. All Rights Reserved.
        </div>
      </aside>

      {/* 右侧登录区（main 地标：本页唯一主内容） */}
      <main
        style={{
          flex: "0 0 35%",
          background: "#f0f2f5",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 40,
        }}
      >
        <div
          style={{
            width: "100%",
            maxWidth: 420,
            background: "#fff",
            borderRadius: 12,
            padding: "48px 44px",
            boxShadow: "0 4px 20px rgba(0,0,0,0.06)",
          }}
        >
          {/* 标题区：只保留真实可用的账号口令登录（手机验证码登录无端点，已按 UX 收口移除）。 */}
          <div style={{ marginBottom: 36 }}>
            <h2
              style={{
                fontSize: 26,
                fontWeight: 600,
                color: "#1a1a1a",
                margin: 0,
              }}
            >
              统一身份认证登录
            </h2>
          </div>

          {/* 会话失效提示 */}
          {(reason === "AUTH_SESSION_EXPIRED" || reason === "AUTH_UNAUTHORIZED") && (
            <Alert
              type="info"
              showIcon
              title="会话已失效，请重新登录"
              style={{ marginBottom: 24 }}
            />
          )}

          {/* 登录表单 */}
          <Form
            layout="vertical"
            onFinish={(values) =>
              signIn.mutate({ login: values.login, password: values.password })
            }
          >
            <Form.Item
              name="login"
              rules={[{ required: true, message: "请输入学号/工号/手机号" }]}
            >
              <Input
                placeholder="请输入学号/工号/手机号"
                autoComplete="username"
                size="large"
                style={{ height: 46 }}
              />
            </Form.Item>

            <Form.Item
              name="password"
              rules={[{ required: true, message: "请输入密码" }]}
            >
              <Input.Password
                placeholder="请输入密码"
                autoComplete="current-password"
                size="large"
                style={{ height: 46 }}
              />
            </Form.Item>

            <Form.Item style={{ marginBottom: 0, marginTop: 4 }}>
              <Button
                type="primary"
                htmlType="submit"
                block
                loading={signIn.isPending}
                size="large"
                style={{
                  height: 46,
                  fontSize: 16,
                  background: "#1a73e8",
                  borderColor: "#1a73e8",
                  borderRadius: 6,
                  fontWeight: 500,
                }}
              >
                登 录
              </Button>
            </Form.Item>
          </Form>

          {/* 错误提示 */}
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
              style={{ marginTop: 20 }}
            />
          )}

          {/* 登录方式说明：不展示任何具体账号口令（凭据只出现在部署文档与 seed 输出） */}
          <div
            style={{
              marginTop: 28,
              padding: "14px 18px",
              background: "#f8f9fa",
              borderRadius: 8,
              border: "1px solid #e9ecef",
            }}
          >
            <Typography.Text type="secondary" style={{ fontSize: 12, lineHeight: 1.8 }}>
              学生用学号、教师与管理员用邮箱登录；口令为统一身份认证密码。
              <br />
              账号开通与演示凭据请查阅部署说明，不在登录页展示。
            </Typography.Text>
          </div>
        </div>
      </main>
    </div>
  );
}
