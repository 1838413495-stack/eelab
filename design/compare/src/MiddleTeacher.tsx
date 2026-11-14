import { Button } from "antd";
import {
  ArrowRightOutlined,
  EyeOutlined,
  FileSearchOutlined,
  RobotOutlined,
  TeamOutlined,
  ThunderboltOutlined,
} from "@ant-design/icons";

import { StatusPill } from "./Scenario";

const queue = [
  {
    key: "a",
    name: "示例学生 A",
    report: "共射放大电路实验报告",
    time: "11-13 21:40",
    score: "86.5",
    evidence: 12,
    attention: true,
  },
  {
    key: "b",
    name: "示例学生 B",
    report: "差分放大电路实验报告",
    time: "11-14 08:55",
    score: "92.0",
    evidence: 9,
    attention: false,
  },
  {
    key: "c",
    name: "示例学生 C",
    report: "负反馈放大电路实验报告",
    time: "11-14 10:20",
    score: "78.5",
    evidence: 15,
    attention: false,
  },
];

const evidence = [
  {
    title: "波形图 3 · 峰峰值记录",
    detail: "与报告第 4 节结论不一致",
    status: "attention",
    statusText: "需人工确认",
  },
  {
    title: "静态工作点计算",
    detail: "公式与原始数据一致",
    status: "success",
    statusText: "已核验",
  },
  {
    title: "误差讨论",
    detail: "缺少对照实验数据",
    status: "attention",
    statusText: "建议补交",
  },
];

export default function MiddleTeacher() {
  return (
    <div className="compare compare--middle mid-teacher">
      <a className="skip-link" href="#workspace">
        跳到主要内容
      </a>

      <header className="mid-appbar">
        <div className="mid-appbar__inner mid-width">
          <div className="brand mid-brand" aria-label="EELab 电子信息实验">
            <span className="brand__mark" aria-hidden="true">
              <svg viewBox="0 0 32 32" width="28" height="28">
                <defs>
                  <linearGradient id="mid-teacher-brand" x1="4" y1="4" x2="28" y2="28">
                    <stop stopColor="#F06F9B" />
                    <stop offset="0.62" stopColor="#D94F7B" />
                    <stop offset="1" stopColor="#6FB77F" />
                  </linearGradient>
                </defs>
                <rect width="32" height="32" rx="10" fill="url(#mid-teacher-brand)" opacity="0.16" />
                <path
                  d="M5 17c3.2-8 5.2-8 8 0s4.9 8 8 0 5.1-8 6 0"
                  fill="none"
                  stroke="url(#mid-teacher-brand)"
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
            <span className="topnav__item topnav__item--active">批阅工作台</span>
            <span className="topnav__item">课程报告</span>
            <span className="topnav__item">成绩册</span>
          </nav>

          <div className="appbar__meta">
            <span className="demo-pill">示例数据</span>
            <span className="today">11 月 14 日 · 周五</span>
            <span className="avatar mid-avatar" aria-label="示例教师头像">
              师
            </span>
          </div>
        </div>
      </header>

      <main className="mid-main mid-width" id="workspace">
        <section className="mid-teacher-hero" aria-labelledby="review-page-title">
          <div className="mid-teacher-hero__copy">
            <span className="mid-eyebrow">教师工作台 · 模拟电子技术</span>
            <h1 id="review-page-title">待复核</h1>
            <p className="mid-hero__lead">
              3 份报告等待处理，其中 1 份需要重点查看。建议先核对波形证据与结论不一致的报告，
              再完成分数确认。
            </p>
            <div className="mid-hero__meta">
              <span>
                <TeamOutlined aria-hidden="true" /> 3 份待复核
              </span>
              <span>
                <EyeOutlined aria-hidden="true" /> 1 份需关注
              </span>
              <span>最晚 11-15 18:00</span>
            </div>
          </div>

          <aside className="mid-glass-summary" aria-label="今日批阅概览">
            <span className="mid-deadline__top">今日待办</span>
            <div className="mid-summary-stats">
              <div>
                <strong>3</strong>
                <span>待复核</span>
              </div>
              <div>
                <strong>1</strong>
                <span>需关注</span>
              </div>
              <div>
                <strong>18:00</strong>
                <span>最晚处理</span>
              </div>
            </div>
            <div className="mid-progress" aria-label="今日批阅完成度 25%">
              <span style={{ width: "25%" }} />
            </div>
            <span className="mid-deadline__foot">今日已完成 1 份 · 还剩 3 份</span>
          </aside>
        </section>

        <section className="mid-review-sheet" aria-label="待复核队列与报告详情">
          <aside className="mid-queue" aria-labelledby="queue-title">
            <header className="mid-queue__head">
              <div>
                <span className="mid-kicker mid-kicker--blue">批阅队列</span>
                <h2 id="queue-title">待复核</h2>
              </div>
              <span className="mid-count">3 份</span>
            </header>

            <ul className="mid-queue-list">
              {queue.map((item) => (
                <li key={item.key}>
                  <button
                    className={`mid-queue-row${item.key === "a" ? " is-active" : ""}`}
                    type="button"
                    aria-current={item.key === "a" ? "true" : undefined}
                  >
                    <span className="mid-avatar mid-avatar--queue" aria-hidden="true">
                      {item.name.slice(-1)}
                    </span>
                    <span className="mid-queue-row__body">
                      <strong>{item.name}</strong>
                      <span>{item.report}</span>
                      <small>{item.time}</small>
                    </span>
                    <StatusPill
                      status={item.attention ? "attention" : "neutral"}
                      label={item.attention ? "需关注" : "待复核"}
                    />
                  </button>
                </li>
              ))}
            </ul>

            <p className="mid-queue__foot">
              按提交时间排序 · 最近提交优先
            </p>
          </aside>

          <section className="mid-detail" aria-labelledby="detail-title">
            <header className="mid-detail__head">
              <div className="mid-detail__who">
                <span className="mid-avatar mid-avatar--detail" aria-hidden="true">
                  A
                </span>
                <div>
                  <h2 id="detail-title">示例学生 A</h2>
                  <span>共射放大电路实验报告 · 11-13 21:40 提交</span>
                </div>
              </div>
              <StatusPill status="attention" />
            </header>

            <div className="mid-detail__metrics">
              <div>
                <span>AI 建议分</span>
                <strong>86.5</strong>
              </div>
              <div>
                <span>证据</span>
                <strong>12 条</strong>
              </div>
              <div>
                <span>报告字数</span>
                <strong>2,480</strong>
              </div>
            </div>

            <div className="mid-evidence">
              <header className="mid-evidence__head">
                <div>
                  <span className="mid-kicker mid-kicker--blue">证据摘录</span>
                  <h3>需要人工确认的内容</h3>
                </div>
                <Button type="link" size="small">
                  查看全部 12 条 <ArrowRightOutlined />
                </Button>
              </header>

              <ul className="mid-evidence-list">
                {evidence.map((item) => (
                  <li className={`mid-evidence-row mid-evidence-row--${item.status}`} key={item.title}>
                    <span className="mid-evidence-row__icon" aria-hidden="true">
                      <FileSearchOutlined />
                    </span>
                    <div className="mid-evidence-row__body">
                      <strong>{item.title}</strong>
                      <span>{item.detail}</span>
                    </div>
                    <span className={`mid-evidence-status mid-evidence-status--${item.status}`}>
                      {item.statusText}
                    </span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="mid-ai-card">
              <span className="mid-ai-card__icon" aria-hidden="true">
                <RobotOutlined />
              </span>
              <div>
                <span className="mid-ai-card__label">
                  <ThunderboltOutlined aria-hidden="true" /> AI 建议 · 需人工确认
                </span>
                <strong>波形图与结论不一致，建议重点复核。</strong>
                <span>可对照第 3 组波形的峰峰值与报告第 4 节结论。</span>
              </div>
            </div>

            <div className="mid-detail__actions">
              <Button type="primary">进入复核</Button>
              <Button>退回补交</Button>
            </div>

            <p className="mid-detail__foot">
              <TeamOutlined aria-hidden="true" />
              另有 2 份等待复核 · 最晚 11-15 18:00
            </p>
          </section>
        </section>

        <footer className="mid-footer">
          <span>EELab 中间方案 · 教师批阅页 · issue #33</span>
          <span>页面内均为虚构示例数据，不代表真实学生或报告。</span>
        </footer>
      </main>
    </div>
  );
}
