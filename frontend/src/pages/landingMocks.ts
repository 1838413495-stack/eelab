/**
 * 首页的四个界面复刻（#33）：按真实三栏结构与字段命名画，不是贴图。
 *
 * 整块是示意画面，渲染处统一 aria-hidden，所以这里不写可聚焦元素（按钮一律用 span）、
 * 不用 main/aside 地标（会和页面自己的 main 撞出 landmark-main-is-top-level），
 * 也不写字面色值——色值走 var()，SVG 属性位不支持 var()，所以改成内联 style。
 * 波形网格用 pattern id，同一份画面在页面里出现两次，id 必须按实例参数化。
 */

export type LandingMockKey = "review" | "editor" | "rubric" | "progress";

const wave = (id: string) => `<svg viewBox="0 0 320 92">
<defs><pattern id="${id}" width="16" height="16" patternUnits="userSpaceOnUse">
<path d="M16 0H0V16" style="fill:none;stroke:var(--eelab-color-brand-primary);stroke-opacity:.13;stroke-width:1"/></pattern></defs>
<rect width="320" height="92" fill="url(#${id})"/>
<line x1="0" y1="46" x2="320" y2="46" style="stroke:var(--eelab-color-brand-primary);stroke-opacity:.28"/>
<path d="M0 46C10 12 22 12 32 46s22 34 32 0 22-34 32 0 22 34 32 0 22-34 32 0 22 34 32 0 22-34 32 0 22 34 32 0 22-34 32 0"
 style="fill:none;stroke:var(--eelab-color-brand-primary);stroke-width:2;stroke-linecap:round"/>
<text x="6" y="86" font-size="8" font-family="monospace" style="fill:var(--eelab-color-neutral-text-tertiary)">CH1 2V/div · TIME 1ms/div</text></svg>`;

const body: Record<LandingMockKey, (id: string) => string> = {
  review: (id) => `<div class="win">
  <div class="win-bar"><span class="wdots"><i></i><i></i><i></i></span>
    <span class="win-title">EELab · 批阅工作台</span>
    <span class="win-crumb">/ 电子信息实验课程 / 单级共射放大电路 / 张明</span>
    <span class="win-actions"><span class="tag tag-plain">v3 · 钉住版本</span><span class="tag">AI 已评 · 待确认</span></span></div>
  <div class="win-body pane3">
    <div class="pane pane-left">
      <div class="pane-h">AI 预评 · 证据</div>
      <div class="card card-ai">
        <div class="score-hero"><b>78</b><span>/ 100</span><em>建议总分</em></div>
        <div class="conf">
          <div class="conf-label"><span>整体置信度</span><span>71%</span></div>
          <div class="conf-bar"><i style="--w:71%"></i></div>
        </div>
        <p class="note-ai">仅供教师参考 · 非最终成绩</p>
      </div>
      <div class="card">
        <div class="pane-h">已核验证据</div>
        <ul class="uli">
          <li><span class="dot"></span><span>电路结构识别为<b>共射放大</b>，与任务要求一致</span></li>
          <li><span class="dot"></span><span>静态工作点 6 组数据<b>单位齐全</b></span></li>
          <li><span class="dot"></span><span>静态工作点实测与理论偏差 <b>1.9%</b></span></li>
        </ul>
      </div>
      <div class="card card-warn">
        <div class="pane-h">AI 疑点 · 待处置</div>
        <ul class="uli">
          <li><span class="dot dot-w"></span><span>波形截图信息不足，无法判断截止失真</span></li>
          <li><span class="dot dot-w"></span><span>增益实测 −47.5 与理论 −62.0 偏差 23.4%</span></li>
        </ul>
      </div>
    </div>

    <div class="pane pane-mid">
      <div class="pane-h">报告正文 <span class="tag tag-plain">单向定位高亮</span></div>
      <div class="doc" style="padding:0">
        <div class="doc-sec"><div class="doc-h">二、静态工作点测量</div>
          <p><span class="doc-hl">基极电流由电位器粗调后测得 Ib = 18.6 μA，集电极电流 Ic = 2.34 mA</span>，与仿真偏置一致。</p>
          <div class="doc-eq">V<sub>CE</sub> = V<sub>CC</sub> − I<sub>C</sub>(R<sub>C</sub> + R<sub>E</sub>) = 12 − 2.34 × 3.3 ≈ 4.28 V</div>
          <table class="doc-tbl"><thead><tr><th>测量项</th><th>理论</th><th>实测</th><th>偏差</th></tr></thead>
          <tbody><tr><td>V_C (V)</td><td>4.20</td><td>4.28</td><td>1.9%</td></tr>
          <tr><td>增益 A_v</td><td>−62.0</td><td class="hl">−47.5</td><td class="hl">23.4%</td></tr></tbody></table>
        </div>
        <div class="doc-sec"><div class="doc-h">三、仿真与波形</div>
          <div class="doc-wave">${wave(id)}</div>
          <p style="margin-top:6px">截图未含时基与幅度刻度，无法可靠判断是否出现截止失真。</p>
        </div>
      </div>
    </div>

    <div class="pane pane-right">
      <div class="pane-h">教师决定</div>
      <div class="seg"><span class="on">采用</span><span>修改</span><span>拒绝</span></div>
      <div style="margin-top:var(--eelab-space-3)">
        <div class="dim"><div class="dim-h"><b>原理掌握与方案设计</b><span class="ai">AI <em>21</em>/25</span></div>
          <div class="track" style="--w:84%"><i></i><b></b></div></div>
        <div class="dim"><div class="dim-h"><b>实验实施与数据完整性</b><span class="ai">AI <em>19</em>/25</span></div>
          <div class="track" style="--w:76%"><i></i><b></b></div></div>
        <div class="dim"><div class="dim-h"><b>结果分析与问题解决</b><span class="ai">AI <em>14</em>/20</span></div>
          <div class="track" style="--w:70%"><i></i><b></b></div>
          <div class="dim-alt"><span class="tag tag-warn">已修改 · 原建议 17</span></div></div>
        <div class="dim"><div class="dim-h"><b>报告规范与科学表达</b><span class="ai">AI <em>13</em>/15</span></div>
          <div class="track" style="--w:87%"><i></i><b></b></div></div>
        <div class="dim"><div class="dim-h"><b>综合应用与工程实践</b><span class="ai">AI <em>11</em>/15</span></div>
          <div class="track" style="--w:73%"><i></i><b></b></div></div>
      </div>
      <div class="gate">
        <ul>
          <li><span class="ok">✓</span>5 个维度已给分</li>
          <li><span class="ok">✓</span>2 个 AI 疑点已处置</li>
          <li><span class="no">!</span>偏离 AI 建议的理由待填</li>
        </ul>
        <span class="btn btn-primary gate-btn">确认并进入发布</span>
      </div>
    </div>
  </div>
</div>`,

  editor: () => `<div class="win">
  <div class="win-bar"><span class="wdots"><i></i><i></i><i></i></span>
    <span class="win-title">EELab · 报告编写</span><span class="win-crumb">/ 电子信息实验课程 / 组合逻辑设计</span>
    <span class="win-actions"><span class="tag tag-plain">草稿已自动保存</span><span class="tag tag-ok">章节 4/4</span></span></div>
  <div class="win-body ed">
    <div class="pane pane-left"><div class="pane-h">模板章节</div>
      <ul class="outline">
        <li>一、实验目的与原理</li><li class="on">二、电路设计与参数</li>
        <li>三、仿真与波形</li><li>四、数据分析与结论</li>
      </ul>
    </div>
    <div class="pane pane-mid">
      <div class="ed-tools">
        <span class="tbtn"><b>B</b>粗体</span><span class="tbtn"><i>I</i>斜体</span>
        <span class="sep"></span>
        <span class="tbtn">fx 公式</span><span class="tbtn">&lt;/&gt; 代码</span>
        <span class="tbtn">▦ 数据表格</span><span class="tbtn">⌇ 电路图</span><span class="tbtn">〜 波形截图</span>
        <span class="tbtn">排版检查</span>
      </div>
      <div class="doc" style="padding:var(--eelab-space-4) var(--eelab-space-5)">
        <div class="doc-sec"><div class="doc-h">二、电路设计与参数</div>
          <p>采用 74LS138 译码器配合两片 74LS20 实现三变量判偶功能，输入使能端接地固定。</p>
          <div class="doc-eq">F = A ⊕ B ⊕ C = Σm(1, 2, 4, 7)</div>
          <table class="doc-tbl"><thead><tr><th>引脚</th><th>连接</th><th>实测电平</th></tr></thead>
          <tbody><tr><td>Y0</td><td>LED1</td><td>0.28 V</td></tr><tr><td>Y3</td><td>LED4</td><td>3.61 V</td></tr></tbody></table>
        </div>
      </div>
    </div>
    <div class="pane pane-right"><div class="pane-h">规范检查</div>
      <ul class="checks">
        <li><span class="ok">✓</span>必填章节完整</li>
        <li><span class="ok">✓</span>表格单位齐全</li>
        <li><span class="ok">✓</span>公式渲染正常</li>
        <li><span class="warn">!</span>波形图缺少刻度说明</li>
        <li><span class="warn">!</span>结论章节字数偏少</li>
      </ul>
      <p class="note-ai">单位、必填项与排版由编辑器统一约束</p>
    </div>
  </div>
</div>`,

  rubric: () => `<div class="win">
  <div class="win-bar"><span class="wdots"><i></i><i></i><i></i></span>
    <span class="win-title">EELab · 动态量规设计器</span><span class="win-crumb">/ 单级共射放大电路</span>
    <span class="win-actions"><span class="tag">权重合计 100%</span></span></div>
  <div class="win-body" style="grid-template-columns:1fr;padding:var(--eelab-space-5)">
    <div class="pane-h" style="margin-bottom:var(--eelab-space-3)">评价维度与权重</div>
    <div class="rg-row"><span class="rg-name">原理掌握与方案设计<br><span class="rg-sub">3 个检查项 · 含基线偏置计算</span></span>
      <span class="rg-w"><span class="bar"><i style="--w:83%"></i></span><em>25%</em></span><span class="rg-sub">25 分</span></div>
    <div class="rg-row"><span class="rg-name">实验实施与数据完整性<br><span class="rg-sub">5 个检查项 · 单位与重复测量</span></span>
      <span class="rg-w"><span class="bar"><i style="--w:83%"></i></span><em>25%</em></span><span class="rg-sub">25 分</span></div>
    <div class="rg-row"><span class="rg-name">结果分析与问题解决<br><span class="rg-sub">4 个检查项 · 误差归因</span></span>
      <span class="rg-w"><span class="bar"><i style="--w:66%"></i></span><em>20%</em></span><span class="rg-sub">20 分</span></div>
    <div class="rg-row"><span class="rg-name">综合应用与工程实践<br><span class="rg-sub">3 个检查项 · 方案合理性</span></span>
      <span class="rg-w"><span class="bar"><i style="--w:50%"></i></span><em>15%</em></span><span class="rg-sub">15 分</span></div>
    <div class="rg-row"><span class="rg-name">报告规范与科学表达<br><span class="rg-sub">4 个检查项 · 图表编号</span></span>
      <span class="rg-w"><span class="bar"><i style="--w:50%"></i></span><em>15%</em></span><span class="rg-sub">15 分</span></div>
    <p class="note-ai" style="margin-top:var(--eelab-space-4)">每个实验独立成规；不以单一参考电路或固定计算结果作为唯一评价依据</p>
  </div>
</div>`,

  progress: () => `<div class="win">
  <div class="win-bar"><span class="wdots"><i></i><i></i><i></i></span>
    <span class="win-title">EELab · 提交与评阅进度</span><span class="win-crumb">/ 电子信息实验课程 / 3 班</span></div>
  <div class="win-body" style="grid-template-columns:1fr;grid-template-rows:auto minmax(0,1fr)">
    <div style="display:grid;grid-template-columns:repeat(3,1fr);gap:var(--eelab-space-3);padding:var(--eelab-space-4) var(--eelab-space-5) 0">
      <div class="card"><div class="num">42</div><div class="num-label">在册 · 已提交 38</div></div>
      <div class="card"><div class="num">31</div><div class="num-label">AI 已评 · 待教师确认</div></div>
      <div class="card"><div class="num">4</div><div class="num-label">解析异常 · 待处置</div></div>
    </div>
    <div style="padding:var(--eelab-space-4) var(--eelab-space-5) var(--eelab-space-5);display:flex;flex-direction:column">
      <table class="tbl"><thead><tr><th>学生</th><th>版本</th><th>状态</th><th>评阅进度</th></tr></thead>
      <tbody>
        <tr><td><b>张明</b></td><td>v3</td><td><span class="tag">待确认</span></td>
          <td><span class="pbar"><i style="width:80%"></i></span>4/5 维度</td></tr>
        <tr><td><b>李思远</b></td><td>v1</td><td><span class="tag tag-ok">已确认</span></td>
          <td><span class="pbar"><i style="width:100%"></i></span>已发布</td></tr>
        <tr><td><b>王雨琪</b></td><td>v2</td><td><span class="tag tag-warn">疑点聚焦</span></td>
          <td><span class="pbar"><i style="width:40%"></i></span>2/5 维度</td></tr>
        <tr><td><b>陈晨</b></td><td>—</td><td><span class="tag tag-plain">解析失败</span></td>
          <td><span class="pbar"><i style="width:8%"></i></span>待处置</td></tr>
        <tr><td><b>刘洋</b></td><td>v2</td><td><span class="tag">待确认</span></td>
          <td><span class="pbar"><i style="width:60%"></i></span>3/5 维度</td></tr>
        <tr><td><b>赵小雨</b></td><td>v4</td><td><span class="tag tag-warn">疑点聚焦</span></td>
          <td><span class="pbar"><i style="width:80%"></i></span>4/5 维度</td></tr>
        <tr><td><b>孙浩然</b></td><td>v1</td><td><span class="tag tag-ok">已确认</span></td>
          <td><span class="pbar"><i style="width:100%"></i></span>已发布</td></tr>
      </tbody></table>
      <div class="flowline" style="margin-top:auto">
        <span class="node done"><i>✓</i>提交</span><span class="link done"></span>
        <span class="node done"><i>✓</i>解析</span><span class="link done"></span>
        <span class="node cur"><i>3</i>AI 评阅</span><span class="link"></span>
        <span class="node"><i>4</i>教师确认</span><span class="link"></span>
        <span class="node"><i>5</i>成绩发布</span>
      </div>
    </div>
  </div>
</div>`,
};

/** 同 key 可能注入多次（hero 与产品能力段各一份 review/editor…），id 需按实例唯一。 */
export function landingMock(key: LandingMockKey, uid: string): string {
  return body[key](uid);
}
