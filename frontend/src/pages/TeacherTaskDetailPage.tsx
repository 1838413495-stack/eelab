import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  App,
  Button,
  Card,
  Checkbox,
  Descriptions,
  Empty,
  Input,
  Modal,
  Popconfirm,
  Select,
  Space,
  Spin,
  Table,
  Tooltip,
  Typography,
} from "antd";
import { ArrowDownOutlined, ArrowUpOutlined, DeleteOutlined, PlusOutlined } from "@ant-design/icons";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/envelope";
import {
  addExperimentMaterial,
  deleteExperimentMaterial,
  EXPERIMENT_STATUS_LABEL,
  EXPERIMENT_STATUS_TONE,
  fetchExperimentDetail,
  listExperimentMaterials,
  publishExperiment,
  updateExperiment,
  updateExperimentTemplate,
  MATERIAL_KIND_LABEL,
  SECTION_ANSWER_TYPES,
  SECTION_ANSWER_TYPE_LABEL,
} from "@/api/modules/experiments";
import type { CreateMaterialRequest, SectionAnswerType, TemplateSectionRead } from "@/api/modules/experiments";
import {
  confirmTaskDraft,
  getTaskDraft,
  updateTaskDraft,
} from "@/api/modules/taskDrafts";
import type { TaskDraftFieldRead, TaskFieldKind, TaskFieldStatus } from "@/api/modules/taskDrafts";
import { listAllClasses } from "@/api/modules/teaching";
import { uploadReportFile } from "@/api/modules/files";
import {
  confirmGate,
  orderedFields,
  publishBlocker,
  TASK_FIELD_LABEL,
  validateTemplateSections,
} from "@/features/taskDraft";
import type { SectionIssue } from "@/features/taskDraft";
import { formatDate } from "@/features/datetime";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import TaskFieldReviewCard from "@/components/TaskFieldReviewCard";

function newIdempotencyKey(): string {
  return globalThis.crypto?.randomUUID?.().replace(/-/g, "") ?? `${Date.now()}-${Math.random()}`;
}

/** 教师改字段时把已有证据回传（丢 id、bbox 归一），避免保存草案清空 AI 证据。 */
function keepEvidences(field: TaskDraftFieldRead) {
  return field.evidences.map((item) => ({
    material_id: item.material_id,
    file_id: item.file_id,
    block_id: item.block_id,
    page: item.page,
    section_path: item.section_path,
    start_offset: item.start_offset,
    end_offset: item.end_offset,
    bbox: item.bbox
      ? { x: item.bbox.x, y: item.bbox.y, w: item.bbox.w, h: item.bbox.h }
      : null,
    excerpt: item.excerpt,
    confidence: item.confidence,
  }));
}

/**
 * #26 任务与模板详情：一条真实审核动线——上传材料 → 六字段审核修订 → 编辑报告模板 →
 * 确认草案（未决字段闸门）→ 选教学班下发（模板未确认则禁用）。
 * 「AI 生成草案」按 issue 决策禁用：后端要求客户端提交 ParsedMaterialDocument[]，平台无材料解析入口（依赖 #11）。
 */
export default function TeacherTaskDetailPage() {
  const { experimentId: rawId } = useParams();
  const experimentId = Number(rawId);
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();
  const [editedKinds, setEditedKinds] = useState<Set<TaskFieldKind>>(new Set());
  const [editingField, setEditingField] = useState<TaskDraftFieldRead | null>(null);
  const [draftField, setDraftField] = useState<{ status: TaskFieldStatus; content: string; reason: string }>({
    status: "PRESENT",
    content: "",
    reason: "",
  });
  const [sections, setSections] = useState<TemplateSectionRead[] | null>(null);
  const [sectionIssues, setSectionIssues] = useState<SectionIssue[]>([]);
  const [publishOpen, setPublishOpen] = useState(false);
  const [selectedClassIds, setSelectedClassIds] = useState<number[]>([]);
  const [pendingMaterialFile, setPendingMaterialFile] = useState<{ name: string; file_id: number } | null>(null);
  const [materialKind, setMaterialKind] = useState<CreateMaterialRequest["kind"]>("GUIDE");

  const detail = useQuery({
    queryKey: ["experiments", "manage", "detail", experimentId],
    queryFn: ({ signal }) => fetchExperimentDetail(experimentId, signal),
    enabled: Number.isFinite(experimentId),
  });

  const materials = useQuery({
    queryKey: ["experiments", "manage", "materials", experimentId],
    queryFn: ({ signal }) => listExperimentMaterials(experimentId, { page: 1, page_size: 100 }, signal),
    enabled: Number.isFinite(experimentId),
  });

  const draft = useQuery({
    queryKey: ["experiments", "manage", "draft", experimentId],
    queryFn: ({ signal }) => getTaskDraft(experimentId, { signal }),
    enabled: Number.isFinite(experimentId),
    // 404 DRAFT_NOT_FOUND 是「还没生成草案」的正常空态，不作错误重试。
    retry: (count, error) => !(error instanceof ApiError && error.code === "EXPERIMENT_DRAFT_NOT_FOUND") && count < 2,
  });

  const classes = useQuery({
    queryKey: ["teaching", "classes", detail.data?.course_id ?? "all"],
    queryFn: ({ signal }) => listAllClasses(detail.data?.course_id, { signal }),
    enabled: detail.data != null,
  });

  const draftData = draft.data;
  const isDraftMissing = draft.error instanceof ApiError && draft.error.code === "EXPERIMENT_DRAFT_NOT_FOUND";
  const gate = draftData ? confirmGate(draftData) : null;
  const locked = draftData?.status === "CONFIRMED";
  const blocker = detail.data?.status === "PUBLISHED" ? null : publishBlocker(draftData ?? null);

  // 模板编辑初值：草案关联的模板（若已保存）；一旦本地开始编辑就用 sections。
  const templateSource = draftData?.template ?? null;
  const effectiveSections = sections ?? templateSource?.sections ?? [];
  const templateName = templateSource?.name ?? `${detail.data?.title ?? "实验"} 报告模板`;
  const templateInstructions = templateSource?.instructions ?? null;

  const invalidate = () =>
    queryClient.invalidateQueries({ queryKey: ["experiments", "manage", "draft", experimentId] });

  const saveField = useMutation({
    mutationFn: (input: { kind: TaskFieldKind; status: TaskFieldStatus; content: string; reason: string }) => {
      if (!draftData) throw new Error("草案不存在");
      const merged = orderedFields(draftData.fields).map((field) =>
        field.field_kind === input.kind
          ? { ...field, status: input.status, content: input.content || null, uncertainty_reason: input.reason || null }
          : field,
      );
      return updateTaskDraft(experimentId, {
        title: draftData.title,
        summary: draftData.summary,
        fields: merged.map((field) => ({
          field_kind: field.field_kind,
          status: field.status,
          content: field.content,
          confidence: field.confidence,
          uncertainty_reason: field.uncertainty_reason,
          evidences: keepEvidences(field),
        })),
      });
    },
    onSuccess: async (_result, input) => {
      setEditedKinds((prev) => new Set(prev).add(input.kind));
      setEditingField(null);
      message.success("字段已修订并保存");
      await invalidate();
    },
    onError: (error: Error) => message.error(error.message || "保存失败"),
  });

  const doConfirm = useMutation({
    mutationFn: (allowUnresolved: boolean) => confirmTaskDraft(experimentId, { allowUnresolved }),
    onSuccess: async () => {
      message.success("草案已确认，模板已固化为生效版本");
      setEditedKinds(new Set());
      await Promise.all([
        invalidate(),
        queryClient.invalidateQueries({ queryKey: ["experiments", "manage", "detail", experimentId] }),
      ]);
    },
    onError: (error: Error) => message.error(error.message || "确认失败"),
  });

  const saveTemplate = useMutation({
    mutationFn: (payload: { name: string; instructions: string | null; sections: typeof effectiveSections }) =>
      updateExperimentTemplate(experimentId, {
        name: payload.name,
        instructions: payload.instructions,
        sections: payload.sections.map((section, index) => ({
          key: section.key,
          title: section.title,
          guidance: section.guidance,
          answer_type: section.answer_type,
          required: section.required,
          sort_order: section.sort_order ?? index + 1,
        })),
      }),
    onSuccess: async () => {
      setSections(null);
      setSectionIssues([]);
      message.success("模板已保存为草稿版本");
      await invalidate();
    },
    onError: (error: Error) => message.error(error.message || "保存模板失败"),
  });

  const doPublish = useMutation({
    mutationFn: (classIds: number[]) =>
      publishExperiment(experimentId, { class_ids: classIds }, { idempotencyKey: newIdempotencyKey() }),
    onSuccess: async (experiment) => {
      message.success(`已下发到 ${experiment.class_ids.length} 个教学班`);
      setPublishOpen(false);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["experiments", "manage", "detail", experimentId] }),
        queryClient.invalidateQueries({ queryKey: ["experiments", "manage"] }),
      ]);
    },
    onError: (error: Error) => message.error(error.message || "下发失败"),
  });

  const attachMaterial = useMutation({
    mutationFn: async () => {
      if (!pendingMaterialFile) throw new Error("先选择文件");
      return addExperimentMaterial(experimentId, {
        kind: materialKind,
        title: pendingMaterialFile.name,
        file_id: pendingMaterialFile.file_id,
        sort_order: (materials.data?.total ?? 0) + 1,
      });
    },
    onSuccess: async () => {
      message.success("材料已挂到实验");
      setPendingMaterialFile(null);
      await queryClient.invalidateQueries({ queryKey: ["experiments", "manage", "materials", experimentId] });
    },
    onError: (error: Error) => message.error(error.message || "挂载材料失败"),
  });

  const removeMaterial = useMutation({
    mutationFn: (materialId: number) => deleteExperimentMaterial(experimentId, materialId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["experiments", "manage", "materials", experimentId] });
    },
  });

  const patchInfo = useMutation({
    mutationFn: (body: Parameters<typeof updateExperiment>[1]) => updateExperiment(experimentId, body),
    onSuccess: async () => {
      message.success("基本信息已更新");
      await queryClient.invalidateQueries({ queryKey: ["experiments", "manage", "detail", experimentId] });
    },
  });

  const editInfo = () => {
    let title = detail.data?.title ?? "";
    let due = detail.data?.due_at ?? "";
    modal.confirm({
      title: "编辑基本信息",
      icon: null,
      content: (
        <Space orientation="vertical" style={{ width: "100%" }}>
          <Input defaultValue={title} onChange={(e) => (title = e.target.value)} placeholder="实验标题" />
          <Input
            defaultValue={due}
            onChange={(e) => (due = e.target.value)}
            placeholder="截止时间 ISO，如 2026-12-01T23:59:59Z，留空不修改"
          />
        </Space>
      ),
      onOk: () => {
        patchInfo.mutate({ title, due_at: due || detail.data?.due_at || null });
        return true;
      },
    });
  };

  const openFieldEditor = (field: TaskDraftFieldRead) => {
    setEditingField(field);
    setDraftField({
      status: field.status,
      content: field.content ?? "",
      reason: field.uncertainty_reason ?? "",
    });
  };

  const runConfirm = () => {
    if (!gate) return;
    if (gate.state === "uncertain") {
      modal.confirm({
        title: "存在未处理的字段",
        icon: null,
        width: 460,
        content: (
          <Space orientation="vertical" style={{ width: "100%" }}>
            <Typography.Text>以下字段仍为缺失或存疑：</Typography.Text>
            <ul style={{ margin: 0, paddingLeft: 20 }}>
              {gate.unresolved.map((kind) => (
                <li key={kind}>{TASK_FIELD_LABEL[kind]}</li>
              ))}
            </ul>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              可「修订后再确认」逐条补全，或显式允许未决直接确认（下发后仍可在模板中补）。
            </Typography.Text>
          </Space>
        ),
        okText: "显式允许未决并确认",
        cancelText: "修订后再确认",
        onOk: () => doConfirm.mutate(true),
        // 「修订后再确认」不关闭闸门，让教师回到卡片逐条修订。
        closable: true,
      });
      return;
    }
    modal.confirm({
      title: "确认任务理解草案？",
      content: "确认草案会同时固化关联的报告模板为生效版本，之后学生按此模板提交。",
      okText: "确认",
      cancelText: "取消",
      onOk: () => doConfirm.mutate(false),
    });
  };

  const saveTemplateSections = () => {
    const issues = validateTemplateSections(
      effectiveSections.map((section) => ({
        key: section.key,
        title: section.title,
        guidance: section.guidance,
        answer_type: section.answer_type,
        required: section.required,
        sort_order: section.sort_order,
      })),
    );
    setSectionIssues(issues);
    if (issues.length) {
      message.warning(`模板有 ${issues.length} 处问题待修正`);
      return;
    }
    saveTemplate.mutate({ name: templateName, instructions: templateInstructions, sections: effectiveSections });
  };

  const patchSection = (index: number, next: Partial<TemplateSectionRead>) => {
    setSections((prev) => {
      const base = prev ?? effectiveSections.map((section, i) => ({ ...section, sort_order: section.sort_order ?? i + 1 }));
      return base.map((section, i) => (i === index ? { ...section, ...next } : section));
    });
  };

  const moveSection = (index: number, delta: number) => {
    setSections((prev) => {
      const base = [...(prev ?? effectiveSections)];
      const target = index + delta;
      if (target < 0 || target >= base.length) return base;
      [base[index], base[target]] = [base[target], base[index]];
      return base.map((section, i) => ({ ...section, sort_order: i + 1 }));
    });
  };

  const addSection = () => {
    setSections((prev) => {
      const base = prev ?? effectiveSections;
      const order = base.length + 1;
      return [...base, { id: -(Date.now() % 100000), key: `section_${order}`, title: "新章节", guidance: null, answer_type: "TEXT", required: false, sort_order: order }];
    });
  };

  const uploadMaterial = async (file: File) => {
    const uploaded = await uploadReportFile("attachment", file);
    setPendingMaterialFile({ name: file.name, file_id: uploaded.file_id });
    message.success(`已上传，填写类型后挂到实验：${file.name}`);
  };

  if (!Number.isFinite(experimentId)) {
    return (
      <>
        <PageHeader title="任务与模板" />
        <Card className="eelab-panel">
          <Empty description="实验编号无效" />
        </Card>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title={detail.data?.title ?? "任务详情"}
        status={
          detail.data ? (
            <StatusTag tone={EXPERIMENT_STATUS_TONE[detail.data.status === "PUBLISHED" ? "PUBLISHED" : "DRAFT"]}>
              {EXPERIMENT_STATUS_LABEL[detail.data.status === "PUBLISHED" ? "PUBLISHED" : "DRAFT"]}
            </StatusTag>
          ) : null
        }
        extra={
          <Space>
            <Button size="small" onClick={() => navigate("/teacher/tasks")}>
              返回
            </Button>
            <Button onClick={editInfo} disabled={!detail.data}>
              编辑信息
            </Button>
            <Tooltip title={locked ? undefined : "先确认任务理解草案"}>
              <Button type="primary" disabled={!locked || doConfirm.isPending} onClick={() => setPublishOpen(true)}>
                下发
              </Button>
            </Tooltip>
          </Space>
        }
      />
      <Space orientation="vertical" size={16} style={{ width: "100%" }}>
        <Card className="eelab-panel">
          {detail.isPending ? (
            <Spin />
          ) : detail.isError ? (
            <RequestState query={detail}>{() => null}</RequestState>
          ) : (
            <Descriptions
              size="small"
              column={2}
              items={[
                { key: "id", label: "实验", children: `#${detail.data!.id}` },
                { key: "score", label: "满分", children: detail.data!.max_score },
                { key: "due", label: "截止", children: detail.data!.due_at ? formatDate(detail.data!.due_at) : "未设置" },
                {
                  key: "template",
                  label: "生效模板",
                  children: detail.data!.active_template_id != null ? `v${detail.data!.active_template_version}` : "未确认",
                },
                { key: "summary", label: "说明", span: 2, children: detail.data!.summary ?? "—" },
              ]}
            />
          )}
          {blocker && detail.data?.status !== "PUBLISHED" ? (
            <Alert style={{ marginTop: 12 }} type="info" showIcon title={`下发前置：${blocker}`} />
          ) : null}
        </Card>

        <Card className="eelab-panel"
          title="实验材料"
          extra={
            <Space>
              <Select
                size="small"
                aria-label="材料类型"
                value={materialKind}
                style={{ width: 130 }}
                onChange={setMaterialKind}
                options={Object.keys(MATERIAL_KIND_LABEL).map((k) => ({ value: k, label: MATERIAL_KIND_LABEL[k] }))}
              />
              <input
                type="file"
                accept=".pdf,.doc,.docx,.ppt,.pptx,.zip,.txt,.csv,.xlsx"
                style={{ display: "none" }}
                id="material-upload"
                aria-label="上传实验材料文件"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) void uploadMaterial(file);
                  event.target.value = "";
                }}
              />
              <Button size="small" onClick={() => document.getElementById("material-upload")?.click()}>
                上传文件
              </Button>
              <Button
                size="small"
                type="primary"
                disabled={!pendingMaterialFile}
                loading={attachMaterial.isPending}
                onClick={() => attachMaterial.mutate()}
              >
                挂到实验
              </Button>
            </Space>
          }
        >
          {pendingMaterialFile ? (
            <Alert type="success" showIcon style={{ marginBottom: 8 }} title={`待挂载：${pendingMaterialFile.name}（file #${pendingMaterialFile.file_id}）`} />
          ) : null}
          <Table
            rowKey="id"
            size="small"
            loading={materials.isPending}
            dataSource={materials.data?.items ?? []}
            pagination={false}
            locale={{ emptyText: "尚未上传材料，AI 草案需要至少一份指导书" }}
            columns={[
              { title: "名称", dataIndex: "title" },
              { title: "类型", dataIndex: "kind", width: 120, render: (kind: string) => MATERIAL_KIND_LABEL[kind] ?? kind },
              {
                title: "操作",
                key: "op",
                width: 90,
                render: (_, row) => (
                  <Popconfirm title="从实验移除该材料？" onConfirm={() => removeMaterial.mutate(row.id)} okText="移除" cancelText="取消">
                    <Button size="small" type="link" danger>
                      移除
                    </Button>
                  </Popconfirm>
                ),
              },
            ]}
          />
        </Card>

        <Card className="eelab-panel"
          title="任务理解草案 · 六字段审核"
          extra={
            <Space>
              <Tooltip title="AI 生成依赖材料解析产物（issue #11），平台暂无解析入口，请先用种子草案或手动填写">
                <Button size="small" disabled icon={<PlusOutlined />}>
                  AI 生成草案
                </Button>
              </Tooltip>
              <Button
                type="primary"
                size="small"
                disabled={!draftData || locked}
                loading={doConfirm.isPending}
                onClick={runConfirm}
              >
                {gate?.state === "uncertain" ? "确认（有未决字段）" : "确认草案并固化模板"}
              </Button>
            </Space>
          }
        >
          {draft.isPending ? (
            <Spin />
          ) : isDraftMissing ? (
            <Empty description="该实验还没有任务理解草案。上线 AI 生成（#11）前，可先复制种子草案或等待后端补录。" />
          ) : draft.isError ? (
            <RequestState query={draft}>{() => null}</RequestState>
          ) : (
            <>
              {locked ? (
                <Alert type="success" showIcon style={{ marginBottom: 12 }} title="草案已确认，字段为只读；如需变更请新建草案版本。" />
              ) : null}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
                  gap: 12,
                }}
              >
                {orderedFields(draftData!.fields).map((field) => (
                  <TaskFieldReviewCard
                    key={field.field_kind}
                    field={field}
                    edited={editedKinds.has(field.field_kind)}
                    locked={locked === true}
                    onEdit={openFieldEditor}
                  />
                ))}
              </div>
            </>
          )}
        </Card>

        <Card className="eelab-panel"
          title="报告模板 · 章节编辑"
          extra={
            <Space>
              <Button size="small" onClick={addSection} disabled={!effectiveSections.length && locked}>
                添加章节
              </Button>
              <Button
                type="primary"
                size="small"
                disabled={locked || !effectiveSections.length}
                loading={saveTemplate.isPending}
                onClick={saveTemplateSections}
              >
                保存模板
              </Button>
            </Space>
          }
        >
          {locked ? (
            <Alert type="info" showIcon style={{ marginBottom: 12 }} title="模板已随草案确认为生效版本；如需修改请下发后由新版本草案迭代。" />
          ) : null}
          {!effectiveSections.length ? (
            <Empty description="还没有章节，保存草案后或由种子带入" />
          ) : (
            <Space orientation="vertical" size={8} style={{ width: "100%" }}>
              {sectionIssues.length ? (
                <Alert
                  type="error"
                  showIcon
                  title="章节有校验问题"
                  description={<ul style={{ margin: 0, paddingLeft: 18 }}>{sectionIssues.map((issue, i) => <li key={i}>{issue.index >= 0 ? `第 ${issue.index + 1} 行：` : ""}{issue.message}</li>)}</ul>}
                />
              ) : null}
              {effectiveSections.map((section, index) => (
                <div
                  key={section.id}
                  style={{
                    display: "flex",
                    gap: 8,
                    alignItems: "center",
                    padding: 8,
                    border: "1px solid var(--eelab-color-neutral-border-subtle)",
                    borderRadius: 6,
                  }}
                >
                  <Typography.Text type="secondary" style={{ width: 22 }}>{index + 1}</Typography.Text>
                  <Input
                    size="small"
                    style={{ width: 140 }}
                    value={section.key}
                    disabled={locked}
                    onChange={(e) => patchSection(index, { key: e.target.value })}
                    placeholder="key"
                  />
                  <Input
                    size="small"
                    style={{ flex: 1, minWidth: 140 }}
                    value={section.title}
                    disabled={locked}
                    onChange={(e) => patchSection(index, { title: e.target.value })}
                    placeholder="章节标题"
                  />
                  <Select<SectionAnswerType>
                    size="small"
                    aria-label="章节答案类型"
                    style={{ width: 120 }}
                    value={section.answer_type}
                    disabled={locked}
                    onChange={(value) => patchSection(index, { answer_type: value })}
                    options={SECTION_ANSWER_TYPES.map((t) => ({ value: t, label: SECTION_ANSWER_TYPE_LABEL[t] }))}
                  />
                  <Checkbox
                    checked={section.required}
                    disabled={locked}
                    onChange={(e) => patchSection(index, { required: e.target.checked })}
                  >
                    必填
                  </Checkbox>
                  <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={locked || index === 0} onClick={() => moveSection(index, -1)} />
                  <Button size="small" type="text" icon={<ArrowDownOutlined />} disabled={locked || index === effectiveSections.length - 1} onClick={() => moveSection(index, 1)} />
                  <Button
                    size="small"
                    type="text"
                    danger
                    icon={<DeleteOutlined />}
                    disabled={locked || effectiveSections.length <= 1}
                    onClick={() => setSections((prev) => {
                      const base = prev ?? effectiveSections;
                      return base.filter((_, i) => i !== index).map((s, i) => ({ ...s, sort_order: i + 1 }));
                    })}
                  />
                </div>
              ))}
            </Space>
          )}
        </Card>

        <Modal
          open={editingField != null}
          title={editingField ? `修订：${TASK_FIELD_LABEL[editingField.field_kind]}` : ""}
          okText="保存字段"
          cancelText="取消"
          confirmLoading={saveField.isPending}
          onCancel={() => setEditingField(null)}
          onOk={() => {
            if (!editingField) return;
            saveField.mutate({ kind: editingField.field_kind, status: draftField.status, content: draftField.content, reason: draftField.reason });
          }}
        >
          <Space orientation="vertical" style={{ width: "100%" }}>
            <Select
              aria-label="字段状态"
              value={draftField.status}
              style={{ width: 180 }}
              onChange={(value) => setDraftField((prev) => ({ ...prev, status: value }))}
              options={[
                { value: "PRESENT", label: "已提取" },
                { value: "MISSING", label: "材料缺失" },
                { value: "UNCERTAIN", label: "存疑待定" },
              ]}
            />
            <Input.TextArea
              rows={4}
              value={draftField.content}
              onChange={(e) => setDraftField((prev) => ({ ...prev, content: e.target.value }))}
              placeholder="教师为准的字段内容"
            />
            <Input.TextArea
              rows={2}
              value={draftField.reason}
              onChange={(e) => setDraftField((prev) => ({ ...prev, reason: e.target.value }))}
              placeholder="MISSING/UNCERTAIN 的说明（可选）"
            />
          </Space>
        </Modal>

        <Modal
          open={publishOpen}
          title="下发实验"
          okText="确认下发"
          cancelText="取消"
          confirmLoading={doPublish.isPending}
          onCancel={() => setPublishOpen(false)}
          onOk={() => doPublish.mutate(selectedClassIds)}
          okButtonProps={{ disabled: selectedClassIds.length === 0 }}
        >
          {blocker ? <Alert type="warning" showIcon style={{ marginBottom: 12 }} title={blocker} /> : null}
          <Typography.Paragraph type="secondary">选择目标教学班，下发后学生可见并可按模板提交。</Typography.Paragraph>
          <Select
            mode="multiple"
            aria-label="选择教学班"
            style={{ width: "100%" }}
            placeholder="选择教学班"
            value={selectedClassIds}
            loading={classes.isPending}
            onChange={setSelectedClassIds}
            options={(classes.data?.items ?? []).map((c) => ({ value: c.id, label: c.name }))}
          />
        </Modal>
      </Space>
    </>
  );
}
