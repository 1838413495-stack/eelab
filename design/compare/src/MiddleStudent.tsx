import { Button } from "antd";
import {
  ArrowRightOutlined,
  ExperimentOutlined,
  EyeOutlined,
  FileTextOutlined,
} from "@ant-design/icons";

import { reports, RowIcon, StatusPill } from "./Scenario";

export default function MiddleStudent() {
  return (
    <div className="compare compare--middle mid-student">
      <a className="skip-link" href="#workspace">
        跳到主要内容
      </a>

      <header className="mid-appbar">
        <div className="mid-appbar__inner mid-width">
          <div className="brand mid-brand" aria-label="EELab 电子信息实验">
            <span className="brand__mark" aria-hidden="true">
              <svg viewBox="0 0 32 32" width="28" height="28">
                <defs>
                  <linearGradient id="mid-brand-guava" x1="4" y1="4" x2="28" y2="28">
                    <stop stopColor="#F06F9B" />
                    <stop offset="0.62" stopColor="#D94F7B" />
                    <stop offset="1" stopColor="#6FB77F" />
                  </linearGradient>
                </defs>
                <rect width="32" height="32" rx="10" fill="url(#mid-brand-guava)" opacity="0.16" />
                <path
                  d="M5 17c3.2-8 5.2-8 8 0s4.9 8 8 0 5.1-8 6 0"
                  fill="none"
                  stroke="url(#mid-brand-guava)"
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

          <nav className="topnav mid-topnav" aria-label="主导航">
            <span className="topnav__item topnav__item--active">工作台</span>
            <span className="topnav__item">我的报告</span>
            <span className="topnav__item">成绩反馈</span>
          </nav>

          <div className="appbar__meta">
            <span className="demo-pill">示例数据</span>
            <span className="today">11 月 14 日 · 周五</span>
            <span className="avatar mid-avatar" aria-label="示例学生头像">
              示
            </span>
          </div>
        </div>
      </header>

      <main className="mid-main mid-width" id="workspace">
        <section className="mid-hero" aria-labelledby="hero-title">
          <div className="mid-hero__copy">
            <span className="mid-eyebrow">学生工作台 · 模拟电子技术</span>
            <h1 id="hero-title">下午好，示例同学</h1>
            <p className="mid-hero__lead">
              本周有 2 份实验报告待完成，1 份需要补充波形证据。先完成最接近截止时间的一份，
              你的实验数据已经自动保存。
            </p>
            <div className="mid-hero__actions">
              <Button id="primary-action" type="primary">
                继续撰写
              </Button>
              <Button>查看任务要求</Button>
            </div>
            <div className="mid-hero__meta">
              <span>
                <ExperimentOutlined aria-hidden="true" /> 模拟电子技术
              </span>
              <span>
                <FileTextOutlined aria-hidden="true" /> 5 份实验报告
              </span>
              <span className="mid-hero__meta-alert">
                <EyeOutlined aria-hidden="true" /> 1 项需关注
              </span>
            </div>
          </div>

          <aside className="mid-deadline" aria-label="最近截止任务">
            <div className="mid-deadline__top">
              <span>下一截止</span>
              <span className="mid-soft-pill">4 天后</span>
            </div>
            <strong>共射放大电路实验报告</strong>
            <span className="mid-deadline__date">11 月 18 日 23:59</span>
            <div className="mid-progress" aria-label="报告进度 60%">
              <span style={{ width: "60%" }} />
            </div>
            <div className="mid-deadline__foot">
              <span>报告进度 60%</span>
              <span>3 组数据已就绪</span>
            </div>
          </aside>
        </section>

        <section className="mid-overview" aria-label="本周学习概览">
          <article className="mid-task">
            <div className="mid-section-head">
              <span className="mid-kicker">当前任务</span>
              <StatusPill status="processing" />
            </div>
            <h2>共射放大电路实验报告</h2>
            <p className="mid-copy">
              静态工作点、波形分析与误差讨论尚未完成。建议先补齐波形证据，再提交给教师复核。
            </p>
            <div className="mid-progress mid-progress--large" aria-label="当前任务完成度 60%">
              <span style={{ width: "60%" }} />
            </div>
            <div className="mid-chip-row">
              <span>3 组数据</span>
              <span>4 幅图表</span>
              <span className="mid-chip-row__attention">1 项待补</span>
            </div>
          </article>

          <aside className="mid-week" aria-label="本周概览">
            <div className="mid-section-head">
              <span className="mid-kicker mid-kicker--blue">本周概览</span>
              <span className="mid-week__label">第 11 周</span>
            </div>
            <div className="mid-stats">
              <div className="mid-stat mid-stat--success">
                <strong>3</strong>
                <span>已完成</span>
              </div>
              <div className="mid-stat mid-stat--pending">
                <strong>2</strong>
                <span>待提交</span>
              </div>
              <div className="mid-stat mid-stat--attention">
                <strong>1</strong>
                <span>需关注</span>
              </div>
            </div>
            <p className="mid-note">保持当前节奏，预计周六前可完成本周实验。</p>
          </aside>
        </section>

        <section className="mid-report-sheet" aria-labelledby="reports-title">
          <header className="mid-list-head">
            <div>
              <span className="mid-kicker">学习记录</span>
              <h2 id="reports-title">报告状态</h2>
              <p>按截止时间排序 · 5 份报告</p>
            </div>
            <Button type="link" size="small">
              查看全部 <ArrowRightOutlined />
            </Button>
          </header>

          <ul className="mid-report-rows">
            {reports.map((report) => (
              <li className={`mid-report-row mid-report-row--${report.status}`} key={report.key}>
                <RowIcon status={report.status} />
                <div className="mid-report-row__body">
                  <strong>{report.title}</strong>
                  <span>{report.meta}</span>
                </div>
                <StatusPill status={report.status} />
                <Button
                  type="link"
                  danger={report.status === "error"}
                  size="small"
                  disabled={report.disabled}
                  className="mid-report-row__action"
                >
                  {report.action}
                </Button>
              </li>
            ))}
          </ul>
        </section>

        <section className="mid-state-strip" aria-label="状态与键盘焦点示例">
          <span className="mid-state-strip__label">状态样例</span>
          <StatusPill status="success" />
          <StatusPill status="attention" />
          <StatusPill status="error" />
          <Button size="small" disabled>
            已截止
          </Button>
          <span className="mid-state-strip__hint">按 Tab 键查看主操作的 2px 焦点环</span>
        </section>

        <footer className="mid-footer">
          <span>EELab 中间方案 · 学生任务页 · issue #33</span>
          <span>页面内均为虚构示例数据，不代表真实学生或报告。</span>
        </footer>
      </main>
    </div>
  );
}
