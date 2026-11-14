import { useEffect, useMemo, useState, type ReactNode } from "react";

import {
  Alert,
  Badge,
  Button,
  Checkbox,
  Divider,
  Flex,
  Form,
  Input,
  Layout,
  Radio,
  Segmented,
  Select,
  Space,
  Switch,
  Table,
  Tag,
  Typography,
} from "antd";
import type { TableColumnsType } from "antd";
import {
  CheckCircleFilled,
  ExperimentOutlined,
  SafetyCertificateOutlined,
  SearchOutlined,
  TeamOutlined,
  UserOutlined,
} from "@ant-design/icons";

import { roleMeta, statusMeta, tokens, type RoleKey, type StatusKey } from "../../tokens";

const { Header, Content, Footer } = Layout;
const { Title, Text, Paragraph } = Typography;

const roleIcon: Record<RoleKey, ReactNode> = {
  student: <UserOutlined />,
  teacher: <TeamOutlined />,
  admin: <SafetyCertificateOutlined />,
};

const roleOptions = (Object.keys(roleMeta) as RoleKey[]).map((key) => ({
  value: key,
  label: roleMeta[key].label,
}));

const sectionLinks = [
  { id: "color", label: "色彩" },
  { id: "type", label: "字体与间距" },
  { id: "controls", label: "控件状态" },
  { id: "feedback", label: "反馈" },
  { id: "data", label: "数据展示" },
  { id: "a11y", label: "可访问性" },
];

const brand = tokens.color.brand;
const semantic = tokens.color;
const neutral = tokens.color.neutral;

type SwatchTone = "light" | "dark";

function Swatch({
  name,
  value,
  tone = "light",
  note,
  variant = "fill",
}: {
  name: string;
  value: string;
  tone?: SwatchTone;
  note?: string;
  variant?: "fill" | "text";
}) {
  return (
    <div
      className={`ds-swatch ds-swatch--${variant} ds-swatch--${tone}`}
      style={variant === "text" ? { color: value } : { background: value }}
    >
      <span className="ds-swatch__name">{name}</span>
      <code className="ds-swatch__value">{value}</code>
      {note ? <span className="ds-swatch__note">{note}</span> : null}
    </div>
  );
}

function StatusTag({ status }: { status: StatusKey }) {
  const meta = statusMeta[status];
  return (
    <Tag
      style={{
        color: meta.fg,
        background: meta.bg,
        borderColor: meta.border,
        marginInlineEnd: 0,
      }}
    >
      {meta.label}
    </Tag>
  );
}

function Section({
  id,
  index,
  title,
  description,
  children,
}: {
  id: string;
  index: string;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <section className="ds-section" id={id} aria-labelledby={`${id}-title`}>
      <header className="ds-section__head">
        <span className="ds-section__index" aria-hidden="true">
          {index}
        </span>
        <div>
          <Title level={2} id={`${id}-title`} className="ds-section__title">
            {title}
          </Title>
          <Paragraph type="secondary" className="ds-section__desc">
            {description}
          </Paragraph>
        </div>
      </header>
      {children}
    </section>
  );
}

type ReportRow = {
  key: string;
  student: string;
  experiment: string;
  status: StatusKey;
  submittedAt: string;
  score: number | null;
};

const reportRows: ReportRow[] = [
  {
    key: "1",
    student: "示例学生 A",
    experiment: "共射放大电路",
    status: "success",
    submittedAt: "11-13 21:40",
    score: 86.5,
  },
  {
    key: "2",
    student: "示例学生 B",
    experiment: "共射放大电路",
    status: "processing",
    submittedAt: "11-13 22:05",
    score: null,
  },
  {
    key: "3",
    student: "示例学生 C",
    experiment: "共射放大电路",
    status: "warning",
    submittedAt: "11-14 08:12",
    score: null,
  },
  {
    key: "4",
    student: "示例学生 D",
    experiment: "共射放大电路",
    status: "neutral",
    submittedAt: "—",
    score: null,
  },
];

const reportColumns: TableColumnsType<ReportRow> = [
  { title: "学生", dataIndex: "student", key: "student", width: 140 },
  { title: "实验", dataIndex: "experiment", key: "experiment", width: 180 },
  {
    title: "状态",
    dataIndex: "status",
    key: "status",
    width: 110,
    render: (status: StatusKey) => <StatusTag status={status} />,
  },
  { title: "提交时间", dataIndex: "submittedAt", key: "submittedAt", width: 140 },
  {
    title: "建议分",
    dataIndex: "score",
    key: "score",
    width: 100,
    align: "right",
    render: (score: number | null) =>
      score === null ? <Text type="secondary">—</Text> : <span className="eelab-num">{score.toFixed(1)}</span>,
  },
  {
    title: "操作",
    key: "action",
    width: 100,
    render: () => (
      <Button type="link" size="small">
        查看
      </Button>
    ),
  },
];

export default function App() {
  const [roleKey, setRoleKey] = useState<RoleKey>("teacher");
  const role = roleMeta[roleKey];

  useEffect(() => {
    const id = window.location.hash.slice(1);
    if (id) {
      document.getElementById(id)?.scrollIntoView({ block: "start" });
    }
  }, []);

  const spaceTokens = useMemo(
    () => (["1", "2", "3", "4", "6", "8", "12"] as const).map((key) => ({ key, value: tokens.space[key] })),
    [],
  );

  return (
    <Layout className="ds-layout">
      <a className="eelab-skip-link" href="#main">
        跳到主要内容
      </a>
      <Header className="ds-header">
        <div className="eelab-container ds-header__inner">
          <a className="ds-brand" href="#top" aria-label="EELab 设计系统首页">
            <span className="ds-brand__mark" aria-hidden="true">
              <svg viewBox="0 0 32 32" width="30" height="30">
                <rect width="32" height="32" rx="8" fill="currentColor" opacity="0.12" />
                <path
                  d="M5 16c3-8 5-8 8 0s5 8 8 0 5-8 8 0"
                  stroke="currentColor"
                  strokeWidth="2.4"
                  fill="none"
                  strokeLinecap="round"
                />
              </svg>
            </span>
            <span className="ds-brand__text">
              <strong>EELab</strong>
              <small>设计系统 · Ant Design 6</small>
            </span>
          </a>
          <Badge status="success" text="主题已接入" />
        </div>
      </Header>

      <Content>
        <main className="eelab-container ds-main" id="main">
          <div id="top" />
          <section className="ds-hero" aria-labelledby="hero-title">
            <div className="ds-hero__copy">
              <Text className="ds-kicker">Issue #33 · 设计系统与 AntD 主题规范</Text>
              <Title level={1} id="hero-title" className="ds-hero__title">
                一套基线，三端共用
              </Title>
              <Paragraph className="ds-hero__lead">
                用同一套色彩、字体、间距、圆角与状态规范服务学生、教师和管理员。角色只改变身份标识与导航内容，
                不另建主题，也不复制控件。
              </Paragraph>
              <Space wrap size={8} className="ds-hero__meta">
                <Tag>Ant Design 6.7.0</Tag>
                <Tag>React 19</Tag>
                <Tag>WCAG 2.2 AA 基线</Tag>
              </Space>
            </div>
            <aside
              className="ds-role-panel"
              style={{ background: role.bg, borderColor: role.border }}
              aria-live="polite"
            >
              <div className="ds-role-panel__head">
                <span className="ds-role-panel__icon" style={{ color: role.fg }} aria-hidden="true">
                  {roleIcon[roleKey]}
                </span>
                <div>
                  <Text strong style={{ color: role.fg }}>
                    {role.label}视角
                  </Text>
                  <div className="ds-role-panel__desc" style={{ color: role.fg }}>
                    {role.description}
                  </div>
                </div>
              </div>
              <Segmented
                block
                value={roleKey}
                options={roleOptions}
                onChange={(value) => setRoleKey(value as RoleKey)}
                aria-label="切换角色视角"
              />
              <p className="ds-role-panel__note">角色差异只通过身份色和导航内容表达，基础控件与状态保持一致。</p>
            </aside>
          </section>

          <nav className="ds-jump" aria-label="章节导航">
            {sectionLinks.map((item) => (
              <a key={item.id} href={`#${item.id}`}>
                {item.label}
              </a>
            ))}
          </nav>

          <Section
            id="color"
            index="01"
            title="色彩与语义"
            description="主色与门户保持一致；语义色同时提供实色和浅底组合，浅底文字均在 4.5:1 以上。"
          >
            <h3 className="ds-subtitle">品牌色</h3>
            <div className="ds-swatches">
              <Swatch name="主色" value={brand.primary} tone="dark" note="主操作 · 白字 6.02:1" />
              <Swatch name="悬停" value={brand.primaryHover} tone="dark" note="Hover" />
              <Swatch name="按下" value={brand.primaryActive} tone="dark" note="Active" />
              <Swatch name="浅底" value={brand.primarySoft} note="选中 / 浅色强调" />
            </div>

            <h3 className="ds-subtitle">语义色</h3>
            <div className="ds-swatches ds-swatches--compact">
              <Swatch name="成功" value={semantic.success.base} tone="dark" />
              <Swatch name="成功浅底" value={semantic.success.soft} note="5.57:1" />
              <Swatch name="需关注" value={semantic.warning.base} tone="dark" />
              <Swatch name="需关注浅底" value={semantic.warning.soft} note="6.84:1" />
              <Swatch name="错误" value={semantic.error.base} tone="dark" />
              <Swatch name="错误浅底" value={semantic.error.soft} note="6.05:1" />
              <Swatch name="信息" value={semantic.info.base} tone="dark" />
              <Swatch name="信息浅底" value={semantic.info.soft} note="7.24:1" />
            </div>

            <h3 className="ds-subtitle">文字与界面底色</h3>
            <div className="ds-swatches ds-swatches--compact">
              <Swatch name="页面背景" value={neutral.bgLayout} />
              <Swatch name="容器背景" value={neutral.bgContainer} />
              <Swatch name="弱底色" value={neutral.bgSubtle} />
              <Swatch name="控件边框" value={neutral.borderControl} tone="dark" note="≥3:1" />
              <Swatch name="分隔线" value={neutral.borderSubtle} />
              <Swatch name="正文" value={neutral.textPrimary} variant="text" />
              <Swatch name="次要文字" value={neutral.textSecondary} variant="text" />
              <Swatch name="三级文字" value={neutral.textTertiary} variant="text" />
            </div>

            <h3 className="ds-subtitle">角色与状态</h3>
            <div className="ds-role-grid">
              {(Object.keys(roleMeta) as RoleKey[]).map((key) => {
                const meta = roleMeta[key];
                return (
                  <div
                    className="ds-role-card"
                    key={key}
                    style={{ background: meta.bg, borderColor: meta.border }}
                  >
                    <Tag style={{ color: meta.fg, background: "#fff", borderColor: meta.border }}>
                      {meta.label}
                    </Tag>
                    <span style={{ color: meta.fg }}>{meta.description}</span>
                  </div>
                );
              })}
            </div>
            <Flex wrap gap={8} className="ds-status-row">
              {(Object.keys(statusMeta) as StatusKey[]).map((key) => (
                <StatusTag key={key} status={key} />
              ))}
            </Flex>
          </Section>

          <Section
            id="type"
            index="02"
            title="字体、间距与圆角"
            description="界面正文 14px，报告阅读正文 16px；间距以 4px 为基础单位，圆角随控件层级递增。"
          >
            <div className="ds-type-list">
              <div className="ds-type-row">
                <span className="ds-type-row__label">H1 · 38 / 1.25 / 600</span>
                <span style={{ fontSize: tokens.typography.fontSize.h1, lineHeight: 1.25, fontWeight: 600 }}>
                  实验报告智能辅助评阅
                </span>
              </div>
              <div className="ds-type-row">
                <span className="ds-type-row__label">H2 · 30 / 1.25 / 600</span>
                <span style={{ fontSize: tokens.typography.fontSize.h2, lineHeight: 1.25, fontWeight: 600 }}>
                  共射放大电路 · 实验报告
                </span>
              </div>
              <div className="ds-type-row">
                <span className="ds-type-row__label">H3 · 24 / 1.25 / 600</span>
                <span style={{ fontSize: tokens.typography.fontSize.h3, lineHeight: 1.25, fontWeight: 600 }}>
                  三、数据记录与波形分析
                </span>
              </div>
              <div className="ds-type-row">
                <span className="ds-type-row__label">正文 · 14 / 1.5715</span>
                <span style={{ fontSize: tokens.typography.fontSize.base }}>
                  测量值与理论值存在偏差时，应结合电路参数和仪器误差说明原因。
                </span>
              </div>
              <div className="ds-type-row">
                <span className="ds-type-row__label">报告正文 · 16 / 1.75</span>
                <span style={{ fontSize: tokens.typography.fontSize.md, lineHeight: 1.75 }}>
                  输入电压保持不变，逐步调节静态工作点，记录输出电压并绘制波形。
                </span>
              </div>
              <div className="ds-type-row">
                <span className="ds-type-row__label">等宽 · 14</span>
                <span className="ds-code-inline">VCE = 6.02 V · f = 1 kHz</span>
              </div>
            </div>

            <Divider />
            <div className="ds-foundation-grid">
              <div>
                <h3 className="ds-subtitle">间距</h3>
                <div className="ds-space-list">
                  {spaceTokens.map(({ key, value }) => (
                    <div className="ds-space-row" key={key}>
                      <code>
                        {key} · {value}px
                      </code>
                      <span className="ds-space-bar" style={{ width: value }} />
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <h3 className="ds-subtitle">圆角</h3>
                <div className="ds-radius-grid">
                  {(["xs", "sm", "md", "lg", "xl", "pill"] as const).map((key) => (
                    <div
                      className="ds-radius-tile"
                      key={key}
                      style={{ borderRadius: tokens.radius[key] }}
                    >
                      <span>{key}</span>
                      <code>{key === "pill" ? "999px" : `${tokens.radius[key]}px`}</code>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <h3 className="ds-subtitle">阴影</h3>
            <div className="ds-shadow-grid">
              {(["xs", "sm", "md", "lg"] as const).map((key) => (
                <div className="ds-shadow-tile" key={key} style={{ boxShadow: tokens.shadow[key] }}>
                  <span>{key}</span>
                </div>
              ))}
            </div>
          </Section>

          <Section
            id="controls"
            index="03"
            title="基础控件与状态"
            description="默认、悬停、聚焦、禁用与错误状态由主题统一派生；键盘焦点始终保留 2px 可见轮廓。"
          >
            <div className="ds-demo-grid">
              <div className="ds-demo ds-demo--wide">
                <h3 className="ds-subtitle">按钮</h3>
                <Space wrap size={[8, 8]}>
                  <Button type="primary">提交报告</Button>
                  <Button>保存草稿</Button>
                  <Button type="dashed">添加章节</Button>
                  <Button type="text">取消</Button>
                  <Button type="link">查看详情</Button>
                  <Button danger>退回修改</Button>
                  <Button type="primary" loading>
                    批阅中
                  </Button>
                  <Button type="primary" disabled>
                    不可用
                  </Button>
                  <Button disabled>不可用</Button>
                </Space>
                <Divider />
                <Space wrap size={[8, 8]}>
                  <Button size="large" type="primary">
                    大号 44px
                  </Button>
                  <Button type="primary">默认 36px</Button>
                  <Button size="small">小号 28px</Button>
                </Space>
                <p className="ds-hint">悬停与按下会使用主色悬停/按下色；禁用态不响应指针和键盘。</p>
              </div>

              <div className="ds-demo">
                <h3 className="ds-subtitle">输入与选择</h3>
                <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                  <Input prefix={<ExperimentOutlined />} placeholder="输入实验名称" aria-label="实验名称" />
                  <Input prefix={<SearchOutlined />} placeholder="搜索学生或学号" allowClear aria-label="搜索" />
                  <Input status="error" defaultValue="共射放大电路" aria-label="错误状态示例" />
                  <Input disabled value="提交后锁定，不可修改" aria-label="禁用状态示例" />
                  <Input id="focus-demo" placeholder="Tab 聚焦此处查看焦点环" aria-label="焦点示例" />
                  <Select
                    defaultValue="all"
                    style={{ width: "100%" }}
                    aria-label="报告状态筛选"
                    options={[
                      { value: "all", label: "全部状态" },
                      { value: "submitted", label: "已提交" },
                      { value: "reviewing", label: "批阅中" },
                      { value: "published", label: "已发布" },
                    ]}
                  />
                </Space>
              </div>

              <div className="ds-demo">
                <h3 className="ds-subtitle">选择控件</h3>
                <Space orientation="vertical" size={14} style={{ width: "100%" }}>
                  <Checkbox defaultChecked>提交后通知教师</Checkbox>
                  <Checkbox>允许迟交，并记录原因</Checkbox>
                  <Radio.Group defaultValue="self">
                    <Space orientation="vertical">
                      <Radio value="self">仅本人可见</Radio>
                      <Radio value="course">课程成员可见</Radio>
                    </Space>
                  </Radio.Group>
                  <Flex align="center" gap={12}>
                    <Switch defaultChecked aria-label="自动保存" />
                    <Text type="secondary">开启自动保存</Text>
                  </Flex>
                </Space>
              </div>

              <div className="ds-demo">
                <h3 className="ds-subtitle">表单与错误态</h3>
                <Form layout="vertical" requiredMark="optional" className="ds-form">
                  <Form.Item label="实验名称" required validateStatus="error">
                    <Input status="error" aria-describedby="experiment-name-help" />
                    <div className="ds-field-help" id="experiment-name-help">
                      请填写实验名称，最多 60 个字符。
                    </div>
                  </Form.Item>
                  <Form.Item label="提交说明" extra="教师可在批阅时查看该说明。">
                    <Input.TextArea rows={2} placeholder="可选" />
                  </Form.Item>
                  <Form.Item>
                    <Checkbox defaultChecked>已确认图表编号连续</Checkbox>
                  </Form.Item>
                </Form>
              </div>
            </div>
          </Section>

          <Section
            id="feedback"
            index="04"
            title="状态与反馈"
            description="颜色的变化必须同时有文字或图形说明；错误、警告和成功信息不使用颜色作为唯一线索。"
          >
            <Space orientation="vertical" size={12} style={{ width: "100%" }}>
              <Alert
                type="info"
                showIcon
                title="草稿已自动保存"
                description="最近一次保存时间为 10:24，可继续编辑或提交。"
              />
              <Alert
                type="success"
                showIcon
                title="成绩已发布"
                description="3 份报告已完成教师确认，学生可在成绩反馈页查看。"
              />
              <Alert
                type="warning"
                showIcon
                title="提交前仍有 2 项待补充"
                description="数据表格与波形分析章节为空，建议补充后再提交。"
              />
              <Alert
                type="error"
                showIcon
                title="上传失败"
                description="文件超过 50 MB，请压缩后重试；原文件不会被修改。"
              />
            </Space>
            <div className="ds-inline-note">
              <CheckCircleFilled style={{ color: semantic.success.base }} aria-hidden="true" />
              <span>成功状态同时使用图标和文字，不只依赖绿色。</span>
            </div>
          </Section>

          <Section
            id="data"
            index="05"
            title="数据展示"
            description="表格保持等宽数字与稳定列宽；窄屏时在容器内横向滚动，页面本身不产生横向滚动。"
          >
            <div
              className="eelab-table-scroll"
              role="region"
              aria-label="示例报告列表，可横向滚动"
              tabIndex={0}
            >
              <Table<ReportRow>
                columns={reportColumns}
                dataSource={reportRows}
                pagination={false}
                size="middle"
                scroll={{ x: 760 }}
                bordered={false}
              />
            </div>
            <p className="ds-hint">表内为示例数据，不代表真实学生信息。</p>
          </Section>

          <Section
            id="a11y"
            index="06"
            title="可访问性与窄屏基线"
            description="以下要求是 #33 的交付基线，后续页面实现不得回退。"
          >
            <div className="ds-check-grid">
              <div className="ds-check">
                <strong>对比度</strong>
                <span>正文 ≥4.5:1，大字、焦点环和控件边界 ≥3:1；禁用文字除外。</span>
              </div>
              <div className="ds-check">
                <strong>键盘焦点</strong>
                <span>2px 实心焦点环 + 2px 偏移，任何页面不得移除焦点轮廓。</span>
              </div>
              <div className="ds-check">
                <strong>触摸目标</strong>
                <span>粗指针设备上基础控件至少 44×44px，控件间距不小于 8px。</span>
              </div>
              <div className="ds-check">
                <strong>错误提示</strong>
                <span>颜色 + 文字 + 图标；表单帮助文本通过 aria-describedby 关联。</span>
              </div>
              <div className="ds-check">
                <strong>窄屏</strong>
                <span>320px 宽度无整页横向滚动；表格在自身容器内滚动，侧栏改为抽屉。</span>
              </div>
              <div className="ds-check">
                <strong>动效</strong>
                <span>尊重 prefers-reduced-motion；动效只用于状态过渡，不承载信息。</span>
              </div>
            </div>

            <Divider />
            <div className="ds-focus-row">
              <div>
                <h3 className="ds-subtitle">焦点测试</h3>
                <p className="ds-hint">用 Tab 键依次聚焦按钮和输入框，检查 2px 焦点环是否清晰可见。</p>
              </div>
              <Space wrap>
                <Button id="focus-target" type="primary">
                  聚焦我
                </Button>
                <Button>下一个焦点</Button>
              </Space>
            </div>
            <div className="ds-a11y-preview">
              <Button type="primary" size="large">
                大号操作 44px
              </Button>
              <Input placeholder="焦点环与错误提示均可检查" aria-label="可访问性示例输入" />
            </div>

            <Divider />
            <h3 className="ds-subtitle">B 线接入方式（#19 建立 frontend 后）</h3>
            <pre className="ds-code">{`import { ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";
import { eelabTheme } from "@/design/antd-theme";
import "@/design/tokens.css";
import "@/design/global.css";

<ConfigProvider locale={zhCN} theme={eelabTheme}>
  <App />
</ConfigProvider>`}</pre>
            <p className="ds-hint">
              将 design/ 下 tokens.json、tokens.ts、antd-theme.ts、tokens.css、global.css 复制到
              frontend/src/design/ 即可；预览壳不进入正式前端。
            </p>
          </Section>
        </main>
      </Content>

      <Footer className="ds-footer">
        <div className="eelab-container ds-footer__inner">
          <span>EELab 设计系统 v1.0 · issue #33</span>
          <span>本页仅用于主题验收；登录页（#44）与批阅工作台（#36）不在本 Issue 范围。</span>
        </div>
      </Footer>
    </Layout>
  );
}
