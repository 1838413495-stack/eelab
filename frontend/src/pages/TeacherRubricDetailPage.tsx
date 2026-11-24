import { useMemo, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  App,
  Alert,
  Button,
  Card,
  Col,
  Empty,
  Input,
  InputNumber,
  Row,
  Select,
  Space,
  Switch,
  Table,
  Typography,
} from "antd";
import type { ColumnsType } from "antd/es/table";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError } from "@/api/envelope";
import {
  confirmRubricVersion,
  createRubricVersion,
  getRubric,
  getRubricVersion,
  listRubricVersions,
} from "@/api/modules/rubrics";
import type {
  CheckItemSeverity,
  RubricCheckItemInput,
  RubricDimensionInput,
  RubricDimensionRead,
} from "@/api/modules/rubrics";
import PageHeader from "@/components/PageHeader";
import RequestState from "@/components/RequestState";
import StatusTag from "@/components/StatusTag";
import { formatDateTime } from "@/features/datetime";
import { tokens } from "@/design/tokens";
import {
  SEVERITY_LABEL,
  canConfirm,
  computeMaxScore,
  confirmImpact,
  dimensionIssueText,
  RUBRIC_VERSION_STATUS_LABEL,
  RUBRIC_VERSION_STATUS_TONE,
  validateDimensions,
  weightFeedback,
  weightFeedbackText,
} from "@/features/rubric";

const SEVERITY_OPTIONS: CheckItemSeverity[] = ["BLOCKING", "MAJOR", "MINOR"];

/** 编辑器行需要与保存顺序无关的稳定 react key：key 字段可被改成重复值，uid 只做渲染锚。 */
type EditableDim = RubricDimensionInput & { uid: number };
let nextDimUid = 0;

/** 新维度默认 key 取当前未占用的最小序号，避免删一行再加撞上既有 key。 */
function nextFreeKey(dims: readonly { key: string }[]): string {
  let n = 1;
  while (dims.some((d) => d.key === `dim_${n}`)) n += 1;
  return `dim_${n}`;
}

function dimensionToInput(d: RubricDimensionRead): EditableDim {
  return {
    uid: ++nextDimUid,
    key: d.key,
    name: d.name,
    description: d.description ?? null,
    weight_percent: d.weight_percent,
    max_score: null,
    enabled: d.enabled,
    sort_order: d.sort_order,
    check_items: (d.check_items ?? []).map((c) => ({
      name: c.name,
      description: c.description ?? null,
      severity: c.severity,
      required: c.required,
      sort_order: c.sort_order,
    })),
  };
}
/**
 * #27 量规详情：左列版本状态机（草案/生效/已取代），右列版本内容。
 * 契约无原地改版端点——所有编辑都是「另存为新草案」（复制当前所选版本预填），
 * 确认生效仅 DRAFT 可行，弹窗说明旧 ACTIVE→已取代、既有评阅结果不受影响。
 */
export default function TeacherRubricDetailPage() {
  const { rubricId } = useParams();
  // key 按量规重挂载：切量规即清空编辑态，不会拿着上一个量规的草稿保存。
  return <RubricWorkspace key={rubricId} rubricId={Number(rubricId)} />;
}

function RubricWorkspace({ rubricId }: { rubricId: number }) {
  const navigate = useNavigate();
  const { message, modal } = App.useApp();
  const queryClient = useQueryClient();

  const [selectedVersion, setSelectedVersion] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [editTotal, setEditTotal] = useState<string>("100.00");
  const [editDims, setEditDims] = useState<EditableDim[]>([]);

  const rubric = useQuery({
    queryKey: ["rubrics", "detail", rubricId],
    queryFn: ({ signal }) => getRubric(rubricId, signal),
    enabled: Number.isFinite(rubricId),
  });

  const versions = useQuery({
    queryKey: ["rubrics", "versions", rubricId],
    queryFn: ({ signal }) => listRubricVersions(rubricId, signal),
    enabled: Number.isFinite(rubricId),
  });

  const effectiveVersion = useMemo(() => {
    if (selectedVersion != null) return selectedVersion;
    return versions.data?.[0]?.version ?? null;
  }, [selectedVersion, versions.data]);

  const detail = useQuery({
    queryKey: ["rubrics", "version", rubricId, effectiveVersion],
    queryFn: ({ signal }) => getRubricVersion(rubricId, effectiveVersion as number, signal),
    enabled: Number.isFinite(rubricId) && effectiveVersion != null,
  });

  const issues = useMemo(() => (editing ? validateDimensions(editDims) : []), [editing, editDims]);
  const dupKeys = useMemo(() => new Set(issues.find((i) => i.code === "KEY_DUPLICATED")?.keys ?? []), [issues]);

  const saveDraft = useMutation({
    mutationFn: () =>
      createRubricVersion(rubricId, {
        total_score: editTotal,
        dimensions: editDims.map(({ uid: _uid, ...rest }, i) => ({ ...rest, sort_order: i })),
      }),
    onSuccess: async (created) => {
      message.success(`已保存为第 ${created.version} 版草案（生效版本未变）`);
      setEditing(false);
      setSelectedVersion(created.version);
      await queryClient.invalidateQueries({ queryKey: ["rubrics"] });
    },
    onError: (error) => message.error(error instanceof ApiError ? `${error.message}（${error.code}）` : error.message),
  });

  const confirm = useMutation({
    mutationFn: (version: number) => confirmRubricVersion(rubricId, version),
    onSuccess: async (v) => {
      message.success(`第 ${v.version} 版已生效，可用于 AI 预评与批阅`);
      await queryClient.invalidateQueries({ queryKey: ["rubrics"] });
    },
    onError: (error) => message.error(error instanceof ApiError ? `${error.message}（${error.code}）` : error.message),
  });

  function startEdit(prefillFromSelected: boolean) {
    const source = detail.data;
    if (!source) return;
    const dims: EditableDim[] = prefillFromSelected
      ? (source.dimensions ?? []).map(dimensionToInput)
      : editDims;
    setEditTotal(prefillFromSelected ? source.total_score : editTotal);
    setEditDims(dims);
    setEditing(true);
  }

  function updateDim(index: number, patch: Partial<RubricDimensionInput>) {
    setEditDims((prev) => prev.map((d, i) => (i === index ? { ...d, ...patch } : d)));
  }

  function openConfirmModal() {
    const version = detail.data;
    if (!version) return;
    modal.confirm({
      title: `确认第 ${version.version} 版生效？`,
      content: (
        <Space orientation="vertical" size={4}>
          <Typography.Text>{confirmImpact(versions.data ?? [], version.version)}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            确认后该版本转为只读；要继续调整请再另存新草案。
          </Typography.Text>
        </Space>
      ),
      okText: "确认生效",
      cancelText: "取消",
      onOk: () => confirm.mutateAsync(version.version),
    });
  }

  const editColumns: ColumnsType<EditableDim> = [
    {
      title: "维度",
      key: "name",
      width: 220,
      render: (_, d, i) => (
        <Space orientation="vertical" size={4} style={{ width: "100%" }}>
          <Input
            size="small"
            value={d.name}
            placeholder="维度名称"
            onChange={(e) => updateDim(i, { name: e.target.value })}
          />
          <Input
            size="small"
            value={d.key}
            placeholder="key（英文标识）"
            status={dupKeys.has(d.key) ? "error" : undefined}
            onChange={(e) => updateDim(i, { key: e.target.value })}
          />
        </Space>
      ),
    },
    {
      title: "说明",
      key: "description",
      render: (_, d, i) => (
        <Input.TextArea
          autoSize={{ minRows: 1, maxRows: 3 }}
          size="small"
          value={d.description ?? ""}
          placeholder="评分要点（可空）"
          onChange={(e) => updateDim(i, { description: e.target.value || null })}
        />
      ),
    },
    {
      title: "权重%",
      key: "weight",
      width: 96,
      render: (_, d, i) => (
        <InputNumber
          size="small"
          min={0}
          max={100}
          step={0.5}
          style={{ width: 84 }}
          value={Number(d.weight_percent)}
          onChange={(value) => updateDim(i, { weight_percent: String(value ?? 0) })}
        />
      ),
    },
    {
      title: "满分",
      key: "max",
      width: 80,
      render: (_, d) => (
        <Typography.Text type={d.enabled ? undefined : "secondary"} style={{ fontSize: 12 }}>
          {d.enabled ? computeMaxScore(editTotal, d.weight_percent) : "—"}
        </Typography.Text>
      ),
    },
    {
      title: "启用",
      key: "enabled",
      width: 64,
      render: (_, d, i) => <Switch size="small" checked={d.enabled} onChange={(v) => updateDim(i, { enabled: v })} />,
    },
    {
      title: "",
      key: "remove",
      width: 48,
      render: (_, __, i) => (
        <Button size="small" type="text" danger onClick={() => setEditDims((prev) => prev.filter((_, x) => x !== i))}>
          删
        </Button>
      ),
    },
  ];

  const readColumns: ColumnsType<RubricDimensionRead> = [
    {
      title: "维度",
      key: "name",
      render: (_, d) => (
        <Space orientation="vertical" size={2}>
          <Typography.Text strong={d.enabled} type={d.enabled ? undefined : "secondary"}>
            {d.name}
            <Typography.Text type="secondary" style={{ marginInlineStart: 8, fontSize: 12 }}>
              {d.key}
            </Typography.Text>
          </Typography.Text>
          {d.description ? (
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              {d.description}
            </Typography.Text>
          ) : null}
        </Space>
      ),
    },
    {
      title: "权重%",
      key: "weight",
      width: 90,
      render: (_, d) => <Typography.Text>{d.weight_percent}</Typography.Text>,
    },
    {
      title: "满分",
      key: "max",
      width: 90,
      render: (_, d) => <Typography.Text>{d.max_score ?? "—"}</Typography.Text>,
    },
    {
      title: "启用",
      key: "enabled",
      width: 80,
      render: (_, d) => (d.enabled ? "启用" : "停用"),
    },
  ];

  return (
    <>
      <RequestState query={rubric}>
        {(data) => (
          <PageHeader
            title={data.name}
            status={
              <StatusTag tone={data.status === "ACTIVE" ? "success" : "neutral"}>
                {data.status === "ACTIVE" ? "启用" : "已归档"}
              </StatusTag>
            }
            description={data.description ?? "（无量规级说明）"}
            extra={
              <Button size="small" onClick={() => navigate("/teacher/rubrics")}>
                返回量规列表
              </Button>
            }
          />
        )}
      </RequestState>

      <Space orientation="vertical" size={16} style={{ width: "100%" }}>
        <Row gutter={16}>
          <Col xs={24} md={7}>
            <Card className="eelab-panel" title="版本">
              <RequestState query={versions}>
                {(rows) => (
                  <Space orientation="vertical" size={8} style={{ width: "100%" }}>
                    {rows.length === 0 ? <Empty description="暂无版本" /> : null}
                    {rows.map((v) => {
                      const active = v.version === effectiveVersion;
                      return (
                        <Button
                          key={v.id}
                          block
                          type={active ? "primary" : "default"}
                          style={{ textAlign: "left", height: "auto", padding: "8px 12px" }}
                          onClick={() => {
                            setSelectedVersion(v.version);
                            setEditing(false);
                          }}
                        >
                          <Space orientation="vertical" size={2}>
                            <Typography.Text strong style={{ color: "inherit" }}>
                              第 {v.version} 版
                            </Typography.Text>
                            <StatusTag tone={RUBRIC_VERSION_STATUS_TONE[v.status]}>
                              {RUBRIC_VERSION_STATUS_LABEL[v.status]}
                            </StatusTag>
                          </Space>
                        </Button>
                      );
                    })}
                  </Space>
                )}
              </RequestState>
            </Card>
          </Col>

          <Col xs={24} md={17}>
            <RequestState query={detail}>
              {(v) => (
                <Card className="eelab-panel"
                  title={`第 ${v.version} 版 · ${RUBRIC_VERSION_STATUS_LABEL[v.status]}`}
                  extra={
                    editing ? null : (
                      <Space size={8}>
                        <Button size="small" onClick={() => startEdit(true)}>
                          {`基于第 ${v.version} 版新建草稿`}
                        </Button>
                        {canConfirm(v.status) ? (
                          <Button size="small" type="primary" loading={confirm.isPending} onClick={openConfirmModal}>
                            确认生效
                          </Button>
                        ) : null}
                      </Space>
                    )
                  }
                >
                  {v.status !== "DRAFT" && !editing ? (
                    <Alert
                      type="info"
                      showIcon
                      title="该版本已只读"
                      description="契约不允许原地改版：要调整请「基于此版本新建草稿」，保存后生成更高编号草案，确认生效前不影响 AI 预评。"
                      style={{ marginBottom: 12 }}
                    />
                  ) : null}

                  {editing ? (
                    <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                      <Space size={12} wrap>
                        <Typography.Text>总分</Typography.Text>
                        <InputNumber
                          min={1}
                          max={1000}
                          value={Number(editTotal)}
                          onChange={(value) => setEditTotal(String(value ?? 100))}
                        />
                        <WeightFeedbackBar dims={editDims} total={editTotal} />
                      </Space>

                      <DupKeyLine dims={editDims} />

                      {issues.length ? (
                        <Alert
                          type="error"
                          showIcon
                          title="结构校验未通过"
                          description={
                            <ul style={{ margin: 0, paddingInlineStart: 18 }}>
                              {issues.map((issue) => (
                                <li key={issue.code + JSON.stringify(issue)}>{dimensionIssueText(issue)}</li>
                              ))}
                            </ul>
                          }
                        />
                      ) : null}

                      <Table
                        rowKey="uid"
                        size="small"
                        columns={editColumns}
                        dataSource={editDims}
                        pagination={false}
                        expandable={{
                          columnTitle: <span className="eelab-sr-only">展开检查项</span>,
                          expandedRowRender: (d, i) => (
                            <RubricCheckItemsEditor
                              items={d.check_items ?? []}
                              onChange={(items) => updateDim(i, { check_items: items })}
                            />
                          ),
                        }}
                      />
                      <Space size={8}>
                        <Button
                          onClick={() =>
                            setEditDims((prev) => [
                              ...prev,
                              {
                                uid: ++nextDimUid,
                                key: nextFreeKey(prev),
                                name: "新维度",
                                description: null,
                                weight_percent: "0",
                                max_score: null,
                                enabled: true,
                                sort_order: prev.length,
                                check_items: [],
                              },
                            ])
                          }
                        >
                          添加维度
                        </Button>
                        <Button type="primary" disabled={issues.length > 0} loading={saveDraft.isPending} onClick={() => saveDraft.mutate()}>
                          另存为新草案
                        </Button>
                        <Button onClick={() => setEditing(false)}>放弃编辑</Button>
                      </Space>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        保存 = 新建更高一号 DRAFT（无原地改版端点）；生效版本保持不变。
                      </Typography.Text>
                    </Space>
                  ) : (
                    <Space orientation="vertical" size={12} style={{ width: "100%" }}>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        总分 {v.total_score} ·{" "}
                        {v.status === "DRAFT" ? "未确认草案" : v.confirmed_at ? `确认于 ${formatDateTime(v.confirmed_at)}` : ""}
                      </Typography.Text>
                      <Table
                        rowKey="id"
                        size="small"
                        columns={readColumns}
                        dataSource={[...(v.dimensions ?? [])].sort((a, b) => a.sort_order - b.sort_order)}
                        pagination={false}
                        expandable={{
                          // 展开列的 th 默认为空，axe empty-table-header 会判违规；给只读屏的列名。
                          columnTitle: <span className="eelab-sr-only">展开检查项</span>,
                          rowExpandable: (d) => (d.check_items ?? []).length > 0,
                          expandedRowRender: (d) => (
                            <Space orientation="vertical" size={4}>
                              {(d.check_items ?? []).map((c) => (
                                <Space key={c.id} size={8}>
                                  <Typography.Text style={{ fontSize: 12 }}>{c.name}</Typography.Text>
                                  <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                                    {SEVERITY_LABEL[c.severity] ?? c.severity}
                                    {c.required ? " · 必查" : ""}
                                  </Typography.Text>
                                </Space>
                              ))}
                            </Space>
                          ),
                        }}
                      />
                      {(v.dimensions ?? []).some((d) => d.enabled) ? null : (
                        <Typography.Text style={{ color: tokens.color.status.warning.fg }}>该版本没有启用维度，无法确认生效。</Typography.Text>
                      )}
                    </Space>
                  )}
                </Card>
              )}
            </RequestState>
          </Col>
        </Row>
      </Space>
    </>
  );
}

function RubricCheckItemsEditor({
  items,
  onChange,
}: {
  items: RubricCheckItemInput[];
  onChange: (items: RubricCheckItemInput[]) => void;
}) {
  return (
    <Space orientation="vertical" size={6} style={{ width: "100%" }}>
      {items.length === 0 ? (
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          暂无检查项（AI 预评的疑点锚点，可空）
        </Typography.Text>
      ) : null}
      {items.map((c, i) => (
        <Space key={i} size={6} wrap>
          <Input
            size="small"
            style={{ width: 220 }}
            value={c.name}
            placeholder="检查项名称"
            onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))}
          />
          <Select
            size="small"
            style={{ width: 90 }}
            value={c.severity ?? "MINOR"}
            options={SEVERITY_OPTIONS.map((s) => ({ value: s, label: SEVERITY_LABEL[s] }))}
            onChange={(value) => onChange(items.map((x, j) => (j === i ? { ...x, severity: value } : x)))}
          />
          <Space size={4}>
            <Typography.Text type="secondary" style={{ fontSize: 12 }}>
              必查
            </Typography.Text>
            <Switch
              size="small"
              checked={c.required ?? true}
              onChange={(v) => onChange(items.map((x, j) => (j === i ? { ...x, required: v } : x)))}
            />
          </Space>
          <Button size="small" type="text" danger onClick={() => onChange(items.filter((_, j) => j !== i))}>
            删
          </Button>
        </Space>
      ))}
      <Button
        size="small"
        onClick={() =>
          onChange([...items, { name: "", severity: "MINOR", required: true, description: null, sort_order: items.length }])
        }
      >
        添加检查项
      </Button>
    </Space>
  );
}

/** 权重条 + 差额/停用报数/Σ满分/舍入备注（#37 §37.2 四问）。 */
function WeightFeedbackBar({ dims, total }: { dims: readonly RubricDimensionInput[]; total: string }) {
  const fb = weightFeedback(dims, total);
  const tone = Math.abs(fb.delta) < 0.005 ? "success" : "warning";
  const enabled = dims.filter((d) => d.enabled);
  return (
    <Space orientation="vertical" size={4} style={{ minWidth: 320 }}>
      <div style={{ display: "flex", gap: 2, height: 14, borderRadius: 4, overflow: "hidden", background: "var(--eelab-color-neutral-bg-subtle)" }}>
        {enabled.map((d) => (
          <div
            key={d.key}
            title={`${d.name} 权重 ${d.weight_percent}%`}
            style={{
              width: `${Number(d.weight_percent)}%`,
              background: "var(--eelab-color-brand-primary)",
            }}
          />
        ))}
      </div>
      <Typography.Text type={tone}>{weightFeedbackText(fb, total)}</Typography.Text>
    </Space>
  );
}

/** 逐行标出重复 key，只给全局提示教师还得自己数哪一行撞了 key。 */
function DupKeyLine({ dims }: { dims: readonly RubricDimensionInput[] }) {
  const keys = dims.map((d) => d.key);
  const dup = [...new Set(keys.filter((k, i) => keys.indexOf(k) !== i))].sort();
  if (!dup.length) return null;
  return <Typography.Text type="danger">key 重复：{dup.join("、")}</Typography.Text>;
}
