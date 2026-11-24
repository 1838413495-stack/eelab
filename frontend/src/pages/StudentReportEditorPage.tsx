import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { EditorContent, useEditor } from "@tiptap/react";
import { Alert, App, Button, Card, Skeleton, Space, Typography } from "antd";
import { Link, useNavigate, useParams } from "react-router-dom";
import { fetchExperimentDetail, fetchExperimentTemplate } from "@/api/modules/experiments";
import type { TemplateSectionRead } from "@/api/modules/experiments";
import {
  canEditReport,
  fetchReportDetail,
  REPORT_STATUS_LABEL,
  REPORT_STATUS_TONE,
} from "@/api/modules/reports";
import type { DraftOut, ReportContent, ReportDetailOut } from "@/api/modules/reports";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { REPORT_EDITOR_EXTENSIONS } from "@/features/editor/extensions";
import { BlockNumbersContext } from "@/features/editor/blockNumbersContext";
import { contentFromDoc, docFromContent, sectionsFromDoc } from "@/features/editor/serialize";
import { blockNumbers, requiredProgress, toSectionModel, type SectionModel } from "@/features/reportContent";
import {
  auxChecks,
  partitionChecks,
  readCheckIgnores,
  withCheckIgnores,
  type AuxCheck,
  type CheckIgnore,
} from "@/features/checks";
import { useSession } from "@/stores/session";
import { formatDue } from "@/features/studentTasks";
import {
  autosaveText,
  readDraftBuffer,
  useDraftAutosave,
  type AutosaveState,
} from "@/hooks/useDraftAutosave";
import "@/features/editor/editor.css";

/**
 * #22 结构化报告编辑器（撰写视图）。
 *
 * 三栏是 #34 的信息架构（216px 大纲 / 自适应正文 / 316px 必要项），桌面-only：
 * 实验报告的正文宽度按 A4 排版走，窄栏只会让表格与代码换成一团。
 * 保存闭环按 #34 第 4 节：输入防抖 2 s 自动存草稿、429 按 Retry-After 退避、卸载补存；
 * 提交与版本回滚仍在报告页，避免在同一屏里放两套状态机。
 */

function Outline({
  models,
  activeKey,
  onLocate,
  onAddSection,
  editable,
}: {
  models: SectionModel[];
  activeKey: string;
  onLocate: (key: string) => void;
  onAddSection: () => void;
  editable: boolean;
}) {
  return (
    <Space orientation="vertical" size={4}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        章节大纲
      </Typography.Text>
      {models.map((model) => (
        <button
          className={`eelab-editor-outline-item${model.key === activeKey ? " is-active" : ""}`}
          key={model.key}
          type="button"
          onClick={() => onLocate(model.key)}
        >
          <span>{model.title}</span>
          <span className="eelab-editor-outline-tag">
            {model.locked ? "模板章节" : "补充章节"}
            {model.blocks.length > 0 ? ` · ${model.blocks.length} 块` : ""}
          </span>
        </button>
      ))}
      {models.length === 0 ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          生效模板还没有章节。
        </Typography.Text>
      ) : null}
      {editable ? (
        <Button className="eelab-editor-add-section" size="small" onClick={onAddSection}>
          + 添加补充章节
        </Button>
      ) : null}
    </Space>
  );
}

function RequiredPanel({
  models,
  onLocate,
}: {
  models: SectionModel[];
  onLocate: (key: string) => void;
}) {
  const progress = requiredProgress(models);
  return (
    <Space orientation="vertical" size={8}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        必要项 {progress.done}/{progress.total}
      </Typography.Text>
      {progress.total === 0 ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          生效模板没有标必要项，提交前请自行核对内容完整。
        </Typography.Text>
      ) : null}
      {progress.missing.map((item) => (
        <div className="eelab-editor-missing" key={item.key}>
          <Typography.Text style={{ fontSize: 12 }}>{item.title}</Typography.Text>
          <Typography.Text type="warning" style={{ fontSize: 12 }}>
            {item.hint}
          </Typography.Text>
          <Button size="small" type="link" onClick={() => onLocate(item.key)}>
            定位过去
          </Button>
        </div>
      ))}
      {progress.total > 0 && progress.missing.length === 0 ? (
        <Typography.Text type="success" style={{ fontSize: 12 }}>
          必要项都已填写，可回报告页提交。
        </Typography.Text>
      ) : null}
    </Space>
  );
}

function ignoreTime(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? iso
    : date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

/** 辅助检查 · 建议（#24）：不拦截提交；忽略留时间记录，随提交保存。 */
function AuxCheckPanel({
  open,
  ignored,
  editable,
  onLocate,
  onIgnore,
  onRestore,
}: {
  open: AuxCheck[];
  ignored: { check: AuxCheck; ignore: CheckIgnore }[];
  editable: boolean;
  onLocate: (check: AuxCheck) => void;
  onIgnore: (check: AuxCheck) => void;
  onRestore: (id: string) => void;
}) {
  return (
    <Space orientation="vertical" size={8}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        辅助检查 · 建议 {open.length} 条
      </Typography.Text>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        规范性建议，不拦截提交；忽略会留记录。
      </Typography.Text>
      {open.length === 0 && ignored.length === 0 ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          没有需要处理的建议。
        </Typography.Text>
      ) : null}
      {open.map((check) => (
        <div className="eelab-editor-missing" key={check.id}>
          <StatusTag tone="neutral">{check.kind}</StatusTag>
          <Typography.Text style={{ fontSize: 12 }}>{check.label}</Typography.Text>
          {editable ? (
            <Space size={4}>
              <Button size="small" type="link" onClick={() => onLocate(check)}>
                定位
              </Button>
              <Button size="small" type="link" onClick={() => onIgnore(check)}>
                忽略
              </Button>
            </Space>
          ) : null}
        </div>
      ))}
      {ignored.map(({ check, ignore }) => (
        <div className="eelab-editor-missing" key={check.id}>
          <StatusTag tone="neutral">{check.kind}</StatusTag>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {check.label}
          </Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            已忽略 · {ignoreTime(ignore.ignored_at)} · 随提交记录
          </Typography.Text>
          {editable ? (
            <Button size="small" type="link" onClick={() => onRestore(check.id)}>
              恢复
            </Button>
          ) : null}
        </div>
      ))}
    </Space>
  );
}

function AutosaveIndicator({ state, onRetry }: { state: AutosaveState; onRetry: () => void }) {
  const tone =
    state.kind === "error" ? "danger" : state.kind === "saved" ? "success" : "secondary";
  return (
    <Space size={4}>
      <Typography.Text type={tone} style={{ fontSize: 12 }}>
        {autosaveText(state)}
      </Typography.Text>
      {state.kind === "error" ? (
        <Button size="small" type="link" onClick={onRetry}>
          重试保存
        </Button>
      ) : null}
    </Space>
  );
}

function EditorPane({
  report,
  sections,
  templateVersion,
  note,
}: {
  report: ReportDetailOut;
  sections: TemplateSectionRead[];
  templateVersion: number;
  note: string | null;
}) {
  const editable = canEditReport(report.status);
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const { message } = App.useApp();
  // 刷新前写进 sessionStorage 的正文优先于服务端详情：它一定更新，且是学生刚写的那份。
  const [restored] = useState(() => (editable ? readDraftBuffer(report.id) : null));
  const startContent = restored?.content ?? report.content;
  // 初值走线格式口径，之后每笔事务重新派生：大纲与门槛读的是同一份模型，不各算各的。
  const [models, setModels] = useState<SectionModel[]>(() => toSectionModel(startContent, sections));
  const [activeKey, setActiveKey] = useState<string>(models[0]?.key ?? "");
  const identity = useSession((state) => state.identity);
  // 忽略记录随正文保存（#24）：初值从草稿/详情读，编辑与忽略/恢复都合并进同一份正文。
  const [ignores, setIgnores] = useState<CheckIgnore[]>(() => readCheckIgnores(startContent));
  const ignoresRef = useRef(ignores);
  useEffect(() => {
    ignoresRef.current = ignores;
  }, [ignores]);
  const checks = useMemo(() => auxChecks(models), [models]);
  const { open, ignored } = useMemo(() => partitionChecks(checks, ignores), [checks, ignores]);

  // 保存成功就把详情缓存对齐到服务端结果：返回报告页时不必等一次重取才看到新正文。
  const onSaved = useCallback(
    (draft: DraftOut, content: ReportContent) => {
      queryClient.setQueryData<ReportDetailOut>(["reports", "detail", report.id], (prev) =>
        prev
          ? {
              ...prev,
              content,
              status: draft.status,
              latest_version: draft.version,
              updated_at: draft.saved_at,
            }
          : prev,
      );
    },
    [queryClient, report.id],
  );
  const autosave = useDraftAutosave({
    reportId: report.id,
    enabled: editable,
    initialSavedAt: report.updated_at,
    restoredContent: restored?.content ?? null,
    onSaved,
  });
  const scheduleSave = autosave.schedule;

  const editor = useEditor(
    {
      extensions: REPORT_EDITOR_EXTENSIONS,
      content: docFromContent(startContent, sections),
      editable,
      editorProps: { attributes: { "aria-label": "报告正文" } },
      onUpdate: ({ editor: instance }) => {
        const json = instance.getJSON();
        setModels(sectionsFromDoc(json));
        // 块增删改全都落成事务，所以保存入口只有这一处，与 UI 的编辑动作一一对应。
        // 忽略记录合并进同一份正文，编辑不会把已忽略的记录冲掉。
        scheduleSave(withCheckIgnores(contentFromDoc(json), ignoresRef.current));
      },
    },
    [report.id, report.status],
  );

  // 编号是渲染期派生的（#35 第 4 节）：删掉别的块并不会让本块的节点变化，
  // 所以号数在页面算一次，再由 context 递给 NodeView，而不是每个块自己遍历 doc。
  const numbers = useMemo(() => blockNumbers(models), [models]);

  const locate = (key: string) => {
    setActiveKey(key);
    // 定位不只是移动选区：链上带 focus，点完大纲就能接着敲，不用二次点击正文。
    editor?.chain().focusSection(key).focus().run();
  };

  const locateBlock = (check: AuxCheck) => {
    setActiveKey(check.section_key);
    editor?.chain().focusBlock(check.block_id).focus().run();
  };

  // 忽略/恢复也是一次正文变更：合并记录后立即走自动保存，与编辑同一道闸。
  const persistIgnores = (next: CheckIgnore[]) => {
    setIgnores(next);
    const json = editor?.getJSON();
    if (json) scheduleSave(withCheckIgnores(contentFromDoc(json), next));
  };
  const ignoreCheck = (check: AuxCheck) => {
    if (!identity) return;
    persistIgnores([
      ...ignores,
      { id: check.id, ignored_at: new Date().toISOString(), actor: { user_id: identity.user_id, name: identity.name } },
    ]);
  };
  const restoreCheck = (id: string) => persistIgnores(ignores.filter((item) => item.id !== id));

  const goSubmit = async () => {
    const saved = await autosave.flush();
    if (!saved) {
      message.warning("还有改动没保存成功，请先按提示重试，再前往提交。");
      return;
    }
    navigate(`/student/reports/${report.id}`);
  };

  return (
    <>
      <PageHeader
        title={report.title}
        status={
          <StatusTag tone={REPORT_STATUS_TONE[report.status]}>
            {REPORT_STATUS_LABEL[report.status]}
          </StatusTag>
        }
        description={note ?? undefined}
        extra={
          <Space size={12} wrap>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              模板 v{templateVersion}
            </Typography.Text>
            <AutosaveIndicator state={autosave.state} onRetry={() => void autosave.flush()} />
            <Link to={`/student/reports/${report.id}`}>
              <Button size="small" type="link">
                报告页
              </Button>
            </Link>
          </Space>
        }
      />
      <Card className="eelab-panel">
        {!editable ? (
          <Alert
            type="info"
            showIcon
            title="当前状态只能查看，不能撰写"
            description={
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {REPORT_STATUS_LABEL[report.status]}
                ——只有草稿、退回修改与已撤回可以改；改完回报告页提交。
              </Typography.Text>
            }
            style={{ marginBottom: 16 }}
          />
        ) : null}
        {restored ? (
          <Alert
            type="warning"
            showIcon
            title="已恢复上次未保存的改动"
            description={
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                这些内容还没存进草稿，正在重新自动保存；存成功前请不要关闭页面。
              </Typography.Text>
            }
            style={{ marginBottom: 16 }}
          />
        ) : null}
        <div className="eelab-editor-shell">
          <aside className="eelab-editor-side eelab-editor-outline-col" aria-label="章节大纲">
            <Outline
              editable={editable}
              activeKey={activeKey}
              models={models}
              onAddSection={() => editor?.commands.addFreeSection()}
              onLocate={locate}
            />
          </aside>
          <div className="eelab-editor-main">
            <BlockNumbersContext.Provider value={numbers}>
              <EditorContent editor={editor} />
            </BlockNumbersContext.Provider>
          </div>
          <aside className="eelab-editor-side eelab-editor-check-col" aria-label="必要项与辅助检查">
            <RequiredPanel models={models} onLocate={locate} />
            <AuxCheckPanel
              editable={editable}
              ignored={ignored}
              open={open}
              onIgnore={ignoreCheck}
              onLocate={locateBlock}
              onRestore={restoreCheck}
            />
          </aside>
        </div>
        <Space size={12} wrap style={{ marginTop: 12 }}>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            停止输入 2 秒后自动保存草稿，上传与块改动同样触发；提交与版本回滚在报告页进行。
          </Typography.Text>
          {editable ? (
            <Button size="small" type="primary" loading={autosave.state.kind === "saving"} onClick={goSubmit}>
              保存并前往提交
            </Button>
          ) : null}
        </Space>
      </Card>
    </>
  );
}

export default function StudentReportEditorPage() {
  const { reportId } = useParams();
  const id = Number(reportId);
  const validId = Number.isInteger(id) && id > 0;

  const detail = useQuery({
    queryKey: ["reports", "detail", id],
    queryFn: ({ signal }) => fetchReportDetail(id, signal),
    enabled: validId,
  });
  const experimentId = detail.data?.experiment_id;
  const template = useQuery({
    queryKey: ["experiments", "template", experimentId],
    queryFn: ({ signal }) => fetchExperimentTemplate(experimentId!, signal),
    enabled: experimentId != null,
  });
  // 页头要交代这是哪一次实验；报告详情只有标题，名称与截止来自实验本身。
  const experiment = useQuery({
    queryKey: ["experiments", "detail", experimentId],
    queryFn: ({ signal }) => fetchExperimentDetail(experimentId!, signal),
    enabled: experimentId != null,
  });

  if (!validId) {
    return (
      <>
        <PageHeader title="撰写实验报告" />
        <Card className="eelab-panel">
          <Typography.Text type="secondary">报告编号无效，请从任务列表进入。</Typography.Text>
        </Card>
      </>
    );
  }

  if (detail.isPending || template.isPending) {
    return (
      <>
        <PageHeader title="撰写实验报告" />
        <Card className="eelab-panel">
          <Skeleton active paragraph={{ rows: 6 }} />
        </Card>
      </>
    );
  }

  if (detail.isError || template.isError) {
    return (
      <>
        <PageHeader title="撰写实验报告" />
        <Space orientation="vertical" size={16} style={{ width: "100%" }}>
          <RequestState query={detail}>{() => null}</RequestState>
          <RequestState query={template}>{() => null}</RequestState>
          <Link to="/student">
            <Button size="small">返回任务列表</Button>
          </Link>
        </Space>
      </>
    );
  }

  // 模板决定章节与门槛：拿不到模板时编辑器没有形状可渲染，不给一个空壳。
  if (!detail.data || !template.data) return null;

  return (
    <EditorPane
      report={detail.data}
      sections={template.data.sections}
      templateVersion={template.data.version}
      note={
        experiment.data
          ? `${experiment.data.title} · 截止 ${formatDue(experiment.data.due_at).date}`
          : null
      }
    />
  );
}
