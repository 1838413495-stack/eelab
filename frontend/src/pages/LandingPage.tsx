import { useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { Link } from "react-router-dom";
import { ROLE_HOME } from "@/router/navigation";
import { useSession } from "@/stores/session";
import { landingMock, type LandingMockKey } from "@/pages/landingMocks";
import "./landing.css";

/**
 * 产品首页（#33 首页进应用）：/ 这条公开路由，登录前就能看，不需要令牌也不发业务请求。
 *
 * 三处与应用基线对齐的取舍：
 * - 界面复刻整块 aria-hidden，所以里面没有可聚焦元素；键盘用户靠 skip-link 直达正文。
 * - 四张吉祥物只挂当前这张，否则首屏要为装饰件一次下载 4×80 kB。
 * - 画面按 960×600 固定设计面出图，再按实测宽度整体缩放（CSS 算不出"长度除长度"）。
 */

// 与 landing.css 的 --lp-shot-w 同步：改了那边必须改这里，否则缩放会错位。
const SHOT_WIDTH = 960;
const ROTATE_MS = 5200;

type Demo = {
  key: LandingMockKey;
  label: string;
  cap: string;
  mascotName: string;
  mascotLine: string;
  mascotImg: string;
};

const DEMOS: Demo[] = [
  {
    key: "review",
    label: "批阅工作台",
    cap: "三栏批阅：左取证与疑点，中看钉住版本正文，右做教师决定",
    mascotName: "批阅工作台",
    mascotLine: "AI 把证据一条条摆出来，最终给分仍由你定",
    mascotImg: "/brand/mascot-analytics.png",
  },
  {
    key: "editor",
    label: "报告编辑器",
    cap: "结构化编辑器：公式、代码、数据表格、电路图与波形截图",
    mascotName: "报告编辑器",
    mascotLine: "学生按模板写，单位与必填项由编辑器兜住",
    mascotImg: "/brand/mascot-chat.png",
  },
  {
    key: "rubric",
    label: "动态量规",
    cap: "动态量规设计器：维度、权重、检查项按实验独立配置",
    mascotName: "动态量规",
    mascotLine: "每个实验一份量规，AI 初评严格按它走",
    mascotImg: "/brand/mascot-idle.png",
  },
  {
    key: "progress",
    label: "提交进度",
    cap: "提交与评阅进度：异常分类集中处置，进度按真实状态推进",
    mascotName: "提交进度",
    mascotLine: "谁没交、谁在疑点、谁已发布，一眼看到",
    mascotImg: "/brand/mascot-completed.png",
  },
];

const PROBLEMS = [
  {
    no: "01",
    title: "报告格式各异，审阅先耗在排版",
    body: "公式靠截图、数据靠手敲、波形图随手粘贴。教师把时间花在“找在哪”而不是“对不对”。",
  },
  {
    no: "02",
    title: "分数给了，理由说不清",
    body: "批语往往是“分析不到位”。学生不知道自己错在哪一步，教师也难以回应质疑。",
  },
  {
    no: "03",
    title: "异常报告堆在批阅台前",
    body: "解析失败、版本混乱、批量导入格式不一，一个班总有几份卡住整个进度。",
  },
];

const FEATURES = [
  {
    kicker: "学生端",
    mock: "editor" as const,
    title: "结构化编辑器，写出来的报告天然规范",
    body: "模板章节固定，公式、代码块、数据表格、电路图与波形截图各有专门插入方式，交上来就是统一排版。",
    items: [
      { head: "必填项与单位检查", tail: "：提交前显式提示缺什么" },
      { head: "KaTeX 公式 + CodeMirror", tail: "：不用截图交公式" },
      { head: "版本留存", tail: "：每次提交可回溯" },
    ],
  },
  {
    kicker: "教师端 · 核心",
    mock: "review" as const,
    title: "三栏批阅台：证据、原文、决定同屏",
    body: "左边是 AI 已核验的证据与待处置疑点，中间是钉住版本的正文并支持单向定位高亮，右边是教师对每个维度的采用 / 修改 / 拒绝。",
    items: [
      { head: "建议分数关联原文", tail: "：点证据跳段落" },
      { head: "不确定项显式标注", tail: "：信息不足就说不足" },
      { head: "发布闸门自检", tail: "：缺给分、缺理由会拦住你" },
    ],
  },
  {
    kicker: "教师端 · 标准",
    mock: "rubric" as const,
    title: "动态量规，每个实验独立成规",
    body: "维度、权重、评价标准与检查项都可调，AI 的初评严格按这份量规执行，而不是套一个通用模板。",
    items: [
      { head: "默认五维可直接用", tail: "，也可完全重写" },
      { head: "尊重合理方案差异", tail: "：不以单一参考电路为准" },
    ],
  },
  {
    kicker: "教师端 · 进度",
    mock: "progress" as const,
    title: "提交与评阅进度，一眼看清卡在哪",
    body: "在线提交与批量导入并行，未提交、重复提交、解析异常、待复核分类集中处理，进度按真实状态推进。",
    items: [
      { head: "异常处置闭环", tail: "：解析失败有明确去处" },
      { head: "成绩汇总导出", tail: "与共性问题归纳" },
    ],
  },
];

const FLOW = [
  { no: "01", title: "任务发布", body: "上传课件与指导材料" },
  { no: "02", title: "模板生成", body: "AI 提取要求成草案，教师确认下发" },
  { no: "03", title: "报告编写", body: "结构化编辑器统一排版" },
  { no: "04", title: "提交管理", body: "在线提交与批量导入并存" },
  { no: "05", title: "智能分析", body: "文字公式数据图片多模态取证" },
  { no: "06", title: "教师复核", body: "逐项或聚焦疑点，修改留痕", gate: true },
  { no: "07", title: "成绩反馈", body: "发布后学生看分数与批语" },
];

const DIMENSIONS = [
  { name: "原理掌握与方案设计", weight: 25 },
  { name: "实验实施与数据完整性", weight: 25 },
  { name: "结果分析与问题解决", weight: 20 },
  { name: "综合应用与工程实践", weight: 15 },
  { name: "报告规范与科学表达", weight: 15 },
];

/** 示意画面：整块是复刻出来的界面，不参与无障碍树。 */
function Mock({ mock, uid }: { mock: LandingMockKey; uid: string }) {
  return (
    <div
      className="mock"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: landingMock(mock, uid) }}
    />
  );
}

export default function LandingPage() {
  const rootRef = useRef<HTMLDivElement>(null);
  const [active, setActive] = useState(0);
  const [paused, setPaused] = useState(false);
  const token = useSession((state) => state.token);
  const identity = useSession((state) => state.identity);
  // 首页优先：已登录也停在这页，只是把「登录体验」换成「进入工作台」。
  const entry = token && identity ? ROLE_HOME[identity.role] : "/login";
  const entryLabel = token && identity ? "进入工作台" : "登录体验";
  // 波形网格用 SVG pattern id，review 画面在页面里出现两次，id 必须按实例唯一。
  const uid = useId().replace(/[^a-zA-Z\d]/g, "");

  // 自动轮播：鼠标停在演示区或焦点落进按钮组时停住；
  // 减弱动效偏好下不轮播（global.css 压得住动画，压不住定时器）。
  useEffect(() => {
    if (paused) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const timer = window.setInterval(() => setActive((i) => (i + 1) % DEMOS.length), ROTATE_MS);
    return () => window.clearInterval(timer);
  }, [paused]);

  // 进场揭示：先打 data-lp-wait 再观察，避免"先看见再淡入"的闪一下。
  useLayoutEffect(() => {
    const root = rootRef.current;
    if (!root || typeof IntersectionObserver === "undefined") return;
    root.dataset.lpWait = "";
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.classList.add("in");
          io.unobserve(entry.target);
        }
      },
      { rootMargin: "0px 0px -8% 0px" },
    );
    root.querySelectorAll("[data-reveal]").forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, []);

  // 复刻画面整体缩放：按各 frame 的实测宽度除设计稿宽度，容器变化时重量一次。
  useEffect(() => {
    const root = rootRef.current;
    if (!root) return;
    const frames = Array.from(root.querySelectorAll<HTMLElement>(".frame"));
    const fit = () => {
      for (const frame of frames) {
        frame.style.setProperty("--lp-k", String(frame.clientWidth / SHOT_WIDTH));
      }
    };
    fit();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(fit);
    frames.forEach((frame) => ro.observe(frame));
    return () => ro.disconnect();
  }, []);

  const demo = DEMOS[active];

  return (
    <div className="eelab-landing" ref={rootRef}>
      <a className="eelab-skip-link" href="#main">
        跳到主要内容
      </a>

      <header className="hdr">
        <div className="eelab-landing-wrap-wide hdr-in">
          {/* 品牌位就在首页上，用页内锚点回到顶部；用 Link to="/" 只会重渲染同一个页面，点了没反应。 */}
          <a className="brand" href="#top">
            <img src="/brand/logo-mark-96.png" alt="" width={26} height={26} />
            <span>
              EELab
              <small>电子信息实验智能辅助评阅系统</small>
            </span>
          </a>
          <nav className="nav" aria-label="主导航">
            <a href="#problems">解决什么</a>
            <a href="#features">产品能力</a>
            <a href="#workflow">业务闭环</a>
            <a href="#rubric">评价体系</a>
          </nav>
          <div className="hdr-cta">
            <Link className="btn btn-primary btn-sm" to={entry}>
              {entryLabel}
            </Link>
          </div>
        </div>
      </header>

      <main id="main" tabIndex={-1}>
        <section className="hero" id="top">
          <div className="eelab-landing-wrap-wide hero-in">
            <div className="hero-copy">
              <span className="chip">面向高校电子信息类实验课程</span>
              <h1>
                实验报告评阅
                <br />
                每个分数<em>有据可查</em>
              </h1>
              <p className="lead">
                从任务下发、学生在线编写提交，到 AI 取证初评、教师复核确认与成绩发布 —— 一条走完，分数能直接点回报告原文。
              </p>
              <div className="hero-act">
                <Link className="btn btn-primary btn-lg" to={entry}>
                  {entryLabel}
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth={1.8}>
                    <path d="M3 8h10M9 4l4 4-4 4" />
                  </svg>
                </Link>
                <a className="btn btn-ghost btn-lg" href="#workflow">
                  了解完整流程
                </a>
              </div>
              <div className="trust">
                <span className="roles">
                  <span className="chip">学生</span>
                  <span className="chip chip-plain">教师</span>
                </span>
                <span className="trust-note">AI 建议分数与置信度不向学生展示，最终成绩由教师确认发布</span>
              </div>

              <div className="hero-mascot" aria-hidden="true">
                <div className="mascot-stage">
                  <img
                    // 换 key 是为了让入场动画在每张吉祥物上重跑一次，而不是复用同一个 img 节点。
                    key={demo.key}
                    src={demo.mascotImg}
                    alt=""
                    width={152}
                    height={152}
                  />
                </div>
                <p className="mascot-cap">
                  <b>{demo.mascotName}</b>
                  {demo.mascotLine}
                </p>
              </div>
            </div>

            <div
              className="hero-demo"
              onMouseEnter={() => setPaused(true)}
              onMouseLeave={() => setPaused(false)}
              onFocusCapture={() => setPaused(true)}
              onBlurCapture={() => setPaused(false)}
            >
              <div className="demo-tabs" role="group" aria-label="产品界面预览">
                {DEMOS.map((d, i) => (
                  <button
                    key={d.key}
                    type="button"
                    aria-pressed={i === active}
                    onClick={() => setActive(i)}
                  >
                    {d.label}
                  </button>
                ))}
              </div>
              <div className="demo-stage">
                {DEMOS.map((d, i) => (
                  <div key={d.key} className={`frame${i === active ? " on" : ""}`}>
                    <Mock mock={d.key} uid={`lp-demo-${uid}`} />
                  </div>
                ))}
              </div>
              <p className="demo-note">
                <i aria-hidden="true" />
                {demo.cap}
              </p>
            </div>
          </div>
        </section>

        <section className="sec" id="problems">
          <div className="eelab-landing-wrap">
            <header className="sec-head" data-reveal>
              <p className="kicker">为什么需要它</p>
              <h2>实验课评阅的三处真实卡点</h2>
              <p className="sub">不是把分数算得更快，而是让评价过程可核查、可追溯。</p>
            </header>
            <div className="prob-grid">
              {PROBLEMS.map((p) => (
                <article className="prob" key={p.no} data-reveal>
                  <p className="no">{p.no}</p>
                  <h3>{p.title}</h3>
                  <p>{p.body}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="sec sec-alt" id="features">
          <div className="eelab-landing-wrap-wide">
            <header className="sec-head" data-reveal>
              <p className="kicker">产品能力</p>
              <h2>四个界面，从编写到签发各管一段</h2>
            </header>

            {FEATURES.map((f, i) => (
              <div className={`feat${i % 2 === 1 ? " rev" : ""}`} key={f.mock}>
                <div className="feat-copy" data-reveal>
                  <p className="k">{f.kicker}</p>
                  <h3>{f.title}</h3>
                  <p>{f.body}</p>
                  <ul className="feat-list">
                    {f.items.map((item) => (
                      <li key={item.head}>
                        <span className="ic">✓</span>
                        <span>
                          <b>{item.head}</b>
                          {item.tail}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
                <div data-reveal>
                  <div className="frame">
                    <Mock mock={f.mock} uid={`lp-feat-${uid}`} />
                  </div>
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="sec" id="workflow">
          <div className="eelab-landing-wrap-wide">
            <header className="sec-head" data-reveal>
              <p className="kicker">业务闭环</p>
              <h2>从任务下发到成绩反馈，中间不断链</h2>
              <p className="sub">每一环都在系统内完成，教师复核是发布前的最后一道闸。</p>
            </header>
            <div className="flow7">
              {FLOW.map((step) => (
                <article className={`fstep${step.gate ? " gate" : ""}`} key={step.no} data-reveal>
                  <p className="n">{step.no}</p>
                  <h3>{step.title}</h3>
                  <p>{step.body}</p>
                </article>
              ))}
            </div>
          </div>
        </section>

        <section className="sec sec-alt" id="rubric">
          <div className="eelab-landing-wrap-wide">
            <header className="sec-head" data-reveal>
              <p className="kicker">评价体系</p>
              <h2>可解释的辅助评阅，不是自动判分</h2>
              <p className="sub">系统提供默认五维量规，教师可按教学目标自由调整。</p>
            </header>
            <div className="rub">
              <div data-reveal>
                {DIMENSIONS.map((d) => (
                  <div className="dimbar" key={d.name}>
                    <span className="nm">{d.name}</span>
                    <span className="bar">
                      <i style={{ "--w": `${(d.weight / 25) * 100}%` } as CSSProperties} />
                    </span>
                    <span className="pc">{d.weight}%</span>
                  </div>
                ))}
              </div>
              <div className="stack2" data-reveal>
                <div className="card card-ai">
                  <div className="pane-h">AI 评价草案</div>
                  <p className="stack-copy">
                    各维度建议分数与理由 · 关联原文与图片位置的证据引用 · 数据矛盾与信息缺失显式标注
                  </p>
                </div>
                <div className="arw" aria-hidden="true">
                  ↓
                </div>
                <div className="card">
                  <div className="pane-h">教师复核确认</div>
                  <p className="stack-copy">
                    逐项完整复核 / 重点疑点复核 · 调整分数补充批语 · 修改全程留痕，确认后发布
                  </p>
                </div>
              </div>
            </div>
          </div>
        </section>

        <section className="cta" id="cta">
          <div className="eelab-landing-wrap-wide cta-in">
            <div>
              <h2>把下一轮实验报告，放到有据可查的批阅台上</h2>
              <p>整班批量导入已有报告材料，也支持学生在线编写提交；单门实验课从一份量规就能跑通。</p>
            </div>
            <div className="cta-act">
              <Link className="btn btn-primary btn-lg" to={entry}>
                {entryLabel}
              </Link>
              <a className="btn btn-ghost btn-lg" href="#features">
                看四个界面
              </a>
            </div>
          </div>
        </section>
      </main>

      <footer className="ftr">
        <div className="eelab-landing-wrap ftr-in">
          <div>
            <a className="brand" href="#top">
              <img src="/brand/logo-mark-96.png" alt="" width={26} height={26} />
              <span>EELab</span>
            </a>
            <p className="ftr-desc">
              电子信息实验智能辅助评阅系统
              <br />
              AI 辅助评阅 · 教师主导评价 · 评价过程有据可查
            </p>
          </div>
          <div>
            <h3>产品</h3>
            <ul>
              <li>
                <a href="#features">报告编辑器</a>
              </li>
              <li>
                <a href="#features">批阅工作台</a>
              </li>
              <li>
                <a href="#rubric">动态量规</a>
              </li>
              <li>
                <a href="#workflow">业务闭环</a>
              </li>
            </ul>
          </div>
          <div>
            <h3>开始使用</h3>
            <ul>
              <li>
                <Link to={entry}>{entryLabel}</Link>
              </li>
              <li>
                <a href="#features">界面演示</a>
              </li>
            </ul>
          </div>
        </div>
        <div className="eelab-landing-wrap ftr-note">
          <p>页面内界面均为真实界面复刻示意</p>
          <p>© 2026 EELab</p>
        </div>
      </footer>
    </div>
  );
}
