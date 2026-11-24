import { Alert, Button, Form, Input, Typography } from "antd";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { ApiError, apiErrorHint } from "@/api/envelope";
import { login } from "@/api/modules/auth";
import { ROLE_HOME } from "@/router/navigation";
import { useSession } from "@/stores/session";
import "./login.css";

/**
 * 登录页（#20/#44）：左右分栏，视觉语言与首页 hero 同源（见 login.css，全部走 token）。
 * 左侧品牌背景区，右侧登录表单卡片；色值全部来自 token，不写字面色值。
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
    <div className="eelab-login">
      {/* 左侧品牌区（complementary 地标，登录表单之外的辅助内容） */}
      <aside className="eelab-login-brand" aria-label="产品介绍">
        <div className="eelab-login-logo">
          <img src="/brand/logo-mark-96.png" alt="" width={40} height={40} />
          <div>
            <div className="eelab-login-logo-name">EELab</div>
            <div className="eelab-login-logo-sub">电子信息实验智能辅助评阅系统</div>
          </div>
        </div>

        <div className="eelab-login-claim">
          <h1>
            实验报告评阅
            <br />
            每个分数<em>有据可查</em>
          </h1>
          <p>
            从任务下发、学生在线编写提交，到 AI 取证初评、教师复核确认与成绩发布
            —— 一条走完，分数能直接点回报告原文。
          </p>

          <div className="eelab-login-mascot" aria-hidden="true">
            <div className="eelab-login-mascot-stage">
              <img src="/brand/mascot-analytics.png" alt="" width={132} height={132} />
            </div>
            <p className="eelab-login-mascot-note">
              <b>批阅工作台</b>
              AI 把证据一条条摆出来，最终成绩由教师确认发布
            </p>
          </div>
        </div>

        <div className="eelab-login-foot">Copyright © EELab Team. All Rights Reserved.</div>
      </aside>

      {/* 右侧登录区（main 地标：本页唯一主内容） */}
      <main className="eelab-login-panel">
        <div className="eelab-login-card">
          {/* 标题区：只保留真实可用的账号口令登录（手机验证码登录无端点，已按 UX 收口移除）。 */}
          <h2>统一身份认证登录</h2>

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
              />
            </Form.Item>

            <Form.Item style={{ marginBottom: 0 }}>
              <Button type="primary" htmlType="submit" block loading={signIn.isPending} size="large">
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
          <div className="eelab-login-note">
            学生用学号、教师与管理员用邮箱登录；口令为统一身份认证密码。
            <br />
            账号开通与演示凭据请查阅部署说明，不在登录页展示。
          </div>
        </div>
      </main>
    </div>
  );
}
