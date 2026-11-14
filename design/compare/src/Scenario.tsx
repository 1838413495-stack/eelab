import { Button } from "antd";
import {
  ArrowRightOutlined,
  CheckCircleFilled,
  ClockCircleFilled,
  CloseCircleFilled,
  ExperimentOutlined,
  EyeOutlined,
  FileTextOutlined,
  LockOutlined,
  TeamOutlined,
} from "@ant-design/icons";

export type Variant = "current" | "proposal" | "white" | "middle";

export type Status = "success" | "processing" | "attention" | "error" | "neutral";

export const statusLabel: Record<Status, string> = {
  success: "已完成",
  processing: "进行中",
  attention: "需关注",
  error: "上传失败",
  neutral: "已截止",
};

const statusIcon = {
  success: <CheckCircleFilled />,
  processing: <ClockCircleFilled />,
  attention: <EyeOutlined />,
  error: <CloseCircleFilled />,
  neutral: <LockOutlined />,
};

export const reports: Array<{
  key: string;
  title: string;
  meta: string;
  status: Status;
  action: string;
  disabled?: boolean;
}> = [
  {
    key: "1",
    title: "共射放大电路实验报告",
    meta: "提交于 11-13 21:40 · 教师反馈已发布",
    status: "success",
    action: "查看反馈",
  },
  {
    key: "2",
    title: "差分放大电路实验报告",
    meta: "最后编辑 11-14 09:18 · 自动保存",
    status: "processing",
    action: "继续编辑",
  },
  {
    key: "3",
    title: "负反馈放大电路实验报告",
    meta: "缺少波形证据 · 建议补充后再提交",
    status: "attention",
    action: "查看建议",
  },
  {
    key: "4",
    title: "整流滤波电路实验报告",
    meta: "文件超过 50 MB · 上传失败，原文件未修改",
    status: "error",
    action: "重新上传",
  },
  {
    key: "5",
    title: "实验总结",
    meta: "已截止 · 只读，不能再编辑或提交",
    status: "neutral",
    action: "已截止",
    disabled: true,
  },
];

export function StatusPill({ status, label }: { status: Status; label?: string }) {
  return (
    <span className={`status-pill status-pill--${status}`}>
      <span className="status-pill__dot" aria-hidden="true" />
      {label ?? statusLabel[status]}
    </span>
  );
}

export function RowIcon({ status }: { status: Status }) {
  return (
    <span className={`row-icon row-icon--${status}`} aria-hidden="true">
      {statusIcon[status]}
    </span>
  );
}

export default function Scenario({ variant }: { variant: Variant }) {
  return (
    <div className={`compare compare--${variant}`}>
      <a className="skip-link" href="#workspace">
        跳到主要内容
      </a>

      <header className="appbar">
        <div className="appbar__inner page-width">
          <div className="brand" aria-label="EELab 电子信息实验">
            <span className="brand__mark" aria-hidden="true">
              <svg viewBox="0 0 32 32" width="28" height="28">
                <rect width="32" height="32" rx="10" fill="currentColor" opacity="0.12" />
                <path
                  d="M5 17c3.2-8 5.2-8 8 0s4.9 8 8 0 5.1-8 6 0"
                  fill="none"
                  stroke="currentColor"
                  strokeLinecap="round"
                  strokeWidth="2.4"
                />
                <circle cx="24.5" cy="8" r="2" fill="currentColor" />
              </svg>
            </span>
            <span className="brand__text">
              <strong>EELab</strong>
              <small>电子信息实验 · 智能评阅</small>
            </span>
          </div>

          <nav className="topnav" aria-label="主导航">
            <span className="topnav__item topnav__item--active">工作台</span>
            <span className="topnav__item">我的报告</span>
            <span className="topnav__item">成绩反馈</span>
          </nav>

          <div className="appbar__meta">
            <span className="demo-pill">示例数据</span>
            <span className="today">11 月 14 日 · 周五</span>
            <span className="avatar" aria-label="示例学生头像">
              示
            </span>
          </div>
        </div>
      </header>

      <main className="page-width" id="workspace">
        <section className="hero" aria-labelledby="hero-title">
          <div className="hero__copy">
            <span className="eyebrow">学生工作台 · 模拟电子技术</span>
            <h1 id="hero-title">下午好，示例同学</h1>
            <p className="hero__lead">
              本周有 2 份实验报告待完成，1 份需要补充波形证据。先完成最接近截止时间的一份，
              你的实验数据已经自动保存。
            </p>
            <div className="hero__actions">
              <Button id="primary-action" type="primary">
                继续撰写
              </Button>
              <Button>查看任务要求</Button>
            </div>
            <div className="hero__meta">
              <span>
                <ExperimentOutlined aria-hidden="true" /> 模拟电子技术
              </span>
              <span>
                <FileTextOutlined aria-hidden="true" /> 5 份实验报告
              </span>
              <span className="hero__meta-alert">
                <EyeOutlined aria-hidden="true" /> 1 项需关注
              </span>
            </div>
          </div>

          <aside className="deadline-card" aria-label="最近截止任务">
            <div className="deadline-card__top">
              <span>下一截止</span>
              <span className="soft-pill">4 天后</span>
            </div>
            <strong>共射放大电路实验报告</strong>
            <span className="deadline-card__date">11 月 18 日 23:59</span>
            <div className="progress" aria-label="报告进度 60%">
              <span style={{ width: "60%" }} />
            </div>
            <div className="deadline-card__foot">
              <span>报告进度 60%</span>
              <span>3 组数据已就绪</span>
            </div>
          </aside>
        </section>

        <section className="overview" aria-label="本周学习概览">
          <article className="glass-card task-summary">
            <div className="card-head">
              <span className="card-kicker">当前任务</span>
              <StatusPill status="processing" />
            </div>
            <h2>共射放大电路实验报告</h2>
            <p className="card-copy">
              静态工作点、波形分析与误差讨论尚未完成。建议先补齐波形证据，再提交给教师复核。
            </p>
            <div className="progress progress--large" aria-label="当前任务完成度 60%">
              <span style={{ width: "60%" }} />
            </div>
            <div className="chip-row">
              <span className="chip">3 组数据</span>
              <span className="chip">4 幅图表</span>
              <span className="chip chip--attention">1 项待补</span>
            </div>
          </article>

          <article className="glass-card week-summary">
            <div className="card-head">
              <span className="card-kicker">本周概览</span>
              <span className="soft-pill soft-pill--plain">第 11 周</span>
            </div>
            <div className="stat-row">
              <div className="stat stat--success">
                <strong>3</strong>
                <span>已完成</span>
              </div>
              <div className="stat stat--pending">
                <strong>2</strong>
                <span>待提交</span>
              </div>
              <div className="stat stat--attention">
                <strong>1</strong>
                <span>需关注</span>
              </div>
            </div>
            <p className="card-note">保持当前节奏，预计周六前可完成本周实验。</p>
          </article>
        </section>

        <div className="content-grid">
          <section className="solid-card report-list" aria-labelledby="reports-title">
            <div className="card-head card-head--list">
              <div>
                <h2 id="reports-title">报告状态</h2>
                <p className="card-subtitle">按截止时间排序 · 5 份报告</p>
              </div>
              <Button type="link" size="small">
                查看全部 <ArrowRightOutlined />
              </Button>
            </div>

            <ul className="report-rows">
              {reports.map((report) => (
                <li className={`report-row report-row--${report.status}`} key={report.key}>
                  <RowIcon status={report.status} />
                  <div className="report-row__body">
                    <strong>{report.title}</strong>
                    <span>{report.meta}</span>
                  </div>
                  <StatusPill status={report.status} />
                  <Button
                    type="link"
                    danger={report.status === "error"}
                    size="small"
                    disabled={report.disabled}
                    className="report-row__action"
                  >
                    {report.action}
                  </Button>
                </li>
              ))}
            </ul>
          </section>

          <aside className="solid-card review-card" aria-labelledby="review-title">
            <div className="card-head">
              <div>
                <span className="card-kicker">教师视角</span>
                <h2 id="review-title">待复核</h2>
              </div>
              <span className="count-pill">3 份</span>
            </div>

            <div className="review-student">
              <span className="avatar avatar--review" aria-hidden="true">
                示
              </span>
              <div>
                <strong>示例学生 A</strong>
                <span>共射放大电路 · 11-13 21:40</span>
              </div>
              <StatusPill status="attention" />
            </div>

            <div className="review-metrics">
              <div>
                <span>AI 建议分</span>
                <strong>86.5</strong>
              </div>
              <div>
                <span>证据</span>
                <strong>12 条</strong>
              </div>
            </div>

            <p className="review-note">
              <EyeOutlined aria-hidden="true" />
              波形图与结论不一致，建议重点复核。
            </p>

            <div className="review-actions">
              <Button type="primary" block>
                进入复核
              </Button>
              <Button block>退回补交</Button>
            </div>

            <div className="review-foot">
              <TeamOutlined aria-hidden="true" />
              另有 2 份等待复核 · 最晚 11-15 18:00
            </div>
          </aside>
        </div>

        <section className="state-strip" aria-label="状态与键盘焦点示例">
          <span className="state-strip__label">状态样例</span>
          <StatusPill status="success" />
          <StatusPill status="attention" />
          <StatusPill status="error" />
          <Button size="small" disabled>
            已截止
          </Button>
          <span className="state-strip__hint">按 Tab 键查看主操作的 2px 焦点环</span>
        </section>

        <footer className="page-footer">
          <span>EELab 设计方向对比 · issue #33</span>
          <span>页面内均为虚构示例数据，不代表真实学生或报告。</span>
        </footer>
      </main>
    </div>
  );
}
