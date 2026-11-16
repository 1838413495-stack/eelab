/* EELab 原型共享状态：localStorage 持久化，三端页面读写同一份数据。 */
(function () {
  const KEY = "eelab-proto-v3";

  const seed = function () {
    return {
      student: {
        reports: {
          exp05: {
            title: "实验 05 · 共射放大电路", week: "第 10 周 · 11-12 实验",
            due: "11 月 18 日 23:59", dueShort: "11 月 18 日", rest: "还剩 4 天",
            status: "draft", submittedAt: null,
            checklist: [
              { id: "qpoint", label: "静态工作点测量数据", done: true },
              { id: "noload", label: "空载输出波形截图", done: true },
              { id: "load", label: "负载输出波形截图", done: false },
              { id: "conclusion", label: "数据分析与结论", done: true },
            ],
            templateVersion: 2,
            lastSavedAt: "15:02",
            sections: [
              { key: "sec-aim", title: "一、实验目的与原理", blocks: [
                { id: "blk-aim-text", kind: "text", state: "editing", locked: true, text: "掌握共射放大电路的组成与工作原理，理解静态工作点对放大性能的影响。" },
              ] },
              { key: "sec-qpoint", title: "二、静态工作点测量", blocks: [
                { id: "blk-qpoint-text", kind: "text", state: "editing", locked: true, text: "UB=2.91V，UC=6.08V，UE=2.24V，UCE=3.84V，与理论估算基本一致。" },
                { id: "blk-qpoint-table", kind: "table", state: "preview", locked: true, caption: "静态工作点测量", head: ["测量点", "UB/V", "UC/V", "UE/V", "UCE"], rows: [["Q1", "2.91", "6.08", "2.24", "3.84"], ["Q2", "2.88", "6.12", "2.21", ""]] },
              ] },
              { key: "sec-wave", title: "三、仿真与波形", blocks: [
                { id: "blk-wave-text", kind: "text", state: "editing", locked: true, text: "空载输出波形见下图。" },
                { id: "blk-wave-code", kind: "code", state: "preview", free: true, lang: "python", code: "import numpy as np\nt = np.linspace(0, 2e-3, 400)\nu_in = 0.01 * np.sin(2 * np.pi * 1000 * t)\nu_out = -95 * u_in  # 空载增益约 -95" },
                { id: "blk-wave-noload", kind: "waveform", state: "preview", locked: true, variant: "noload", caption: "空载输出波形", file: { name: "waveform-noload.png", size: "248 KB" }, checklistId: "noload" },
                { id: "blk-wave-load", kind: "waveform", state: "empty", locked: true, variant: "load", caption: "负载输出波形", file: null, checklistId: "load" },
              ] },
              { key: "sec-conc", title: "四、数据分析与结论", blocks: [
                { id: "blk-conc-text", kind: "text", state: "editing", locked: true, text: "空载电压增益 Au≈-95，与理论值 -100 接近。" },
                { id: "blk-conc-formula", kind: "formula", state: "preview", free: true, src: "A_u = -\\frac{\\beta (R_c \\parallel R_L)}{r_{be}} \\approx -100" },
              ] },
            ],
            aux: [
              { id: "aux-unit", sectionKey: "sec-qpoint", blockId: "blk-qpoint-table", kind: "数据单位", num: "table", label: "的 UCE 列未标注单位（V）", status: "open", ignoredAt: null },
              { id: "aux-empty", sectionKey: "sec-qpoint", blockId: "blk-qpoint-table", kind: "表格完整性", num: "table", label: "存在空单元格（Q2 · UCE）", status: "open", ignoredAt: null },
              { id: "aux-caption", sectionKey: "sec-wave", blockId: "blk-wave-noload", kind: "格式", num: "figure", label: "图注未注明仿真条件（空载/负载）", status: "open", ignoredAt: null },
            ],
            freeSections: [
              { key: "free-err", title: "五、误差讨论", text: "电阻温漂与仪表读数误差是主要来源，后续可用温度补偿方案验证。" },
            ],
          },
          exp04: {
            title: "实验 04 · 差分放大电路", week: "第 9 周 · 11-12 退回",
            due: "11 月 16 日 23:59", dueShort: "11 月 16 日", rest: "还剩 2 天",
            status: "returned", returnedAt: "11-12",
            annotations: [
              { section: "二、静态工作点测量", text: "Q2 的 UCE 与理论值偏差超过 20%，请核对测量记录，或在报告中说明原因。" },
              { section: "四、数据分析与结论", text: "结论没有回应「差分增益与单端增益的关系」，请补充分析。" },
            ],
          },
        },
      },
      teacher: {
        dims: [
          { id: "d1", name: "原理掌握与方案设计", max: 25 },
          { id: "d2", name: "实验实施与数据完整性", max: 25 },
          { id: "d3", name: "结果分析与问题解决", max: 20 },
          { id: "d4", name: "综合应用与工程实践", max: 15 },
          { id: "d5", name: "报告规范与科学表达", max: 15 },
        ],
        /* 量规（#37）：三态版本齐活；v3 草案相对 v2 有真实差异，供「版本差异可读」演示。 */
        rubric: {
          id: 12,
          name: "实验 05 · 共射放大电路评分量规",
          scope: "实验任务 · 实验 05",
          versions: [
            { version: 3, status: "DRAFT", total: "100.00", confirmedAt: null, baseVersion: 2, dims: [
              { key: "principle_design", name: "原理掌握与方案设计", desc: "共射电路组成与静态工作点原理是否说清。", weight: "25.00", enabled: true, checks: [
                { name: "原理与估算依据", sev: "重要", required: true }] },
              { key: "implementation_data", name: "实验实施与数据完整性", desc: "测量记录是否完整、与正文数值是否一致。", weight: "20.00", enabled: true, checks: [
                { name: "静态工作点实测", sev: "阻断", required: true },
                { name: "空载输出波形", sev: "阻断", required: true },
                { name: "带载输出波形", sev: "阻断", required: true }] },
              { key: "analysis_problem_solving", name: "结果分析与问题解决", desc: "增益对比与失真原因是否用实测支撑。", weight: "20.00", enabled: true, checks: [
                { name: "增益与理论值对比", sev: "重要", required: true },
                { name: "失真原因定位", sev: "重要", required: true }] },
              { key: "engineering_practice", name: "综合应用与工程实践", desc: "元件选用、仪器使用与接线规范。", weight: "15.00", enabled: false, checks: [
                { name: "仪器使用与接线规范", sev: "次要", required: false }] },
              { key: "report_presentation", name: "报告规范与科学表达", desc: "图表单位、图注与结论表达。", weight: "15.00", enabled: true, checks: [
                { name: "图表单位与图注", sev: "次要", required: true },
                { name: "结论回应实验问题", sev: "重要", required: true }] },
              { key: "data_tool_usage", name: "仿真与数据处理工具", desc: "仿真参数与数据处理脚本是否可复现。", weight: "20.00", enabled: true, checks: [
                { name: "仿真条件与截图可复现", sev: "重要", required: true }] },
            ] },
            { version: 2, status: "ACTIVE", total: "100.00", confirmedAt: "11-09 20:41", baseVersion: 1, dims: [
              { key: "principle_design", name: "原理掌握与方案设计", desc: "共射电路组成与静态工作点原理是否说清。", weight: "25.00", enabled: true, checks: [
                { name: "原理与估算依据", sev: "重要", required: true }] },
              { key: "implementation_data", name: "实验实施与数据完整性", desc: "测量记录是否完整、与正文数值是否一致。", weight: "25.00", enabled: true, checks: [
                { name: "静态工作点实测", sev: "阻断", required: true },
                { name: "空载输出波形", sev: "阻断", required: true }] },
              { key: "analysis_problem_solving", name: "结果分析与问题解决", desc: "增益对比与误差讨论是否到位。", weight: "20.00", enabled: true, checks: [
                { name: "增益与理论值对比", sev: "重要", required: true },
                { name: "误差原因讨论", sev: "次要", required: false }] },
              { key: "engineering_practice", name: "综合应用与工程实践", desc: "元件选用、仪器使用与接线规范。", weight: "15.00", enabled: true, checks: [
                { name: "仪器使用与接线规范", sev: "次要", required: false }] },
              { key: "report_presentation", name: "报告规范与科学表达", desc: "图表单位、图注与结论表达。", weight: "15.00", enabled: true, checks: [
                { name: "图表单位与图注", sev: "次要", required: true },
                { name: "结论回应实验问题", sev: "重要", required: true }] },
            ] },
            { version: 1, status: "SUPERSEDED", total: "100.00", confirmedAt: "11-02 09:12", baseVersion: null, dims: [
              { key: "principle_design", name: "原理掌握与方案设计", desc: "实验原理理解与方案设计。", weight: "30.00", enabled: true, checks: [] },
              { key: "implementation_data", name: "实验实施与数据完整性", desc: "数据记录完整性。", weight: "30.00", enabled: true, checks: [
                { name: "静态工作点实测", sev: "阻断", required: true }] },
              { key: "analysis_problem_solving", name: "结果分析与问题解决", desc: "结果处理与误差分析。", weight: "20.00", enabled: true, checks: [] },
              { key: "engineering_practice", name: "综合应用与工程实践", desc: "工程实践表现。", weight: "10.00", enabled: true, checks: [] },
              { key: "report_presentation", name: "报告规范与科学表达", desc: "报告结构与表达规范。", weight: "10.00", enabled: true, checks: [] },
            ] },
          ],
        },
        queue: [
          { id: "linxiao", name: "林晓", exp: "实验 05 · 共射放大电路", submittedAt: "11-14 09:12", onTime: true,
            focus: { kind: "gap", text: "证据缺口：缺负载波形" }, ai: { d1: 22, d2: 19, d3: 16, d4: 13, d5: 12 },
            rationale: {
              d2: "报告中只有空载输出波形，缺少带载波形，带载增益无法核验，扣 6 分。",
              d3: "数据分析只对比了理论值，未讨论波形失真的原因。",
            },
            gap: { title: "缺负载波形", body: "学生只提交了空载输出波形，无法核验带载增益。缺口已定位到原文第三部分。", anchor: "sec-wave" },
            status: "pending", draft: null, published: null },
          { id: "sutong", name: "苏雨桐", exp: "实验 05 · 共射放大电路", submittedAt: "11-13 22:40", onTime: true,
            focus: { kind: "uncertain", text: "不确定项 2 处" }, ai: { d1: 21, d2: 20, d3: 15, d4: 12, d5: 12 },
            rationale: { d3: "失真原因分析引用了一篇无法打开的链接，真实性待核。", d5: "数据表格单位标注不全。" },
            gap: null, status: "pending", draft: null, published: null },
          { id: "zhao", name: "赵启铭", exp: "实验 05 · 共射放大电路", submittedAt: "11-12 20:15", onTime: true,
            focus: { kind: "gap", text: "证据缺口：缺静态工作点数据" }, ai: { d1: 22, d2: 20, d3: 16, d4: 14, d5: 13 },
            rationale: { d2: "静态工作点表格为空，偏置合理性无法判断。" },
            gap: { title: "缺静态工作点数据", body: "第二部分数据表为空，无法判断偏置设置是否合理。", anchor: "sec-qpoint" },
            status: "pending", draft: null, published: null },
          { id: "chen", name: "陈以恒", exp: "实验 05 · 共射放大电路", submittedAt: "11-14 08:57", onTime: false,
            focus: { kind: "none", text: "无" }, ai: { d1: 20, d2: 19, d3: 15, d4: 13, d5: 11 },
            rationale: {}, gap: null, status: "pending", draft: null, published: null },
          { id: "han", name: "韩俊", exp: "实验 05 · 共射放大电路", submittedAt: "11-13 21:03", onTime: true,
            focus: { kind: "none", text: "无" }, ai: { d1: 23, d2: 21, d3: 17, d4: 14, d5: 13 },
            rationale: {}, gap: null, status: "pending", draft: null, published: null },
        ],
        /* 任务理解草案（#38）：实验 9 为活样本（DRAFT + 1 UNCERTAIN + 1 MISSING），实验 5 为锁定只读。 */
        experiments: [
          { id: 5, name: "实验 05 · 共射放大电路", draftStatus: "CONFIRMED", hasTemplate: true, confirmedAt: "11-10 14:22" },
          { id: 9, name: "实验 09 · 有源滤波器设计", draftStatus: "DRAFT", hasTemplate: false,
            draft: {
              source: "AI_DRAFT", createdAt: "11-14 09:12",
              fields: [
                { kind: "PURPOSE", status: "PRESENT", revised: true, confidence: 0.92,
                  content: "掌握有源滤波器的设计方法，理解截止频率与品质因数的关系。",
                  evidence: [{ block: "材料第 2 页", text: "实验目的：掌握有源滤波器…" }] },
                { kind: "PRINCIPLE", status: "PRESENT", revised: false, confidence: 0.88,
                  content: "基于运算放大器的 Sallen-Key 拓扑，通过 RC 网络实现低通/高通/带通滤波。",
                  evidence: [{ block: "材料第 3-4 页", text: "Sallen-Key 电路…" }] },
                { kind: "OPERATION_REQUIREMENTS", status: "PRESENT", revised: false, confidence: 0.85,
                  content: "按给定参数搭建电路，测量幅频特性曲线，记录 -3dB 截止频率。",
                  evidence: [{ block: "材料第 5 页", text: "实验步骤…" }] },
                { kind: "KEY_PARAMETERS", status: "MISSING", revised: false, confidence: null,
                  content: null, evidence: [], uncertaintyReason: "材料未明确列出关键参数清单" },
                { kind: "DATA_RECORDING", status: "PRESENT", revised: false, confidence: 0.79,
                  content: "记录输入频率、输出电压幅值、相位差，绘制 Bode 图。",
                  evidence: [{ block: "材料第 6 页", text: "数据记录表…" }] },
                { kind: "REPORT_REQUIREMENTS", status: "UNCERTAIN", revised: false, confidence: 0.65,
                  content: "报告需包含电路原理图、实测数据、Bode 图与误差分析。",
                  evidence: [
                    { block: "材料第 7 页", text: "报告要求：原理图、数据…" },
                    { block: "材料第 8 页", text: "附录 B：报告模板（未提及 Bode 图）" }
                  ],
                  uncertaintyReason: "两处材料对报告内容要求不一致" },
              ],
            },
          },
        ],
        /* 提交管理（#39）：实验 5 的提交/异常/缺口数据。 */
        submissions: {
          5: {
            roster: [
              { studentId: "linxiao", studentNo: "2024001", name: "林晓", status: "SUBMITTED", submittedAt: "11-14 09:12" },
              { studentId: "sutong", studentNo: "2024002", name: "苏雨桐", status: "SUBMITTED", submittedAt: "11-13 22:40" },
              { studentId: "zhao", studentNo: "2024003", name: "赵启铭", status: "RETURNED", returnedAt: "11-14 10:00", reason: "数据表为空" },
              { studentId: "chen", studentNo: "2024004", name: "陈以恒", status: "DRAFT", lastSaved: "11-14 08:57" },
              { studentId: "han", studentNo: "2024005", name: "韩俊", status: "SUBMITTED", submittedAt: "11-13 21:03" },
              { studentId: "wang", studentNo: "2024006", name: "王浩然", status: null },
              { studentId: "li", studentNo: "2024007", name: "李思远", status: "WITHDRAWN", withdrawnAt: "11-13 18:30" },
            ],
            anomalies: [
              { id: "a1", kind: "DUPLICATE_SUBMISSION", studentId: "sutong", message: "同一实验提交 2 次", status: "OPEN", createdAt: "11-13 22:45" },
              { id: "a2", kind: "PARSE_FAILED", studentId: "linxiao", message: "PDF 解析失败：页码缺失", status: "OPEN", createdAt: "11-14 09:15" },
            ],
          },
        },
      },
      admin: {
        courses: [
          { id: "ee201-2", name: "模拟电子技术", code: "EE201", cls: "电子信息工程 2 班", teacher: "陈老师", students: 48, status: "进行中",
            issue: { kind: "ungrouped", level: "tip", text: "2 名学生未分组", impact: "不影响提交，可学期内处理", resolved: false } },
          { id: "ee201-1", name: "模拟电子技术", code: "EE201", cls: "电子信息工程 1 班", teacher: "刘老师", students: 46, status: "进行中", issue: null },
          { id: "ee203", name: "数字电子技术", code: "EE203", cls: "通信工程 1 班", teacher: "王老师", students: 50, status: "进行中",
            issue: { kind: "inactive", level: "tip", text: "1 名教师账号未激活", impact: "该教师暂时无法登录", resolved: false } },
          { id: "ee101", name: "电路分析基础", code: "EE101", cls: "电子信息工程 3 班", teacher: "孙老师", students: 44, status: "已结课", issue: null },
          { id: "ee305", name: "高频电子线路", code: "EE305", cls: "通信工程 2 班", teacher: null, students: 0, status: "未开始",
            issue: { kind: "no-teacher", level: "risk", text: "未指派任课教师", impact: "课程无法运行，需立即处理", resolved: false } },
        ],
        /* 成绩反馈（#40/#25）：学生端成绩 + 教师端分析。 */
        grades: {
          student: {
            linxiao: {
              experimentId: 5, experimentName: "实验 05 · 共射放大电路",
              totalScore: 82, maxScore: 100, releasedAt: "11-15 14:00",
              dimensions: [
                { key: "data", name: "数据完整性", score: 25, maxScore: 30, weight: 30 },
                { key: "analysis", name: "结果分析", score: 32, maxScore: 40, weight: 40 },
                { key: "circuit", name: "电路搭建", score: 25, maxScore: 30, weight: 30 },
              ],
              teacherComment: "数据记录完整，但误差分析不够深入。",
            },
          },
          analytics: {
            5: {
              experimentName: "实验 05 · 共射放大电路",
              totalStudents: 48, submitted: 45, avgScore: 78.5, medianScore: 80,
              distribution: { "90-100": 8, "80-89": 18, "70-79": 12, "60-69": 5, "<60": 2 },
              dimensionAvg: [
                { key: "data", name: "数据完整性", avg: 26.5, max: 30 },
                { key: "analysis", name: "结果分析", avg: 31.2, max: 40 },
                { key: "circuit", name: "电路搭建", avg: 24.8, max: 30 },
              ],
            },
          },
        },
      },
    };
  };

  let memoryFallback = null;
  function read() {
    try {
      const raw = localStorage.getItem(KEY);
      if (raw) return JSON.parse(raw);
    } catch (e) { /* file:// 等场景降级为内存 */ }
    if (memoryFallback) return memoryFallback;
    memoryFallback = seed();
    return memoryFallback;
  }
  function write(s) {
    memoryFallback = s;
    try { localStorage.setItem(KEY, JSON.stringify(s)); } catch (e) { /* 同上 */ }
  }

  window.EELab = {
    load: read,
    save: write,
    reset() { memoryFallback = seed(); try { localStorage.removeItem(KEY); } catch (e) {} },
    findReport(id) { return read().teacher.queue.find((r) => r.id === id); },
    saveReport(id, patch) {
      const s = read();
      const r = s.teacher.queue.find((x) => x.id === id);
      if (r) Object.assign(r, patch);
      write(s);
      return r;
    },
    toast(msg) {
      let el = document.querySelector(".toast");
      if (!el) { el = document.createElement("div"); el.className = "toast"; document.body.appendChild(el); }
      el.textContent = msg;
      el.classList.add("show");
      clearTimeout(el._t);
      el._t = setTimeout(() => el.classList.remove("show"), 2200);
    },
  };
})();
