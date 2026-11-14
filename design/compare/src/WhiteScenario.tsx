import { Button } from "antd";
import {
  ArrowRightOutlined,
  ExperimentOutlined,
  EyeOutlined,
  FileTextOutlined,
  RobotOutlined,
  TeamOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";

import { reports, RowIcon, StatusPill } from "./Scenario";

export default function WhiteScenario() {
  return (
    <div className="compare compare--white">
      <a className="skip-link" href="#workspace">
        跳到主要内容
      </a>

      <header className="white-appbar">
        <div className="white-appbar__inner page-width">
          <div className="brand white-brand" aria-label="EELab 电子信息实验">
            <span className="brand__mark" aria-hidden="true">
              <svg viewBox="0 0 32 32" width="28" height="28">
                <defs>
                  <linearGradient id="white-brand-guava" x1="4" y1="4" x2="28" y2="28">
                    <stop stopColor="#F06F9B" />
                    <stop offset="0.62" stopColor="#D94F7B" />
                    <stop offset="1" stopColor="#6FB77F" />
                  </linearGradient>
                </defs>
                <rect width="32" height="32" rx="10" fill="url(#white-brand-guava)" opacity="0.16" />
                <path
                  d="M5 17c3.2-8 5.2-8 8 0s4.9 8 8 0 5.1-8 6 0"
                  fill="none"
                  stroke="url(#white-brand-guava)"
                  strokeLinecap="round"
                  strokeWidth="2.4"
                />
                <circle cx="24.5" cy="8" r="2" fill="#6FB77F" />
              </svg>
            </span>
            <span className="brand__text">
              <strong>EELab</strong>
              <small>电子信息实验 · 智能评阅</small>
            </span>
          </div>

          <nav className="topnav white-topnav" aria-label="主导航">
            <span className="topnav__item topnav__item--active">工作台</span>
            <span className="topnav__item">我的报告</span>
            <span className="topnav__item">成绩反馈</span>
          </nav>

          <div className="appbar__meta">
            <span className="demo-pill">示例数据</span>
            <span className="today">11 月 14 日 · 周五</span>
            <span className="avatar white-avatar" aria-label="示例学生头像">
              示
            </span>
          </div>
        </div>
      </header>

      <main className="white-main" id="workspace">
        <section className="white-hero" aria-labelledby="hero-title">
          <div className="white-hero__copy">
            <span className="white-eyebrow">学生工作台 · 模拟电子技术</span>
            <h1 id="hero-title">下午好，示例同学</h1>
            <p className="white-hero__lead">
              本周有 2 份实验报告待完成，1 份需要补充波形证据。先完成最接近截止时间的一份，
              你的实验数据已经自动保存。
            </p>
            <div className="white-hero__actions">
              <Button id="primary-action" type="primary">
                继续撰写
              </Button>
              <Button>查看任务要求</Button>
            </div>
            <div className="white-hero__meta">
              <span>
                <ExperimentOutlined aria-hidden="true" /> 模拟电子技术
              </span>
              <span>
                <FileTextOutlined aria-hidden="true" /> 5 份实验报告
              </span>
              <span className="white-hero__meta-alert">
                <EyeOutlined aria-hidden="true" /> 1 项需关注
              </span>
            </div>
          </div>

          <aside className="white-deadline" aria-label="最近截止任务">
            <span className="white-deadline__kicker">下一截止 · 4 天后</span>
            <strong>共射放大电路实验报告</strong>
            <span className="white-deadline__date">11 月 18 日 23:59</span>
            <div className="white-progress" aria-label="报告进度 60%">
              <span style={{ width: "60%" }} />
            </div>
            <div className="white-deadline__foot">
              <span>报告进度 60%</span>
              <span>3 组数据已就绪</span>
            </div>
          </aside>
        </section>

        <section className="white-overview" aria-label="本周学习概览">
          <article className="white-task">
            <div className="white-section-head">
              <span className="white-kicker">当前任务</span>
              <StatusPill status="processing" />
            </div>
            <h2>共射放大电路实验报告</h2>
            <p className="white-body-copy">
              静态工作点、波形分析与误差讨论尚未完成。建议先补齐波形证据，再提交给教师复核。
            </p>
            <div className="white-progress white-progress--large" aria-label="当前任务完成度 60%">
              <span style={{ width: "60%" }} />
            </div>
            <div className="white-chip-row">
              <span>3 组数据</span>
              <span>4 幅图表</span>
              <span className="white-chip-row__attention">1 项待补</span>
            </div>
          </article>

          <article className="white-week">
            <div className="white-section-head">
              <span className="white-kicker">本周概览</span>
              <span className="white-week__label">第 11 周</span>
            </div>
            <div className="white-stats">
              <div className="white-stat white-stat--success">
                <strong>3</strong>
                <span>已完成</span>
              </div>
              <div className="white-stat white-stat--pending">
                <strong>2</strong>
                <span>待提交</span>
              </div>
              <div className="white-stat white-stat--attention">
                <strong>1</strong>
                <span>需关注</span>
              </div>
            </div>
            <p className="white-note">保持当前节奏，预计周六前可完成本周实验。</p>
          </article>
        </section>

        <section className="white-reports" aria-labelledby="reports-title">
          <header className="white-list-head">
            <div>
              <span className="white-kicker">学习记录</span>
              <h2 id="reports-title">报告状态</h2>
              <p>按截止时间排序 · 5 份报告</p>
            </div>
            <Button type="link" size="small">
              查看全部 <ArrowRightOutlined />
            </Button>
          </header>

          <ul className="white-report-list">
            {reports.map((report) => (
              <li className={`white-report-row white-report-row--${report.status}`} key={report.key}>
                <RowIcon status={report.status} />
                <div className="white-report-row__body">
                  <strong>{report.title}</strong>
                  <span>{report.meta}</span>
                </div>
                <StatusPill status={report.status} />
                <Button
                  type="link"
                  danger={report.status === "error"}
                  size="small"
                  disabled={report.disabled}
                  className="white-report-row__action"
                >
                  {report.action}
                </Button>
              </li>
            ))}
          </ul>
        </section>

        <section className="white-review" aria-labelledby="review-title">
          <header className="white-list-head white-list-head--review">
            <div>
              <span className="white-kicker white-kicker--blue">教师视角</span>
              <h2 id="review-title">待复核</h2>
              <p>按提交时间排序 · 3 份待处理</p>
            </div>
            <span className="white-review__count">3 份</span>
          </header>

          <div className="white-review__student">
            <span className="white-avatar white-avatar--review" aria-hidden="true">
              示
            </span>
            <div className="white-review__who">
              <strong>示例学生 A</strong>
              <span>共射放大电路 · 11-13 21:40</span>
            </div>
            <StatusPill status="attention" />
          </div>

          <div className="white-review__metrics">
            <div>
              <span>AI 建议分</span>
              <strong>86.5</strong>
            </div>
            <div>
              <span>证据</span>
              <strong>12 条</strong>
            </div>
            <p>
              <EyeOutlined aria-hidden="true" />
              已定位 3 处需要人工确认的内容
            </p>
          </div>

          <div className="white-ai-card">
            <span className="white-ai-card__icon" aria-hidden="true">
              <RobotOutlined />
            </span>
            <div>
              <span className="white-ai-card__label">
                <ThunderboltOutlined aria-hidden="true" /> AI 建议 · 需人工确认
              </span>
              <strong>波形图与结论不一致，建议重点复核。</strong>
              <span>可对照第 3 组波形的峰峰值与报告第 4 节结论。</span>
            </div>
          </div>

          <div className="white-review__actions">
            <Button type="primary">进入复核</Button>
            <Button>退回补交</Button>
          </div>

          <p className="white-review__foot">
            <TeamOutlined aria-hidden="true" />
            另有 2 份等待复核 · 最晚 11-15 18:00
          </p>
        </section>

        <section className="white-state-strip" aria-label="状态与键盘焦点示例">
          <span className="white-state-strip__label">状态样例</span>
          <StatusPill status="success" />
          <StatusPill status="attention" />
          <StatusPill status="error" />
          <Button size="small" disabled>
            已截止
          </Button>
          <span className="white-state-strip__hint">按 Tab 键查看主操作的 2px 焦点环</span>
        </section>

        <footer className="white-footer">
          <span>EELab 白底内容画布方案 · issue #33</span>
          <span>页面内均为虚构示例数据，不代表真实学生或报告。</span>
        </footer>
      </main>
    </div>
  );
}
